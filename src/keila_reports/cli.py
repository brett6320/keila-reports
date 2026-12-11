"""keila-report CLI."""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from . import __version__
from .config import Config, ConfigError, load_config
from .correlate import build_messages, match_campaigns
from .http import ApiError
from .keila_client import KeilaClient
from .mailgun_client import MailgunClient, build_query
from .render import render_html, render_pdf
from .report import build_report

ENV_NAMES = ["KEILA_BASE_URL", "KEILA_API_TOKEN", "MAILGUN_API_KEY", "MAILGUN_DOMAIN", "MAILGUN_REGION", "MAILGUN_BASE_URL"]


def parse_when(value: str, *, end_of_day: bool = False) -> datetime:
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            d = datetime.strptime(value, "%Y-%m-%d").date()
            if end_of_day:
                return datetime.combine(d + timedelta(days=1), time.min, tzinfo=timezone.utc)
            return datetime.combine(d, time.min, tzinfo=timezone.utc)
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid date {value!r}; use YYYY-MM-DD or ISO 8601")
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="keila-report", description="Email delivery report: Keila campaigns correlated with Mailgun delivery logs.")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--user", metavar="EMAIL_OR_KEILA_ID", help="report on one recipient (email address, or Keila contact id)")
    g.add_argument("--all", action="store_true", help="report on all recipients")
    p.add_argument("--from", dest="start", type=parse_when, metavar="DATE", help="start (YYYY-MM-DD or ISO 8601, UTC). Default: 7 days ago")
    p.add_argument("--to", dest="end", type=lambda v: parse_when(v, end_of_day=True), metavar="DATE", help="end, inclusive for plain dates. Default: now")
    p.add_argument("--format", default="html,pdf", help="comma list of html,pdf (default: html,pdf)")
    p.add_argument("--out", default="reports", type=Path, help="output directory (default: ./reports)")
    p.add_argument("--match-window-hours", type=float, default=72, help="how long after a campaign's sent_at its messages may be accepted by Mailgun (default 72)")
    p.add_argument("--sender-filter", metavar="TEXT", help="only keep Mailgun messages whose From header contains TEXT (case-insensitive)")
    p.add_argument("--no-keila-contacts", action="store_true", help="do not fetch Keila contacts (skips the Keila status column)")
    p.add_argument("--pdf-max-rows", type=int, default=2000, help="max rows per table in the PDF (default 2000; HTML always has all rows)")
    p.add_argument("--dry-run", action="store_true", help="show what would be fetched and written, make no network calls")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._@-]+", "_", text)[:80]


def _write(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.chmod(path, 0o600)


def dry_run(args, start, end, formats) -> None:
    domain = os.environ.get("MAILGUN_DOMAIN", "<MAILGUN_DOMAIN>")
    recipient = args.user if args.user and "@" in args.user else None
    print("DRY RUN: no network calls, nothing written.")
    print("Environment (names only):", ", ".join(f"{n}={'set' if os.environ.get(n) else 'unset'}" for n in ENV_NAMES))
    print(f"Scope: {'all recipients' if args.all else args.user}   Range: {start.isoformat()} -> {end.isoformat()}")
    print("Would call, read-only:")
    print("  Keila   GET  /api/v1/campaigns (paginated)")
    if args.user and "@" not in args.user:
        print(f"  Keila   GET  /api/v1/contacts/{args.user} (to resolve the email address)")
    elif args.user:
        print("  Keila   GET  /api/v1/contacts?filter=... (best-effort status lookup)")
    elif not args.no_keila_contacts:
        print("  Keila   GET  /api/v1/contacts (paginated)")
    q = build_query(start, end, domain, recipient)
    print("  Mailgun POST /v1/analytics/logs (paginated), body:")
    for k in ("start", "end", "duration", "events", "filter", "pagination"):
        print(f"    {k}: {q[k]}")
    print(f"Would write to {args.out}/: " + ", ".join(f"keila-delivery_<scope>_<dates>.{f}" for f in formats))


def run(args, cfg: Config, keila: KeilaClient | None = None, mailgun: MailgunClient | None = None, log=print) -> list[Path]:
    start = args.start or (datetime.now(timezone.utc) - timedelta(days=7))
    end = args.end or datetime.now(timezone.utc)
    formats = [f.strip() for f in args.format.split(",") if f.strip()]
    keila = keila or KeilaClient(cfg.keila_base_url, cfg.keila_token)
    mailgun = mailgun or MailgunClient(cfg.mailgun_api_key, cfg.mailgun_domain, cfg.mailgun_base_url)

    contacts: dict[str, dict] = {}
    contact_note = ""
    recipient = None
    if args.user:
        if "@" in args.user:
            recipient = args.user.strip().lower()
        else:
            contact = keila.contact_by_id(args.user)
            recipient = (contact.get("email") or "").lower()
            if not recipient:
                raise ApiError("Keila", f"contact {args.user} has no email address")
            contacts[recipient] = contact
        if recipient not in contacts and not args.no_keila_contacts:
            found = keila.contact_by_email(recipient)
            if found:
                contacts[recipient] = found
        c = contacts.get(recipient)
        contact_note = (f"Keila contact status: {c.get('status')}; double opt-in: {c.get('double_opt_in_at') or 'no'}"
                        if c else "Not found as a Keila contact (message history is still shown from Mailgun).")
    elif not args.no_keila_contacts:
        contacts = {(c.get("email") or "").lower(): c for c in keila.contacts()}

    log("Fetching Keila campaigns...")
    campaigns = keila.campaigns()
    log("Fetching Mailgun logs...")
    items = list(mailgun.logs(start, end, recipient))
    messages, skipped = build_messages(items)
    if args.sender_filter:
        needle = args.sender_filter.lower()
        messages = [m for m in messages if needle in m.sender.lower()]
    unmatchable = match_campaigns(messages, campaigns, args.match_window_hours)
    report = build_report(messages=messages, campaigns=campaigns, contacts=contacts, unmatchable=unmatchable, start=start, end=end,
                          scope=recipient or "all", domain=cfg.mailgun_domain, window_hours=args.match_window_hours,
                          skipped_items=skipped, contact_note=contact_note)

    args.out.mkdir(parents=True, exist_ok=True)
    base = f"keila-delivery_{_slug(recipient or 'all')}_{start:%Y%m%d}-{end:%Y%m%d}"
    written = []
    if "html" in formats:
        path = args.out / f"{base}.html"
        _write(path, render_html(report).encode("utf-8"))
        written.append(path)
    if "pdf" in formats:
        path = args.out / f"{base}.pdf"
        _write(path, render_pdf(report, args.pdf_max_rows))
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    formats = [f.strip() for f in args.format.split(",") if f.strip()]
    if not formats or any(f not in ("html", "pdf") for f in formats):
        parser.error("--format must be a comma list of html,pdf")
    start = args.start or (datetime.now(timezone.utc) - timedelta(days=7))
    end = args.end or datetime.now(timezone.utc)
    if start >= end:
        parser.error("--from must be before --to")
    if args.dry_run:
        dry_run(args, start, end, formats)
        return 0
    try:
        cfg = load_config()
        for path in run(args, cfg):
            print(f"Wrote {path}")
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except (ApiError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
