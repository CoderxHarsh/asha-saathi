"""Shared Groq client and error mapping, used by both the STT and LLM layers."""

from contextlib import contextmanager
from functools import lru_cache

import groq

from app.errors import AppError


@lru_cache(maxsize=1)
def get_client(api_key: str) -> groq.Groq:
    return groq.Groq(api_key=api_key)


@contextmanager
def groq_errors(error_cls: type[AppError], action: str):
    """Turn Groq SDK exceptions into error_cls with the right HTTP status."""
    try:
        yield
    except groq.RateLimitError as e:
        raise error_cls("Groq rate limit reached, try again shortly", status=429) from e
    except (groq.AuthenticationError, groq.PermissionDeniedError) as e:
        raise error_cls("Groq rejected the API key", status=500) from e
    except groq.APIStatusError as e:
        # 4xx means Groq could not use our input; 5xx means Groq itself failed.
        status = 400 if e.status_code < 500 else 502
        raise error_cls(f"Groq {action} failed: {e.message}", status=status) from e
    except groq.APIError as e:  # connection errors and timeouts
        raise error_cls(f"Could not reach Groq: {e.message}", status=502) from e
