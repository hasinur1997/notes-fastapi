"""Multipart image upload handling.

Files are kept in memory and only written (to Cloudinary or the uploads folder) after their bytes are
verified as an image. The request is parsed here, after authentication and rate limiting have run,
so unauthenticated requests never make the server buffer a file.
"""
from fastapi import Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException

from app.core.errors import ApiError

MAX_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
NO_FILE = 'Send one image in the "image" field'


async def read_image_upload(request: Request) -> bytes:
    """Reads exactly one file from the multipart field `image` (JPEG, PNG, WebP or GIF, at most 5 MB).

    This is only a quick pre-check on the MIME type: the storage layer verifies the actual bytes.

    Raises:
        ApiError: 400 INVALID_UPLOAD / INVALID_IMAGE for a wrong shape or type; 413 for a file over 5 MB.
    """
    try:
        form = await request.form(max_files=1, max_fields=0)
    except MultiPartException:
        raise ApiError.bad_request(NO_FILE, "INVALID_UPLOAD") from None
    items = form.multi_items()
    if len(items) != 1 or items[0][0] != "image" or not isinstance(items[0][1], UploadFile):
        raise ApiError.bad_request(NO_FILE, "INVALID_UPLOAD")
    file = items[0][1]
    if file.content_type not in ALLOWED_TYPES:
        raise ApiError.bad_request("Only JPEG, PNG, WebP or GIF images are allowed", "INVALID_IMAGE")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ApiError(413, "Images must be 5 MB or smaller", "PAYLOAD_TOO_LARGE")
    return data
