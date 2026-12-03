"""Pure ASGI middleware: request size limits, security headers and a last-resort error boundary."""
import json
import logging
from collections.abc import MutableMapping
from typing import Any

from app.config import settings
from app.core.errors import ApiError
from app.core.uploads import MAX_IMAGE_BYTES

log = logging.getLogger("notes.errors")

Scope = MutableMapping[str, Any]
JSON_BODY_LIMIT = 100 * 1024
# Room for multipart boundaries around a file that may be up to 5 MB.
MULTIPART_BODY_LIMIT = MAX_IMAGE_BYTES + 256 * 1024


async def _send_json(send, status: int, body: dict, headers: list[tuple[bytes, bytes]] | None = None) -> None:
    payload = json.dumps(body).encode()
    await send({
        "type": "http.response.start", "status": status,
        "headers": [(b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(payload)).encode()), *(headers or [])],
    })
    await send({"type": "http.response.body", "body": payload})


def error_body(message: str, code: str, stack: str | None = None) -> dict:
    """The standard `{ error: { message, code } }` body."""
    error = {"message": message, "code": code}
    if stack:
        error["stack"] = stack
    return {"error": error}


class BodyLimitMiddleware:
    """Rejects JSON bodies over 100 kB and multipart bodies over ~5 MB with 413 PAYLOAD_TOO_LARGE."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope: Scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        content_type = headers.get("content-type", "")
        if content_type.startswith("application/json"):
            limit = JSON_BODY_LIMIT
        elif content_type.startswith("multipart/"):
            limit = MULTIPART_BODY_LIMIT
        else:
            return await self.app(scope, receive, send)

        declared = headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            return await _send_json(send, 413, error_body("Request body is too large", "PAYLOAD_TOO_LARGE"))

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise ApiError(413, "Request body is too large", "PAYLOAD_TOO_LARGE")
            return message

        await self.app(scope, limited_receive, send)


# Helmet's defaults, which suit an API.
_SECURITY_HEADERS = [
    (b"content-security-policy", b"default-src 'self';base-uri 'self';font-src 'self' https: data:;form-action 'self';"
     b"frame-ancestors 'self';img-src 'self' data:;object-src 'none';script-src 'self';script-src-attr 'none';"
     b"style-src 'self' https: 'unsafe-inline';upgrade-insecure-requests"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"origin-agent-cluster", b"?1"),
    (b"referrer-policy", b"no-referrer"),
    (b"strict-transport-security", b"max-age=15552000; includeSubDomains"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-dns-prefetch-control", b"off"),
    (b"x-download-options", b"noopen"),
    (b"x-frame-options", b"SAMEORIGIN"),
    (b"x-permitted-cross-domain-policies", b"none"),
    (b"x-xss-protection", b"0"),
]
_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


class SecurityHeadersMiddleware:
    """Adds helmet-style security headers to every response, except the dev-only API docs pages."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope: Scope, receive, send):
        if scope["type"] != "http" or scope["path"] in _DOC_PATHS:
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message["headers"]}
                message["headers"] = [*message["headers"], *(h for h in _SECURITY_HEADERS if h[0] not in present)]
            await send(message)

        await self.app(scope, receive, send_with_headers)


class ErrorBoundaryMiddleware:
    """Turns any unexpected exception into a generic 500 in the standard shape.

    It sits inside the CORS middleware, so even 500 responses carry CORS headers and the browser can
    read them. Stack traces are included only outside production.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope: Scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as err:
            log.exception("Unhandled error")
            if started:
                raise
            stack = None
            if not settings.is_production:
                import traceback

                stack = "".join(traceback.format_exception(err))
            await _send_json(send, 500, error_body("Internal server error", "INTERNAL_ERROR", stack))
