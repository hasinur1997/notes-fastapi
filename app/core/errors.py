"""Expected, client-facing errors."""


class ApiError(Exception):
    """An expected error. The handler turns it into `{ "error": { "message", "code" } }`.

    Raise it from anywhere in a request: `raise ApiError.not_found("Note not found")`.
    """

    def __init__(self, status: int, message: str, code: str):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code

    @classmethod
    def bad_request(cls, message: str = "Bad request", code: str = "BAD_REQUEST") -> "ApiError":
        """400: the request is invalid."""
        return cls(400, message, code)

    @classmethod
    def unauthorized(cls, message: str = "Authentication required", code: str = "UNAUTHORIZED") -> "ApiError":
        """401: missing or invalid credentials."""
        return cls(401, message, code)

    @classmethod
    def forbidden(cls, message: str = "You do not have permission to do this", code: str = "FORBIDDEN") -> "ApiError":
        """403: authenticated but not allowed."""
        return cls(403, message, code)

    @classmethod
    def not_found(cls, message: str = "Resource not found", code: str = "NOT_FOUND") -> "ApiError":
        """404: not found, or not accessible to the caller."""
        return cls(404, message, code)

    @classmethod
    def conflict(cls, message: str = "Resource already exists", code: str = "CONFLICT") -> "ApiError":
        """409: conflicts with an existing resource."""
        return cls(409, message, code)

    @classmethod
    def too_many_requests(
        cls, message: str = "Too many requests, please try again later", code: str = "TOO_MANY_REQUESTS"
    ) -> "ApiError":
        """429: rate limit exceeded."""
        return cls(429, message, code)
