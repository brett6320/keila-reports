"""Shared HTTP helper: one call, no retries, and the real error surfaced (never headers)."""
from __future__ import annotations

import requests


class ApiError(Exception):
    def __init__(self, service: str, message: str, status: int | None = None):
        super().__init__(f"{service}: {message}")
        self.service = service
        self.status = status


def _excerpt(resp: requests.Response, limit: int = 500) -> str:
    text = (resp.text or "").strip().replace("\n", " ")
    return text[:limit] + ("..." if len(text) > limit else "")


def request_json(session: requests.Session, service: str, method: str, url: str, **kwargs):
    kwargs.setdefault("timeout", 30)
    try:
        resp = session.request(method, url, **kwargs)
    except requests.RequestException as exc:
        # Exception text from requests can embed the URL but never the auth header.
        raise ApiError(service, f"request to {url} failed: {type(exc).__name__}: {exc}") from exc
    if resp.status_code == 429:
        retry = resp.headers.get("Retry-After", "unknown")
        raise ApiError(service, f"rate limited (HTTP 429), Retry-After={retry}s. Re-run later or narrow the date range.", 429)
    if resp.status_code in (401, 403):
        raise ApiError(service, f"authentication/authorization failed (HTTP {resp.status_code}): {_excerpt(resp)}", resp.status_code)
    if resp.status_code >= 400:
        raise ApiError(service, f"HTTP {resp.status_code} from {method} {url}: {_excerpt(resp)}", resp.status_code)
    try:
        return resp.json()
    except ValueError as exc:
        raise ApiError(service, f"HTTP {resp.status_code} from {url} was not JSON: {_excerpt(resp, 200)}", resp.status_code) from exc
