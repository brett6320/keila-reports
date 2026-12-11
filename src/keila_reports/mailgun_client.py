"""Read-only Mailgun Logs API client (POST /v1/analytics/logs is a query, not a write)."""
from __future__ import annotations

import math
from datetime import datetime
from email.utils import format_datetime
from typing import Iterator
from urllib.parse import parse_qs, urlparse

import requests

from .http import ApiError, request_json

EVENTS = ["accepted", "delivered", "failed", "opened", "clicked", "unsubscribed", "complained", "rejected"]
PAGE_LIMIT = 100  # documented maximum
MAX_PAGES = 20_000


def build_query(start: datetime, end: datetime, domain: str, recipient: str | None) -> dict:
    conditions = [{"attribute": "domain", "comparator": "=", "values": [{"label": domain, "value": domain}]}]
    if recipient:
        conditions.append({"attribute": "recipient", "comparator": "=", "values": [{"label": recipient, "value": recipient}]})
    hours = max(1, math.ceil((end - start).total_seconds() / 3600))
    return {
        "start": format_datetime(start),
        "end": format_datetime(end),
        # The docs mark `duration` required and say it overrides `start`; sending a covering value satisfies both readings.
        "duration": f"{hours}h",
        "events": EVENTS,
        "filter": {"AND": conditions},
        "include_totals": True,
        "pagination": {"sort": "timestamp:asc", "limit": PAGE_LIMIT},
    }


def _next_token(pagination: dict) -> str | None:
    nxt = (pagination or {}).get("next")
    if not nxt:
        return None
    if nxt.startswith("http"):
        vals = parse_qs(urlparse(nxt).query).get("token")
        return vals[0] if vals else None
    return nxt


class MailgunClient:
    def __init__(self, api_key: str, domain: str, base_url: str, session: requests.Session | None = None):
        self.domain = domain.lower()
        self.base = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.session.auth = ("api", api_key)

    def logs(self, start: datetime, end: datetime, recipient: str | None = None) -> Iterator[dict]:
        query = build_query(start, end, self.domain, recipient)
        want = recipient.lower() if recipient else None
        seen_tokens: set[str] = set()
        for _ in range(MAX_PAGES):
            body = request_json(self.session, "Mailgun", "POST", f"{self.base}/v1/analytics/logs", json=query, timeout=60)
            items = body.get("items")
            if not isinstance(items, list):
                raise ApiError("Mailgun", "unexpected response shape: no 'items' list")
            for item in items:
                # The Logs API is account-wide: enforce domain/recipient again locally.
                dom = ((item.get("domain") or {}).get("name") or "").lower()
                if dom and dom != self.domain:
                    continue
                if want and (item.get("recipient") or "").lower() != want:
                    continue
                yield item
            token = _next_token(body.get("pagination") or {})
            if not items or not token or token in seen_tokens:
                return
            seen_tokens.add(token)
            query["pagination"]["token"] = token
        raise ApiError("Mailgun", f"gave up after {MAX_PAGES} pages")
