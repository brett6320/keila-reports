"""Aggregate correlated messages into the data structure both renderers consume."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from .correlate import Message, parse_ts

STAT_KEYS = ["messages", "delivered", "failed", "deferred", "rejected", "opened", "clicked", "complained", "unsubscribed"]


def _count(msgs: list[Message]) -> dict:
    c = dict.fromkeys(STAT_KEYS, 0)
    for m in msgs:
        c["messages"] += 1
        if m.status in ("delivered", "failed", "deferred", "rejected"):
            c[m.status] += 1
        c["opened"] += bool(m.opened_at)
        c["clicked"] += bool(m.clicked_at)
        c["complained"] += bool(m.complained_at)
        c["unsubscribed"] += bool(m.unsubscribed_at)
    return c


def _iso(dt: datetime | None) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if dt else ""


def build_report(*, messages: list[Message], campaigns: list[dict], contacts: dict[str, dict],
                 unmatchable: list[dict], start: datetime, end: datetime, scope: str,
                 domain: str, window_hours: float, skipped_items: int = 0, contact_note: str = "") -> dict:
    by_campaign: dict[str | None, list[Message]] = defaultdict(list)
    for m in messages:
        by_campaign[m.campaign_id].append(m)

    camp_rows = []
    for c in campaigns:
        msgs = by_campaign.get(str(c.get("id")), [])
        liquid = any(u is c for u in unmatchable)
        if not msgs and not liquid:
            continue
        camp_rows.append({"id": str(c.get("id")), "subject": (c.get("subject") or "") + (" [Liquid subject: cannot be matched]" if liquid else ""), "sent_at": _iso(parse_ts(c.get("sent_at"))),
                          "liquid": liquid, **_count(msgs)})

    by_rcpt: dict[str, list[Message]] = defaultdict(list)
    for m in messages:
        by_rcpt[m.recipient].append(m)
    rcpt_rows = []
    for rcpt, msgs in by_rcpt.items():
        contact = contacts.get(rcpt) or {}
        last = max((m.accepted_at for m in msgs if m.accepted_at), default=None)
        rcpt_rows.append({"recipient": rcpt, "keila_status": contact.get("status", "not found" if contacts else ""),
                          "last_message": _iso(last), **_count(msgs)})

    msg_rows = [{
        "recipient": m.recipient, "accepted_at": _iso(m.accepted_at), "subject": m.subject,
        "campaign": m.campaign_subject or ("" if m.campaign_id else "(not matched)"),
        "match": {"tag": "exact (tag)", "heuristic": "heuristic"}.get(m.match_method, ""), "status": m.status,
        "opened_at": _iso(m.opened_at), "clicked_at": _iso(m.clicked_at),
        "complained_at": _iso(m.complained_at), "unsubscribed_at": _iso(m.unsubscribed_at),
        "failure": m.failure_reason,
    } for m in messages]

    earliest = min((m.first_seen for m in messages if m.first_seen), default=None)
    warnings = []
    if earliest and (earliest - start).total_seconds() > 86400:
        warnings.append(f"Earliest Mailgun record found is {_iso(earliest)} UTC but the report starts {_iso(start)} UTC. "
                        "Mailgun log retention depends on the plan, so older deliveries may be missing.")
    if not messages:
        warnings.append("No Mailgun delivery records were found for this scope and date range.")
    exact = sum(1 for m in messages if m.match_method == "tag")
    heur = sum(1 for m in messages if m.match_method == "heuristic")
    if heur:
        warnings.append(f"{heur} message(s) were matched to a campaign by subject and send time (heuristic); "
                        f"{exact} were matched exactly from Keila tags.")
    unmatched = len(by_campaign.get(None, []))
    if unmatched:
        warnings.append(f"{unmatched} message(s) could not be matched to a Keila campaign (transactional/system mail, "
                        "Liquid-personalised subjects, or sent outside the match window).")
    if unmatchable:
        warnings.append(f"{len(unmatchable)} sent campaign(s) have Liquid in the subject and cannot be matched by subject.")
    if skipped_items:
        warnings.append(f"{skipped_items} Mailgun log item(s) were skipped (missing recipient or event).")
    warnings.append("Opens and clicks come from Mailgun tracking only. If tracking is off for the domain they read 0. "
                    "Keila's own open/click tracking is not available through its API.")

    return {
        "scope": scope, "domain": domain, "start": _iso(start), "end": _iso(end), "generated_at": _iso(datetime.now(timezone.utc)),
        "match_window_hours": window_hours, "totals": _count(messages), "campaigns": camp_rows,
        "recipients": rcpt_rows, "messages": msg_rows, "warnings": warnings, "contact_note": contact_note,
    }
