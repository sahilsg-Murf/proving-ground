"""Page shell shared by every report: same CSS, header and nav as docs/report-mocks."""

from __future__ import annotations

from html import escape

CSS = """
body{margin:0;background:#F4F5F7}
a{color:#1F4FD1}a:hover{color:#163A9C}
.t{width:100%;border-collapse:separate;border-spacing:0;overflow:clip;border:1px solid #E3E5EA;border-radius:10px;background:#FFFFFF;font-size:13px}
.t th,.t td{padding:10px 12px;border-bottom:1px solid #ECEEF2;text-align:left;vertical-align:top}
.t thead th{background:#F7F8FA;color:#4B5563;font-weight:600;font-size:12px}
.t tbody tr:last-child td,.t tbody tr:last-child th{border-bottom:none}
.t tfoot td,.t tfoot th{border-top:1px solid #E3E5EA;border-bottom:none;background:#F7F8FA;font-weight:600}
.num{font-family:'JetBrains Mono',monospace;font-size:12.5px;white-space:nowrap}
.chip{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}
.ok{background:#E6EDFD;color:#1A3C9E}.warn{background:#FDEFD9;color:#8A3A05}.bad{background:#FBE4EA;color:#9F1239}.neu{background:#EEF0F3;color:#374151}
.nav a,.nav span{color:#374151;text-decoration:none;padding:6px 10px;border-radius:8px;font-size:13px}.nav a:hover{background:#E9ECF1;color:#111827}
.play{border:1px solid #D5D9E0;background:#FFFFFF;border-radius:6px;padding:3px 8px;font-size:12px;color:#1F2937;cursor:pointer;min-height:28px}
.nav span{color:#9CA3AF}
.note{color:#4B5563;font-size:12px}
""".strip()

PAGES = [
    ("index.html", "Overview"),
    ("SetupCheck.html", "1 · Setup"),
    ("OfflineSTT.html", "2 · Offline STT"),
    ("BVC.html", "3 · Noise and BVC"),
    ("OfflineTTS.html", "4 · Offline TTS"),
    ("Simulation.html", "5 · Simulation"),
    ("Shadow.html", "6 · Shadow"),
    ("Canary.html", "7 · Canary"),
    ("Latency.html", "Latency and errors"),
    ("Scorecard.html", "Call scorecard"),
    ("StackReview.html", "Stack review"),
    ("Decision.html", "Decision"),
]

CHIP = {
    "pass": ("ok", "Pass"),
    "fixed": ("warn", "Fixed"),
    "fail": ("bad", "Fail"),
    "decide": ("bad", "Decide"),
    "na": ("neu", "n/a"),
    "unknown": ("neu", "Unknown"),
    "set": ("ok", "Set"),
    "missing": ("warn", "Missing"),
    "error": ("bad", "Error"),
    "passed": ("ok", "Passed"),
    "rejected": ("bad", "Rejected"),
    "not available": ("neu", "n/a"),
    "unchecked": ("neu", "Not checked"),
}


def chip(status: str, note: str = "") -> str:
    cls, label = CHIP.get(status, ("neu", status))
    out = f'<span class="chip {cls}">{escape(label)}</span>'
    if note:
        out += f' <span class="note">{escape(note)}</span>'
    return out


def e(text) -> str:
    return escape("" if text is None else str(text))


def section(title: str, body: str, intro: str = "") -> str:
    p = (f'<p style="margin: 6px 0 0; font-size: 13px; color: #4B5563; line-height: 1.5">'
         f"{e(intro)}</p>") if intro else ""
    return (
        '<section style="background: #FFFFFF; border: 1px solid #E3E5EA; border-radius: 12px; '
        'padding: 20px"><h2 style="margin: 0; font-size: 17px; font-weight: 600; '
        f'color: #111827">{e(title)}</h2>{p}<div style="margin-top: 14px; overflow-x: auto">'
        f"{body}</div></section>"
    )


def conclusion(text: str) -> str:
    return (
        '<aside style="background: #EEF3FE; border: 1px solid #BBCBF3; border-radius: 12px; '
        'padding: 14px 16px"><div style="font-weight: 600; font-size: 14px; color: #1A3C9E">'
        'Conclusion</div><p style="margin: 4px 0 0; font-size: 13.5px; line-height: 1.5; '
        f'color: #1F2937">{e(text)}</p></aside>'
    )


def table(headers: list[tuple[str, str]], rows: list[list[str]]) -> str:
    """headers: (label, width%). Row cells are already-escaped HTML; the first is a row header."""
    head = "".join(f'<th scope="col" style="width: {w}">{e(h)}</th>' for h, w in headers)
    body = []
    for row in rows:
        first = (f'<th scope="row" style="font-weight: 600; color: #111827">{row[0]}</th>')
        body.append("<tr>" + first + "".join(f"<td>{c}</td>" for c in row[1:]) + "</tr>")
    return f'<table class="t"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def code_block(lines: list[tuple[str, str]]) -> str:
    colour = {"comment": "#94A3B8", "cmd": "#E2E8F0", "ok": "#86EFAC", "bad": "#FCA5A5"}
    inner = "".join(
        f'<div style="font-family: \'JetBrains Mono\', monospace; font-size: 12.5px; '
        f'line-height: 1.7; white-space: pre; color: {colour[kind]}">{e(text)}</div>'
        for kind, text in lines
    )
    return (f'<div role="figure" aria-label="Code" style="background: #0F172A; border-radius: '
            f'10px; padding: 14px; overflow-x: auto">{inner}</div>')


def page(*, title: str, current: str, h1: str, lede: str, context: str, body: str,
         available: set[str] | None = None, sample: bool = False) -> str:
    available = available or {current}
    nav = []
    for href, label in PAGES:
        if href == current:
            nav.append(f'<a href="{href}" aria-current="page" style="background: #111827; '
                       f'color: #FFFFFF">{e(label)}</a>')
        elif href in available:
            nav.append(f'<a href="{href}">{e(label)}</a>')
        else:
            nav.append(f'<span title="Not run yet">{e(label)}</span>')
    badge = '<span class="chip neu">Sample data</span>' if sample else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
{CSS}
</style>
</head>
<body>
<div style="font-family: Inter, system-ui, sans-serif; color: #111827; background: #F4F5F7; min-height: 100%; padding-bottom: 48px">
<header style="background: #FFFFFF; border-bottom: 1px solid #E3E5EA">
<div style="max-width: 1200px; margin: 0 auto; padding: 20px 24px 14px">
<div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px">
<div style="display: flex; align-items: center; gap: 10px">
<svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true"><rect x="1" y="1" width="26" height="26" rx="7" fill="#111827"/><path d="M8 18l4-5 3 3 5-7" stroke="#FFFFFF" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>
<div style="font-weight: 700; font-size: 15px; color: #111827">Proving Ground</div>
{badge}
</div>
<div style="font-size: 12.5px; color: #4B5563">{context}</div>
</div>
<nav class="nav" aria-label="Reports" style="display: flex; flex-wrap: wrap; gap: 4px; margin-top: 14px">{"".join(nav)}</nav>
</div>
</header>
<div style="max-width: 1200px; margin: 0 auto; padding: 28px 24px 8px">
<h1 style="margin: 0; font-size: 28px; line-height: 1.2; color: #111827; font-weight: 700">{e(h1)}</h1>
<p style="margin: 8px 0 0; font-size: 15px; line-height: 1.5; color: #4B5563; max-width: 860px">{e(lede)}</p>
</div><main style="max-width: 1200px; margin: 0 auto; padding: 16px 24px 0; display: flex; flex-direction: column; gap: 20px">{body}</main>
</div>
</body>
</html>
"""
