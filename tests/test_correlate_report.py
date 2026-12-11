from datetime import datetime, timezone

from conftest import load
from keila_reports.correlate import build_messages, match_campaigns, parse_ts
from keila_reports.report import build_report

UTC = timezone.utc


def _items():
    return [i for p in ("mailgun_logs_page1.json", "mailgun_logs_page2.json") for i in load(p)["items"]
            if i["domain"]["name"] == "example.org"]


def _campaigns():
    return load("keila_campaigns_p0.json")["data"] + load("keila_campaigns_p1.json")["data"]


def _by_rcpt(messages):
    return {m.recipient + ":" + m.message_id: m for m in messages}


def test_message_statuses():
    messages, skipped = build_messages(_items())
    assert skipped == 0 and len(messages) == 6
    m = {x.recipient + x.message_id[:2]: x for x in messages}
    assert m["alice@example.comm1"].status == "delivered" and m["alice@example.comm1"].clicked_at
    assert m["bob@example.comm2"].status == "failed" and "550" in m["bob@example.comm2"].failure_reason
    assert m["erin@example.comm4"].status == "deferred"
    assert m["carol@example.comm3"].unsubscribed_at


def test_campaign_matching_case_insensitive_and_liquid_unmatched():
    messages, _ = build_messages(_items())
    unmatchable = match_campaigns(messages, _campaigns())
    matched = {m.recipient for m in messages if m.campaign_id == "mc_1"}
    assert matched == {"alice@example.com", "bob@example.com", "carol@example.com", "erin@example.com"}
    assert [c["id"] for c in unmatchable] == ["mc_2"]
    unmatched = [m for m in messages if m.campaign_id is None]
    assert {m.subject for m in unmatched} == {"Hello Alice", "Confirm <b>your</b> subscription"}


def test_match_window_respected():
    messages, _ = build_messages(_items())
    match_campaigns(messages, _campaigns(), window_hours=0)
    assert all(m.campaign_id is None for m in messages)  # all accepted after sent_at + 0h


def test_report_totals_and_warnings():
    messages, skipped = build_messages(_items())
    unmatchable = match_campaigns(messages, _campaigns())
    contacts = {c["email"]: c for c in load("keila_contacts.json")["data"]}
    r = build_report(messages=messages, campaigns=_campaigns(), contacts=contacts, unmatchable=unmatchable,
                     start=datetime(2026, 12, 1, tzinfo=UTC), end=datetime(2026, 12, 11, tzinfo=UTC),
                     scope="all", domain="example.org", window_hours=72, skipped_items=skipped)
    t = r["totals"]
    assert (t["messages"], t["delivered"], t["failed"], t["deferred"], t["opened"], t["clicked"], t["unsubscribed"]) == (6, 4, 1, 1, 1, 1, 1)
    c1 = next(c for c in r["campaigns"] if c["id"] == "mc_1")
    assert (c1["messages"], c1["delivered"], c1["failed"]) == (4, 2, 1)
    assert all(c["id"] != "mc_3" for c in r["campaigns"])  # draft omitted
    assert any("Liquid" in w for w in r["warnings"]) and any("could not be matched" in w for w in r["warnings"])
    dave = next(x for x in r["recipients"] if x["recipient"] == "dave@example.com")
    assert dave["keila_status"] == "not found"


def test_retention_warning_when_range_starts_before_earliest_data():
    messages, _ = build_messages(_items())
    r = build_report(messages=messages, campaigns=[], contacts={}, unmatchable=[], start=datetime(2026, 11, 1, tzinfo=UTC),
                     end=datetime(2026, 12, 11, tzinfo=UTC), scope="all", domain="d", window_hours=72)
    assert any("retention" in w for w in r["warnings"])


def test_parse_ts_variants():
    assert parse_ts("2026-12-05T10:00:00Z") == datetime(2026, 12, 5, 10, tzinfo=UTC)
    assert parse_ts("Sat, 05 Dec 2026 10:00:00 +0000") == datetime(2026, 12, 5, 10, tzinfo=UTC)
    assert parse_ts(1780653600).tzinfo is not None
    assert parse_ts("garbage") is None


def _tagged_item(uv, event="accepted", ts="2026-12-06T09:00:00Z"):
    return {"id": "t-" + event, "event": event, "@timestamp": ts, "recipient": "zed@example.com",
            "domain": {"name": "example.org"}, "user-variables": uv,
            "message": {"headers": {"message-id": "<tag1@example.org>", "subject": "Hi Zed", "from": "n@example.org"}}}


def test_tagged_mail_matches_exactly_even_with_liquid_subject_and_outside_window():
    items = _items() + [_tagged_item({"keila_campaign_id": "mc_2", "keila_message_id": "mr_9"}),
                        _tagged_item('{"keila_campaign_id": "mc_2"}', event="delivered", ts="2026-12-06T09:00:05Z")]
    messages, _ = build_messages(items)
    unmatchable = match_campaigns(messages, _campaigns(), window_hours=0)
    tagged = [m for m in messages if m.recipient == "zed@example.com"]
    assert len(tagged) == 1 and tagged[0].campaign_id == "mc_2" and tagged[0].match_method == "tag"
    assert tagged[0].keila_message_id == "mr_9"
    assert unmatchable == []  # mc_2 is Liquid but has an exactly matched message


def test_untagged_mail_still_uses_heuristic_and_is_labelled():
    messages, _ = build_messages(_items() + [_tagged_item({"keila_campaign_id": "mc_2"})])
    match_campaigns(messages, _campaigns())
    assert {m.match_method for m in messages if m.campaign_id == "mc_1"} == {"heuristic"}
    report = build_report(messages=messages, campaigns=_campaigns(), contacts={}, unmatchable=[],
                          start=datetime(2026, 12, 1, tzinfo=UTC), end=datetime(2026, 12, 8, tzinfo=UTC),
                          scope="all", domain="example.org", window_hours=72)
    assert any("heuristic" in w and "1 were matched exactly" in w for w in report["warnings"])
    assert {r["match"] for r in report["messages"]} >= {"exact (tag)", "heuristic"}


def test_malformed_user_variables_ignored():
    messages, _ = build_messages([_tagged_item("not json"), _tagged_item(["x"], event="delivered")])
    assert messages[0].keila_campaign_id is None
