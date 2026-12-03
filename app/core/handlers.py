"""Exception handlers: every error becomes `{ error: { message, code } }`."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.errors import ApiError
from app.core.middleware import error_body

UNIQUE_VIOLATION = "23505"


def format_validation_errors(errors: list[dict]) -> str:
    """Joins validation issues into one readable message, e.g. "email: Invalid email; password: Too short"."""
    parts = []
    for error in errors:
        path = ".".join(str(p) for p in error["loc"][1:])
        message = "Unrecognized key" if error["type"] == "extra_forbidden" else error["msg"]
        parts.append(f"{path}: {message}" if path else message)
    return "; ".join(parts)


def _json(status: int, message: str, code: str) -> JSONResponse:
    return JSONResponse(error_body(message, code), status_code=status)


async def api_error_handler(request: Request, err: ApiError) -> JSONResponse:
    """Expected, client-facing errors."""
    headers = {"Retry-After": "900"} if err.status == 429 else None
    return JSONResponse(error_body(err.message, err.code), status_code=err.status, headers=headers)


async def validation_error_handler(request: Request, err: RequestValidationError) -> JSONResponse:
    """400 VALIDATION_ERROR for invalid params, query or body; 400 INVALID_JSON for unparseable JSON."""
    errors = err.errors()
    if any(e["type"] == "json_invalid" for e in errors):
        return _json(400, "Malformed JSON body", "INVALID_JSON")
    return _json(400, format_validation_errors(errors), "VALIDATION_ERROR")


async def http_error_handler(request: Request, err: StarletteHTTPException) -> JSONResponse:
    """Unmatched routes become 404 ROUTE_NOT_FOUND (like Express); other 4xx keep their status, never their text."""
    if err.status_code in (404, 405):
        query = f"?{request.url.query}" if request.url.query else ""
        return _json(404, f"Route not found: {request.method} {request.url.path}{query}", "ROUTE_NOT_FOUND")
    if 400 <= err.status_code < 500:
        return _json(err.status_code, "Request not allowed", "REQUEST_REJECTED")
    return _json(500, "Internal server error", "INTERNAL_ERROR")


async def integrity_error_handler(request: Request, err: IntegrityError) -> JSONResponse:
    """409 DUPLICATE_KEY for a unique violation (e.g. a duplicate email); anything else is unexpected."""
    cause = getattr(err.orig, "__cause__", None) or err.orig
    if getattr(cause, "sqlstate", None) == UNIQUE_VIOLATION or getattr(err.orig, "sqlstate", None) == UNIQUE_VIOLATION:
        detail = getattr(cause, "detail", "") or ""
        field = detail.split("(")[1].split(")")[0] if detail.startswith("Key (") else "field"
        return _json(409, f"A record with this {field} already exists", "DUPLICATE_KEY")
    raise err


def register_handlers(app: FastAPI) -> None:
    """Registers every handler on the app."""
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(IntegrityError, integrity_error_handler)
