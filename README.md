# keila-reports

Email delivery reports for [Keila](https://github.com/pentacent/keila), as a single CLI that writes **HTML** and **PDF**.

## Why Keila plus Mailgun

Keila's REST API (`/api/v1`) exposes contacts and campaigns but **no delivery data**: no sent, failed, opened, clicked, bounced or
unsubscribed events, and no per-campaign stats (checked against Keila `main`, v0.40.2). Keila sends through Mailgun, so this tool
takes delivery events from the **Mailgun Logs API** and campaign/contact metadata from the **Keila API**, and joins them.

## What the join can and cannot do

**Exact matching (needs a Keila patch).** Stock Keila does not tag outgoing mail with a campaign id, and its API does not return the
Mailgun message id it stores. `keila-patch/0001-mailgun-tag-campaign-and-message-ids.patch` makes Keila's Mailgun sender attach
`keila_campaign_id` and `keila_message_id` as Mailgun custom variables (`X-Mailgun-Variables`). Mailgun returns them as `user-variables`
in its Logs API, and this tool then matches those messages **exactly**, whatever the subject or send time. Only mail sent after the patched
Keila is deployed carries the tags. Apply with `git apply` in a Keila checkout. It touches `delivery_worker.ex` and the Mailgun sender adapter, and adds one test file. It was syntax-checked and its core function run against Swoosh 1.30.0, but not compiled inside Keila or run against live Mailgun.

Mail without tags (sent before the patch, or by an unpatched Keila) falls back to a **heuristic**:
a Mailgun message belongs to a campaign when the subject matches (case and whitespace insensitive) and Mailgun accepted it between
5 minutes before the campaign's `sent_at` and `--match-window-hours` (default 72) after it. The report's Match column and warnings say which method was used.

- Heuristic only: campaign subjects containing Liquid (`{{ ... }}` / `{% ... %}`) are rendered per recipient and **cannot** be matched. They are flagged in the report unless tagged mail matched them exactly.
- Two campaigns with the same subject in overlapping windows: the most recent `sent_at` wins.
- Mail that matches nothing (double opt-in, system mail, Liquid subjects) is listed as "(not matched)".
- Per-recipient delivery history (sent, delivered, failed/bounced, deferred, opened, clicked, complaint, unsubscribed) comes straight from Mailgun and is accurate regardless of matching.
- Opens/clicks are Mailgun's. If tracking is off for the domain they read 0. Keila's own open/click tracking is not in its API.
- Mailgun log retention depends on your plan. The report warns when the requested start is earlier than the oldest record returned.

## Install

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[pdf]'     # drop [pdf] for HTML only
```

PDF uses [WeasyPrint](https://doc.courtbouillon.org/weasyprint/) and needs Pango on the system
(Debian/Ubuntu: `apt install libpango-1.0-0 libpangoft2-1.0-0`; macOS: `brew install pango`). If it is missing, the tool says so and you
can still use `--format html`.

## Configuration (environment variables only)

| Variable | Required | Notes |
|---|---|---|
| `KEILA_BASE_URL` | yes | e.g. `https://keila.example.com` (https required; http only for localhost) |
| `KEILA_API_TOKEN` | yes | Keila project API key (Bearer). Read-only calls are made |
| `MAILGUN_API_KEY` | yes | Mailgun API key. Prefer a key limited to read access to logs |
| `MAILGUN_DOMAIN` | yes | The sending domain Keila's sender uses |
| `MAILGUN_REGION` | no | `us` (default) or `eu` |
| `MAILGUN_BASE_URL` | no | Overrides the region |

Secrets are never printed, logged or written to reports. Do not put them in files in this repo (`.env` is git-ignored).

## Usage

```bash
keila-report --all --from 2026-12-01 --to 2026-12-10            # everyone, HTML + PDF into ./reports
keila-report --user alice@example.com --format html             # one recipient
keila-report --user c_abc123 --out /secure/dir                  # by Keila contact id
keila-report --all --dry-run                                    # show what would be called, no network
```

Options: `--from/--to` (YYYY-MM-DD or ISO 8601, UTC; default last 7 days; a plain `--to` date is inclusive), `--format html,pdf`, `--out DIR`,
`--match-window-hours N`, `--sender-filter TEXT` (keep only mail whose From contains TEXT), `--no-keila-contacts`, `--pdf-max-rows N`
(PDF only; HTML always has every row).

Exit codes: 0 ok, 1 API/runtime error (message names the service and HTTP status), 2 configuration error.
There are no automatic retries: a 429 reports `Retry-After` and stops, so re-run later or narrow the range.

## Output

- **HTML**: self-contained (inline CSS/JS, no CDN). Dark by default with a light/dark toggle; every table has a filter box and click-to-sort headers.
- **PDF**: same data, light print styling, tables capped at `--pdf-max-rows`.
- Files are written `0600`. **They contain recipient email addresses.** The default `reports/` directory is git-ignored; keep output local.

## Tests

```bash
pip install -e '.[pdf,test]' && pytest
```

Tests use recorded/mocked fixtures in `tests/fixtures` (no network). Not covered by tests: a live Keila or Mailgun call.

## Untested against live services

The Mailgun request/response handling follows the published Logs API reference (`POST /v1/analytics/logs`, basic auth `api:KEY`, 100 items per page, token
pagination) but has **not** been run against a real account. Known unverified points: event name values, the `=` comparator in filters, the exact
form of `pagination.next` (a bare token or a URL are both handled), and `@timestamp` format (ISO 8601, RFC 2822 and epoch are all parsed).
Keila handling follows the `main` branch source: Bearer auth, 0-based `paginate[page]`, `meta.page_count`.
