"""Small HTTP helper shared by both API clients: timeout + retry + backoff."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable

import requests

from nairawatch import config

logger = logging.getLogger(__name__)


@dataclass
class HttpResult:
    """Outcome of trying one URL."""

    content: bytes | None = None   # raw body, exactly as received
    status: str = "failed"         # "ok" | "not_found" | "failed"
    attempts: int = 0
    error: str = ""


def get_with_retry(
    session: requests.Session,
    url: str,
    validate: Callable[[bytes], None] | None = None,
    timeout: float = config.HTTP_TIMEOUT_SECONDS,
    max_retries: int = config.HTTP_MAX_RETRIES,
    backoff: float = config.HTTP_BACKOFF_SECONDS,
) -> HttpResult:
    """GET `url`, retrying on network errors, 5xx/429 and invalid bodies.

    * 404 is not retried - the file simply does not exist ("some days may be
      missing").
    * `validate(content)` may raise ValueError to reject a body (for example,
      broken JSON) which counts as a failed attempt.
    """
    result = HttpResult()
    for attempt in range(1, max_retries + 1):
        result.attempts = attempt
        try:
            response = session.get(url, timeout=timeout)
            if response.status_code == 404:
                result.status, result.error = "not_found", "HTTP 404"
                return result
            response.raise_for_status()
            if validate is not None:
                validate(response.content)
            result.content, result.status, result.error = response.content, "ok", ""
            return result
        except (requests.RequestException, ValueError) as exc:
            result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"
            logger.warning(
                "Attempt %d/%d failed for %s -> %s", attempt, max_retries, url, result.error
            )
            if attempt < max_retries:
                time.sleep(backoff * 2 ** (attempt - 1))
    return result
