"""Turn Mailgun log items into per-message delivery records and match them to Keila campaigns.

Mail sent by a patched Keila (see keila-patch/) carries `keila_campaign_id` / `keila_message_id` as Mailgun
user-variables, which gives an exact match. Mail without them falls back to a heuristic, because Keila's API
has no message ids: same subject (case/whitespace-insensitive)
and the Mailgun `accepted` time falls in [campaign.sent_at - slack, campaign.sent_at + window].
Subjects containing Liquid ({{ }} / {% %}) are rendered per recipient and cannot be matched.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

SLACK = timedelta(minutes=5)


def parse_ts(value) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    s = str(value).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(s)
        except (TypeError, ValueError):
            try:
                dt = datetime.fromtimestamp(float(s), tz=timezone.utc)
            except ValueError:
                return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def norm_subject(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().casefold()


def has_liquid(s: str | None) -> bool:
    return bool(s and ("{{" in s or "{%" in s))


def norm_message_id(s: str | None) -> str:
    return (s or "").strip().strip("<>")


def parse_user_variables(item: dict) -> dict:
    """Mailgun returns user-variables as an object or a JSON string; anything else yields {}."""
    raw = item.get("user-variables", item.get("user_variables"))
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


@dataclass
class Message:
    message_id: str
    recipient: str
    subject: str = ""
    sender: str = ""
    accepted_at: datetime | None = None
    delivered_at: datetime | None = None
    failed_at: datetime | None = None
    failure_severity: str = ""
    failure_reason: str = ""
    rejected: bool = False
    opened_at: datetime | None = None
    clicked_at: datetime | None = None
    complained_at: datetime | None = None
    unsubscribed_at: datetime | None = None
    first_seen: datetime | None = None
    campaign_id: str | None = None
    campaign_subject: str = ""
    keila_campaign_id: str | None = None
    keila_message_id: str | None = None
    match_method: str = ""
    events: list[tuple[datetime | None, str]] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.rejected:
            return "rejected"
        if self.failed_at and self.failure_severity == "permanent":
            return "failed"
        if self.delivered_at:
            return "delivered"
        if self.failed_at:
            return "deferred"
        return "accepted"


def _fail_reason(item: dict) -> str:
    ds = item.get("delivery-status") or {}
    parts = [str(ds.get("code") or ""), ds.get("message") or ds.get("description") or item.get("reason") or ""]
    return " ".join(p for p in parts if p).strip()


def _earliest(cur, new):
    return new if cur is None or (new is not None and new < cur) else cur


def build_messages(items) -> tuple[list[Message], int]:
    """Group log items by (message-id, recipient). Returns (messages, count of items skipped as unusable)."""
    by_key: dict[tuple[str, str], Message] = {}
    skipped = 0
    for item in items:
        headers = (item.get("message") or {}).get("headers") or {}
        mid = norm_message_id(headers.get("message-id"))
        rcpt = (item.get("recipient") or "").strip().lower()
        event = item.get("event")
        if not rcpt or not event:
            skipped += 1
            continue
        key = (mid or f"unknown:{item.get('id')}", rcpt)
        m = by_key.setdefault(key, Message(message_id=mid, recipient=rcpt))
        ts = parse_ts(item.get("@timestamp") or item.get("timestamp"))
        m.events.append((ts, event))
        m.first_seen = _earliest(m.first_seen, ts)
        m.subject = m.subject or headers.get("subject") or ""
        m.sender = m.sender or headers.get("from") or ""
        uv = parse_user_variables(item)
        m.keila_campaign_id = m.keila_campaign_id or (str(uv["keila_campaign_id"]) if uv.get("keila_campaign_id") else None)
        m.keila_message_id = m.keila_message_id or (str(uv["keila_message_id"]) if uv.get("keila_message_id") else None)
        if event == "accepted":
            m.accepted_at = _earliest(m.accepted_at, ts)
        elif event == "delivered":
            m.delivered_at = _earliest(m.delivered_at, ts)
        elif event == "failed":
            m.failed_at = _earliest(m.failed_at, ts)
            sev = (item.get("severity") or "").lower()
            # a permanent failure outranks earlier temporary ones
            if sev == "permanent" or not m.failure_severity:
                m.failure_severity = sev
                m.failure_reason = _fail_reason(item)
        elif event == "rejected":
            m.rejected = True
            m.failure_reason = m.failure_reason or item.get("reason") or ""
        elif event == "opened":
            m.opened_at = _earliest(m.opened_at, ts)
        elif event == "clicked":
            m.clicked_at = _earliest(m.clicked_at, ts)
        elif event == "complained":
            m.complained_at = _earliest(m.complained_at, ts)
        elif event == "unsubscribed":
            m.unsubscribed_at = _earliest(m.unsubscribed_at, ts)
    messages = list(by_key.values())
    for m in messages:
        m.accepted_at = m.accepted_at or m.first_seen
    messages.sort(key=lambda m: (m.accepted_at or datetime.min.replace(tzinfo=timezone.utc), m.recipient))
    return messages, skipped


def match_campaigns(messages: list[Message], campaigns: list[dict], window_hours: float = 72) -> list[dict]:
    """Annotate messages with campaign_id/subject in place. Returns campaigns that cannot be matched (Liquid subjects).

    Messages carrying a keila_campaign_id user-variable are matched exactly. The rest use the subject/time heuristic.
    A Liquid-subject campaign is only reported as unmatchable if none of its messages were matched exactly.
    """
    window = timedelta(hours=window_hours)
    by_id = {str(c.get("id")): c for c in campaigns}
    exact_ids = set()
    for m in messages:
        if m.keila_campaign_id:
            m.campaign_id = m.keila_campaign_id
            m.campaign_subject = (by_id.get(m.keila_campaign_id) or {}).get("subject") or ""
            m.match_method = "tag"
            exact_ids.add(m.keila_campaign_id)
    usable = []
    unmatchable = []
    for c in campaigns:
        sent = parse_ts(c.get("sent_at"))
        if sent is None:
            continue
        if has_liquid(c.get("subject")):
            if str(c.get("id")) not in exact_ids:
                unmatchable.append(c)
            continue
        usable.append((norm_subject(c.get("subject")), sent, c))
    for m in messages:
        if m.match_method or m.accepted_at is None:
            continue
        subj = norm_subject(m.subject)
        best = None
        for csub, sent, c in usable:
            if csub == subj and sent - SLACK <= m.accepted_at <= sent + window:
                if best is None or sent > best[0]:
                    best = (sent, c)
        if best:
            m.campaign_id = str(best[1].get("id"))
            m.campaign_subject = best[1].get("subject") or ""
            m.match_method = "heuristic"
    return unmatchable
