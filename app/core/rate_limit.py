"""In-memory fixed-window rate limiters (like express-rate-limit's default store).

State lives in the process, so limits are per worker. Like notes-api (`trust proxy` = 1), the client
address is the last X-Forwarded-For entry when present, so run the API behind one reverse proxy.
"""
import time
from collections.abc import Callable

from fastapi import Request

from app.config import settings
from app.core.errors import ApiError


def client_ip(request: Request) -> str:
    """The caller's address: last X-Forwarded-For entry (one trusted proxy), else the socket address."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


class RateLimiter:
    """A FastAPI dependency allowing `limit` requests per `window` seconds per client address."""

    def __init__(self, limit: int, window: int, message: str, skip: Callable[[], bool] | None = None):
        self.limit, self.window, self.message, self.skip = limit, window, message, skip
        self._hits: dict[str, tuple[int, float]] = {}

    def reset(self) -> None:
        """Forgets every counter (used by tests)."""
        self._hits.clear()

    async def __call__(self, request: Request) -> None:
        """Counts the request.

        Raises:
            ApiError: 429 RATE_LIMITED once the limit is exceeded.
        """
        if self.skip and self.skip():
            return
        now = time.monotonic()
        if len(self._hits) > 10_000:  # keep memory bounded
            self._hits = {k: v for k, v in self._hits.items() if v[1] > now}
        ip = client_ip(request)
        count, reset_at = self._hits.get(ip, (0, now + self.window))
        if reset_at <= now:
            count, reset_at = 0, now + self.window
        count += 1
        self._hits[ip] = (count, reset_at)
        if count > self.limit:
            raise ApiError.too_many_requests(self.message, "RATE_LIMITED")


FIFTEEN_MIN = 15 * 60
REGISTER_MAX_PER_WINDOW = 10

# 10 login attempts per IP per 15 minutes, to slow down password guessing.
login_limiter = RateLimiter(10, FIFTEEN_MIN, "Too many login attempts, please try again later")
# 5 reset requests and 10 reset attempts per IP per 15 minutes: no email flooding or token guessing.
forgot_password_limiter = RateLimiter(5, FIFTEEN_MIN, "Too many reset requests, please try again later")
reset_password_limiter = RateLimiter(10, FIFTEEN_MIN, "Too many attempts, please try again later")
# 10 sign-ups per IP per hour. Off in the test environment, where tests register many users.
register_limiter = RateLimiter(
    REGISTER_MAX_PER_WINDOW, 3600, "Too many accounts created from this network, please try again later",
    skip=lambda: settings.NODE_ENV == "test",
)
# 30 image uploads per IP per 15 minutes, to protect storage quota.
upload_limiter = RateLimiter(30, FIFTEEN_MIN, "Too many uploads, please try again later")

ALL_LIMITERS = [login_limiter, forgot_password_limiter, reset_password_limiter, register_limiter, upload_limiter]
