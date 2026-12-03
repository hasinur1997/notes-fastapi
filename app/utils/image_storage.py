"""Image storage with two interchangeable backends.

- Cloudinary, when CLOUDINARY_CLOUD_NAME / _API_KEY / _API_SECRET are set.
- The API server's own disk otherwise (UPLOAD_DIR, default ./uploads), served at /uploads.

Every upload is first checked with detect_image(), so only real PNG, JPEG, GIF or WebP files are
stored, whatever name or MIME type the client sent.
"""
import asyncio
import logging
import secrets
from pathlib import Path, PurePosixPath

from app.config import settings
from app.core.errors import ApiError
from app.utils.image_info import detect_image

log = logging.getLogger("notes.images")

UPLOADS_ROUTE = "/uploads"
# Prefix marking a publicId as a local file rather than a Cloudinary id.
LOCAL_PREFIX = "local:"
UPLOAD_DIR = Path(settings.UPLOAD_DIR).resolve()


def _cloudinary():
    """Configures and returns the cloudinary module (imported lazily: it is optional at runtime)."""
    import cloudinary
    import cloudinary.uploader

    cloudinary.config(
        cloud_name=settings.CLOUDINARY_CLOUD_NAME,
        api_key=settings.CLOUDINARY_API_KEY,
        api_secret=settings.CLOUDINARY_API_SECRET,
        secure=True,
    )
    return cloudinary


def image_storage_kind() -> str:
    """Which backend stores new images: 'cloudinary' or 'local'."""
    return "cloudinary" if settings.use_cloudinary else "local"


def safe_local_path(relative: str) -> Path:
    """Resolves a stored relative path inside UPLOAD_DIR, refusing anything that escapes it.

    Raises:
        ValueError: If the path would leave UPLOAD_DIR.
    """
    absolute = (UPLOAD_DIR / relative).resolve()
    if UPLOAD_DIR not in absolute.parents:
        raise ValueError("Invalid image path")
    return absolute


def _upload_to_cloudinary(data: bytes, folder: str) -> dict:
    try:
        result = _cloudinary().uploader.upload(data, folder=folder, resource_type="image", overwrite=False)
    except Exception as err:  # the SDK raises many types; the client only needs "storage failed"
        log.error("Cloudinary upload failed: %s", err)
        raise ApiError(502, "The image could not be stored. Please try again.", "STORAGE_FAILED") from err
    return {"url": result["secure_url"], "publicId": result["public_id"], "width": result["width"], "height": result["height"]}


def _upload_to_disk(data: bytes, folder: str, image: dict) -> dict:
    relative = str(PurePosixPath(folder) / f"{secrets.token_hex(16)}.{image['ext']}")
    absolute = safe_local_path(relative)
    absolute.parent.mkdir(parents=True, exist_ok=True)
    with open(absolute, "xb") as file:
        file.write(data)
    return {
        # Relative URL: the client prefixes the API origin, so stored notes survive a domain change.
        "url": f"{UPLOADS_ROUTE}/{relative}",
        "publicId": f"{LOCAL_PREFIX}{relative}",
        "width": image["width"],
        "height": image["height"],
    }


def new_image_id() -> str:
    """A 24-character hex id for one image inside a note, post or avatar list."""
    return secrets.token_hex(12)


async def upload_image(data: bytes, folder: str) -> dict:
    """Validates and stores an image.

    Returns:
        `{ _id, url, publicId, width, height }`.

    Raises:
        ApiError: 400 INVALID_IMAGE if the bytes are not a supported image; 502 if Cloudinary fails.
    """
    image = detect_image(data)
    if not image:
        raise ApiError.bad_request("This file is not a valid JPEG, PNG, WebP or GIF image", "INVALID_IMAGE")
    if settings.use_cloudinary:
        stored = await asyncio.to_thread(_upload_to_cloudinary, data, folder)
    else:
        stored = await asyncio.to_thread(_upload_to_disk, data, folder, image)
    return {"_id": new_image_id(), **stored}


def _delete_one(public_id: str) -> None:
    if public_id.startswith(LOCAL_PREFIX):
        try:
            safe_local_path(public_id[len(LOCAL_PREFIX):]).unlink()
        except FileNotFoundError:
            pass
        return
    # Images uploaded to Cloudinary earlier can only be removed while Cloudinary is configured.
    if settings.use_cloudinary:
        _cloudinary().uploader.destroy(public_id)


async def delete_images(public_ids: list[str]) -> None:
    """Deletes stored images. Best effort: failures are logged, never raised."""
    if not public_ids:
        return
    results = await asyncio.gather(*(asyncio.to_thread(_delete_one, p) for p in public_ids), return_exceptions=True)
    failed = sum(isinstance(r, Exception) for r in results)
    if failed:
        log.error("Could not delete %d image(s) from storage", failed)
