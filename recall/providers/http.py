"""Minimal JSON-over-HTTP helper (stdlib only) mapping failures to provider errors."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .base import ProviderError, ProviderUnavailable, RateLimitError


def post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None,
              timeout: float = 120.0, service: str = "the provider") -> dict[str, Any]:
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        if exc.code == 429:
            retry = exc.headers.get("Retry-After", "")
            raise RateLimitError(f"{service} rate-limited the request (HTTP 429)",
                                 float(retry) if retry.replace(".", "", 1).isdigit() else None) from exc
        if exc.code in (401, 403):
            raise ProviderError(f"{service} rejected the API key (HTTP {exc.code}). Check it. {body}") from exc
        raise ProviderError(f"{service} returned HTTP {exc.code}: {body}") from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ProviderUnavailable(f"Could not reach {service} ({reason}). Check your network.") from exc
    except ValueError as exc:
        raise ProviderError(f"{service} returned a non-JSON response") from exc
