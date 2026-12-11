"""HTML (interactive, self-contained) and PDF (print) renderers over the same report dict."""
from __future__ import annotations

from html import escape

CAMPAIGN_COLS = [("subject", "Campaign subject", False), ("sent_at", "Sent (UTC)", False), ("messages", "Messages", True),
                 ("delivered", "Delivered", True), ("failed", "Failed", True), ("deferred", "Deferred", True),
                 ("opened", "Opened", True), ("clicked", "Clicked", True), ("complained", "Complaints", True),
                 ("unsubscribed", "Unsubs", True)]
RECIPIENT_COLS = [("recipient", "Recipient", False), ("keila_status", "Keila status", False), ("messages", "Messages", True),
                  ("delivered", "Delivered", True), ("failed", "Failed", True), ("deferred", "Deferred", True),
                  ("opened", "Opened", True), ("clicked", "Clicked", True), ("last_message", "Last message (UTC)", False)]
MESSAGE_COLS = [("accepted_at", "Accepted (UTC)", False), ("recipient", "Recipient", False), ("subject", "Subject", False),
                ("campaign", "Campaign", False), ("match", "Match", False), ("status", "Status", False), ("opened_at", "Opened", False),
                ("clicked_at", "Clicked", False), ("complained_at", "Complaint", False), ("unsubscribed_at", "Unsub", False),
                ("failure", "Failure detail", False)]
TOTAL_LABELS = [("messages", "Messages"), ("delivered", "Delivered"), ("failed", "Failed (permanent)"), ("deferred", "Deferred"),
                ("rejected", "Rejected"), ("opened", "Opened"), ("clicked", "Clicked"), ("complained", "Complaints"),
                ("unsubscribed", "Unsubscribed")]

CSS = """
:root{--bg:#0f1419;--fg:#e6edf3;--muted:#8b98a5;--card:#161c24;--line:#2a3340;--accent:#58a6ff;--row:#1b222b;--bad:#ff7b72;--ok:#56d364;--warn:#d29922}
:root[data-theme=light]{--bg:#fff;--fg:#1f2328;--muted:#59636e;--card:#f6f8fa;--line:#d0d7de;--accent:#0969da;--row:#f0f3f6;--bad:#cf222e;--ok:#1a7f37;--warn:#9a6700}
*{box-sizing:border-box}body{margin:0;padding:24px;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
h1{margin:0 0 4px;font-size:22px}h2{margin:28px 0 8px;font-size:16px}.sub{color:var(--muted)}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}
button,input{font:inherit;color:var(--fg);background:var(--card);border:1px solid var(--line);border-radius:6px;padding:6px 10px}
button{cursor:pointer}input{width:280px;max-width:100%}
.cards{display:flex;flex-wrap:wrap;gap:10px;margin:16px 0}.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 14px;min-width:120px}
.card b{display:block;font-size:20px}.card span{color:var(--muted);font-size:12px}
.warn{border-left:3px solid var(--warn);background:var(--card);padding:8px 12px;margin:6px 0;border-radius:4px}
.tools{display:flex;align-items:center;gap:12px;margin:6px 0}.count{color:var(--muted);font-size:12px}
.wrap{overflow-x:auto;border:1px solid var(--line);border-radius:8px}
table{border-collapse:collapse;width:100%}th,td{padding:6px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{background:var(--card);white-space:nowrap}th.sortable{cursor:pointer;user-select:none}
th[aria-sort=ascending]::after{content:" \\25B2";color:var(--accent)}th[aria-sort=descending]::after{content:" \\25BC";color:var(--accent)}
td.num,th.num{text-align:right}tbody tr:nth-child(even){background:var(--row)}
.s-failed,.s-rejected{color:var(--bad)}.s-delivered{color:var(--ok)}.s-deferred{color:var(--warn)}
.note{color:var(--muted);font-size:12px;margin-top:4px}
"""

PDF_CSS = """
@page{size:A4 landscape;margin:12mm}
body{background:#fff;color:#111;padding:0;font:9pt/1.35 sans-serif}h1{font-size:16pt}h2{font-size:11pt;margin-top:14pt}
.cards{display:flex;flex-wrap:wrap;gap:6pt;margin:8pt 0}.card{border:1px solid #bbb;padding:4pt 8pt;min-width:70pt}.card b{display:block;font-size:12pt}
table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid #ccc;padding:2pt 4pt;text-align:left;vertical-align:top;word-break:break-word}
th{background:#eee}td.num,th.num{text-align:right}.warn{border-left:3px solid #9a6700;padding:2pt 6pt;margin:3pt 0}.sub,.note{color:#555}
tr{page-break-inside:avoid}thead{display:table-header-group}
"""

JS = """
(function(){
var root=document.documentElement,btn=document.getElementById('theme');
try{var t=localStorage.getItem('kr-theme');if(t)root.dataset.theme=t;}catch(e){}
function label(){btn.textContent=root.dataset.theme==='dark'?'Light mode':'Dark mode';}label();
btn.addEventListener('click',function(){root.dataset.theme=root.dataset.theme==='dark'?'light':'dark';
try{localStorage.setItem('kr-theme',root.dataset.theme);}catch(e){}label();});
document.querySelectorAll('[data-table]').forEach(function(sec){
var table=sec.querySelector('table'),tbody=table.tBodies[0],rows=Array.prototype.slice.call(tbody.rows),
input=sec.querySelector('input'),count=sec.querySelector('.count');
function apply(){var q=input.value.toLowerCase().trim(),n=0;rows.forEach(function(r){
var show=!q||r.textContent.toLowerCase().indexOf(q)!==-1;r.hidden=!show;if(show)n++;});
count.textContent=n+' of '+rows.length+' rows';}
input.addEventListener('input',apply);apply();
table.querySelectorAll('th.sortable').forEach(function(th,i){th.addEventListener('click',function(){
var asc=th.getAttribute('aria-sort')!=='ascending',num=th.classList.contains('num');
table.querySelectorAll('th').forEach(function(o){o.removeAttribute('aria-sort');});
th.setAttribute('aria-sort',asc?'ascending':'descending');
rows.sort(function(a,b){var x=a.cells[i].dataset.v,y=b.cells[i].dataset.v;
if(num){x=parseFloat(x)||0;y=parseFloat(y)||0;return asc?x-y:y-x;}
x=x.toLowerCase();y=y.toLowerCase();return x<y?(asc?-1:1):x>y?(asc?1:-1):0;});
rows.forEach(function(r){tbody.appendChild(r);});});});});
})();
"""


def _table(title: str, cols, rows: list[dict], *, interactive: bool, note: str = "", max_rows: int | None = None) -> str:
    shown = rows if interactive or max_rows is None else rows[:max_rows]
    head = "".join(f'<th class="{"sortable " if interactive else ""}{"num" if num else ""}">{escape(label)}</th>' for _, label, num in cols)
    body = []
    for r in shown:
        cells = []
        for key, _, num in cols:
            v = r.get(key, "")
            cls = ("num " if num else "") + (f"s-{v}" if key == "status" else "")
            cells.append(f'<td class="{cls.strip()}" data-v="{escape(str(v), quote=True)}">{escape(str(v))}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    extra = ""
    if not interactive and len(rows) > len(shown):
        extra = f'<p class="note">Showing first {len(shown)} of {len(rows)} rows. The HTML report has all rows.</p>'
    tools = ('<div class="tools"><input type="search" placeholder="Filter rows..." aria-label="Filter ' + escape(title, quote=True) +
             '"><span class="count"></span></div>') if interactive else ""
    attr = " data-table" if interactive else ""
    empty = '<p class="note">No rows.</p>' if not rows else ""
    return (f'<section{attr}><h2>{escape(title)} ({len(rows)})</h2>' + (f'<p class="note">{escape(note)}</p>' if note else "") + tools +
            f'<div class="wrap"><table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>{empty}{extra}</section>')


def _page(report: dict, *, interactive: bool, max_rows: int | None = None) -> str:
    cards = "".join(f'<div class="card"><b>{report["totals"][k]}</b><span>{escape(label)}</span></div>' for k, label in TOTAL_LABELS)
    warns = "".join(f'<div class="warn">{escape(w)}</div>' for w in report["warnings"])
    tables = [_table("Campaigns", CAMPAIGN_COLS, report["campaigns"], interactive=interactive, max_rows=max_rows,
                     note="Mail tagged by Keila (keila_campaign_id) is matched exactly; other mail by subject and send time (heuristic). Campaigns with no matched messages are omitted.")]
    if report["scope"] == "all":
        tables.append(_table("Recipients", RECIPIENT_COLS, report["recipients"], interactive=interactive, max_rows=max_rows))
    tables.append(_table("Messages", MESSAGE_COLS, report["messages"], interactive=interactive, max_rows=max_rows))
    toggle = '<button id="theme" type="button">Light mode</button>' if interactive else ""
    script = f"<script>{JS}</script>" if interactive else ""
    contact_note = f'<p class="sub">{escape(report["contact_note"])}</p>' if report["contact_note"] else ""
    scope = "All recipients" if report["scope"] == "all" else f'Recipient: {report["scope"]}'
    theme = ' data-theme="dark"' if interactive else ' data-theme="light"'
    return (f'<!doctype html><html lang="en"{theme}><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Keila delivery report - {escape(scope)}</title><style>{CSS}{"" if interactive else PDF_CSS}</style></head><body>'
            f'<div class="top"><div><h1>Keila delivery report</h1><div class="sub">{escape(scope)} &middot; {escape(report["start"])} to {escape(report["end"])} UTC '
            f'&middot; Mailgun domain {escape(report["domain"])} &middot; generated {escape(report["generated_at"])} UTC</div>{contact_note}</div>{toggle}</div>'
            f'<div class="cards">{cards}</div>{warns}{"".join(tables)}'
            f'<p class="note">Contains recipient email addresses. Keep this file local; do not commit or share it.</p>{script}</body></html>')


def render_html(report: dict) -> str:
    return _page(report, interactive=True)


def render_pdf(report: dict, max_rows: int = 2000) -> bytes:
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as exc:
        raise RuntimeError("PDF output needs WeasyPrint and its system libraries (Pango). "
                           "Install with: pip install 'keila-reports[pdf]' and see README. "
                           f"Underlying error: {exc}") from exc
    return HTML(string=_page(report, interactive=False, max_rows=max_rows)).write_pdf()
