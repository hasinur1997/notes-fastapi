"""FastAPI application: middleware, routes and error handling.

Exported without starting a server so tests can mount it with an ASGI client.
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.config import settings
from app.core import db
from app.core.errors import ApiError
from app.core.handlers import register_handlers
from app.core.middleware import BodyLimitMiddleware, ErrorBoundaryMiddleware, SecurityHeadersMiddleware
from app.routers import admin, auth, health, notes, posts, users
from app.utils.image_storage import UPLOAD_DIR, UPLOADS_ROUTE, safe_local_path


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Closes the database pool on shutdown."""
    yield
    await db.engine.dispose()


def create_app() -> FastAPI:
    """Builds the application."""
    docs = None if settings.is_production else "/docs"
    app = FastAPI(
        title="Notes API", version="0.1.0", lifespan=lifespan,
        docs_url=docs, redoc_url=None, openapi_url=None if settings.is_production else "/openapi.json",
    )
    register_handlers(app)

    # Innermost first; CORS is outermost so every response, errors included, carries CORS headers.
    app.add_middleware(ErrorBoundaryMiddleware)
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization"],
    )

    prefix = "/api"
    app.include_router(health.router, prefix=f"{prefix}/health")
    app.include_router(auth.router, prefix=f"{prefix}/auth")
    app.include_router(notes.router, prefix=f"{prefix}/notes")
    app.include_router(posts.router, prefix=f"{prefix}/posts")
    app.include_router(users.router, prefix=f"{prefix}/users")
    app.include_router(admin.router, prefix=f"{prefix}/admin")

    @app.get(f"{UPLOADS_ROUTE}/{{path:path}}", include_in_schema=False)
    async def serve_upload(path: str) -> FileResponse:
        """Locally stored images (used when Cloudinary is not configured).

        File names are random and unguessable; files are served as inert images only. They are public,
        so the web app (another origin) may embed and read them (for cropping in a canvas).
        """
        if any(part.startswith(".") for part in Path(path).parts):
            raise ApiError.not_found()
        try:
            file = safe_local_path(path)
        except ValueError:
            raise ApiError.not_found() from None
        if not file.is_file():
            raise ApiError.not_found()
        return FileResponse(
            file,
            headers={
                "Cache-Control": "public, max-age=2592000, immutable",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "Cross-Origin-Resource-Policy": "cross-origin",
                "Access-Control-Allow-Origin": "*",
            },
        )

    return app


app = create_app()
__all__ = ["app", "create_app", "UPLOAD_DIR"]
