import copy
import json
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text())


class FakeResponse:
    def __init__(self, status=200, body=None, text=None, headers=None):
        self.status_code = status
        self._body = body
        self.text = text if text is not None else json.dumps(body)
        self.headers = headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


class FakeSession:
    """Stands in for requests.Session; `handler(method, url, **kw)` returns a FakeResponse. Records calls."""

    def __init__(self, handler):
        self.handler = handler
        self.headers = {}
        self.auth = None
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, copy.deepcopy(kw)))
        return self.handler(method, url, **kw)


def keila_handler(method, url, params=None, **kw):
    assert method == "GET", "Keila client must be read-only"
    page = (params or {}).get("paginate[page]", 0)
    if url.endswith("/api/v1/campaigns"):
        return FakeResponse(body=load(f"keila_campaigns_p{page}.json"))
    if url.endswith("/api/v1/contacts"):
        return FakeResponse(body=load("keila_contacts.json"))
    if "/api/v1/contacts/" in url:
        cid = url.rsplit("/", 1)[1]
        match = [c for c in load("keila_contacts.json")["data"] if c["id"] == cid]
        return FakeResponse(body={"data": match[0]}) if match else FakeResponse(404, text="not found")
    return FakeResponse(404, text="unknown")


def mailgun_handler(method, url, json=None, **kw):
    assert method == "POST" and url.endswith("/v1/analytics/logs")
    token = json["pagination"].get("token")
    return FakeResponse(body=load("mailgun_logs_page2.json" if token == "tok-page-2" else "mailgun_logs_page1.json"))


@pytest.fixture
def keila_session():
    return FakeSession(keila_handler)


@pytest.fixture
def mailgun_session():
    return FakeSession(mailgun_handler)
