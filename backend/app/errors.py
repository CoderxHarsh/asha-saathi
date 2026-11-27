"""Errors the API turns into HTTP responses.

status is the HTTP code to answer with, and the frontend acts on it:
400 bad input, 404 not found, 413 too large, 429 rate limited (retry later),
500 server misconfigured, 502 provider failed (retry later).
"""


class AppError(Exception):
    """The message is safe to show in the API response."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class STTError(AppError):
    pass


class LLMError(AppError):
    pass
