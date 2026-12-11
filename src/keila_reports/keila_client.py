"""Read-only Keila REST API client (/api/v1). Only GET requests are made."""
from __future__ import annotations

import json
from typing import Iterator

import requests

from .http import ApiError, request_json

MAX_PAGES = 10_000


class KeilaClient:
    def __init__(self, base_url: str, token: str, session: requests.Session | None = None, page_size: int = 500):
        self.base = base_url.rstrip("/")
        self.page_size = page_size
        self.session = session or requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/json"})

    def _get(self, path: str, params: dict | None = None):
        return request_json(self.session, "Keila", "GET", f"{self.base}/api/v1{path}", params=params)

    def _paginate(self, path: str, params: dict | None = None) -> Iterator[dict]:
        page = 0
        while page < MAX_PAGES:
            q = dict(params or {})
            q["paginate[page]"] = page
            q["paginate[page_size]"] = self.page_size
            body = self._get(path, q)
            data = body.get("data")
            if not isinstance(data, list):
                raise ApiError("Keila", f"unexpected response shape from {path}: no 'data' list")
            yield from data
            page_count = (body.get("meta") or {}).get("page_count")
            page += 1
            if not data or page_count is None or page >= page_count:
                return
        raise ApiError("Keila", f"gave up after {MAX_PAGES} pages of {path}")

    def campaigns(self) -> list[dict]:
        return list(self._paginate("/campaigns"))

    def contacts(self) -> list[dict]:
        return list(self._paginate("/contacts"))

    def contact_by_id(self, contact_id: str) -> dict:
        return self._get(f"/contacts/{contact_id}")["data"]

    def contact_by_email(self, email: str) -> dict | None:
        # $like treats % and _ as wildcards, so always re-check the exact address client-side.
        flt = json.dumps({"email": {"$like": email}})
        for c in self._paginate("/contacts", {"filter": flt}):
            if (c.get("email") or "").lower() == email.lower():
                return c
        return None
