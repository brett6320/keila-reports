import pytest
from datetime import datetime, timezone

from keila_reports.http import ApiError
from keila_reports.keila_client import KeilaClient
from keila_reports.mailgun_client import MailgunClient, build_query
from conftest import FakeResponse, FakeSession

UTC = timezone.utc
START, END = datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 11, tzinfo=UTC)


def test_keila_paginates_campaigns_and_sends_bearer(keila_session):
    kc = KeilaClient("https://keila.example.org/", "SECRET-TOKEN", keila_session, page_size=2)
    camps = kc.campaigns()
    assert [c["id"] for c in camps] == ["mc_1", "mc_2", "mc_3"]
    pages = [kw["params"]["paginate[page]"] for _, _, kw in keila_session.calls]
    assert pages == [0, 1]
    assert keila_session.headers["Authorization"] == "Bearer SECRET-TOKEN"
    assert keila_session.calls[0][1] == "https://keila.example.org/api/v1/campaigns"


def test_keila_contact_by_email_rechecks_exact_match(keila_session):
    kc = KeilaClient("https://keila.example.org", "t", keila_session)
    assert kc.contact_by_email("ALICE@example.com")["id"] == "c_1"
    assert kc.contact_by_email("nobody@example.com") is None


def test_mailgun_paginates_filters_foreign_domain(mailgun_session):
    mc = MailgunClient("KEY", "example.org", "https://api.mailgun.net", mailgun_session)
    items = list(mc.logs(START, END))
    assert len(items) == 15  # 16 fixture items minus the other.net one
    assert all(i["domain"]["name"] == "example.org" for i in items)
    tokens = [kw["json"]["pagination"].get("token") for _, _, kw in mailgun_session.calls]
    assert tokens == [None, "tok-page-2"]
    assert mailgun_session.auth == ("api", "KEY")


def test_mailgun_recipient_filter_enforced_locally(mailgun_session):
    mc = MailgunClient("KEY", "example.org", "https://api.mailgun.net", mailgun_session)
    items = list(mc.logs(START, END, recipient="Alice@Example.com"))
    assert items and {i["recipient"] for i in items} == {"alice@example.com"}


def test_query_shape():
    q = build_query(START, END, "example.org", "a@b.c")
    assert q["duration"] == "240h" and q["pagination"]["limit"] == 100
    assert [c["attribute"] for c in q["filter"]["AND"]] == ["domain", "recipient"]


@pytest.mark.parametrize("status,needle", [(429, "rate limited"), (401, "authentication"), (500, "HTTP 500")])
def test_errors_are_clear_and_not_retried(status, needle):
    s = FakeSession(lambda *a, **k: FakeResponse(status, text="boom", headers={"Retry-After": "30"}))
    with pytest.raises(ApiError) as e:
        KeilaClient("https://k.example.org", "SECRET-TOKEN", s).campaigns()
    assert needle in str(e.value)
    assert "SECRET-TOKEN" not in str(e.value)
    assert len(s.calls) == 1


def test_non_json_body_reported():
    s = FakeSession(lambda *a, **k: FakeResponse(200, text="<html>proxy page</html>"))
    with pytest.raises(ApiError, match="not JSON"):
        MailgunClient("K", "example.org", "https://api.mailgun.net", s).logs(START, END).__next__()
