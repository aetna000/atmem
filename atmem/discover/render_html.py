"""A self-contained, owner-only, exclusively created HTML report (no scripts, no remote assets)."""
from __future__ import annotations

import base64
import hashlib
from html import escape
import os
from pathlib import Path
from typing import Any

from .render import COLUMNS, atmem_line, health_section, memory_section, privacy_section, rows, summary_line, \
    usage_section
from .report import LABELS

STYLE = """:root{color-scheme:light dark;--bg:#f6f7f8;--card:#fff;--ink:#16202c;--soft:#566472;--line:#dfe5ea;--brand:#8c3a53;--tint:#fbeef1;--warn:#7a4d00;--warnbg:#fbf0d9}
@media (prefers-color-scheme:dark){:root{--bg:#0b0f10;--card:#141a1d;--ink:#eef3f3;--soft:#a5b4b7;--line:#2a3438;--brand:#f3a2b4;--tint:#2a1a21;--warn:#f0bd62;--warnbg:#33270f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1040px;margin:0 auto;padding:36px 16px 56px}h1,h2,p,ul{margin:0}
.brand{display:flex;gap:10px;align-items:center;margin-bottom:22px;color:var(--soft);font-weight:600}.brand svg{width:30px;height:28px;color:var(--ink)}.brand time{margin-left:auto;font-weight:400}
h1{font-size:clamp(1.5rem,4vw,2.2rem);line-height:1.2;letter-spacing:-.02em}.summary{margin-top:10px;color:var(--soft)}
section{margin-top:28px}h2{font-size:1.1rem;margin-bottom:10px}
table{width:100%;border-collapse:separate;border-spacing:0;background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden}
th,td{text-align:left;vertical-align:top;padding:12px 16px;border-top:1px solid var(--line);overflow-wrap:anywhere}thead th{border-top:0;font-size:.85rem;color:var(--soft)}
td div+div{margin-top:4px}
ul.list{list-style:none;padding:0;background:var(--card);border:1px solid var(--line);border-radius:14px}ul.list>li{padding:10px 16px;border-top:1px solid var(--line);overflow-wrap:anywhere}ul.list>li:first-child{border-top:0}
.attention li{background:var(--tint)}code{font:.92em ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;background:var(--warnbg);color:var(--warn);padding:1px 6px;border-radius:6px}
pre{white-space:pre-wrap;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;font:.88rem/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;overflow-wrap:anywhere}
footer{margin-top:34px;padding-top:16px;border-top:1px solid var(--line);color:var(--soft);font-size:.9rem}
@media (max-width:700px){thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}table,tbody,tr,th,td{display:block;width:auto}tr+tr{border-top:1px solid var(--line)}tbody th{border:0;padding-bottom:0}td{border:0;padding-top:6px}td::before{content:attr(data-label);display:block;font-size:.8rem;color:var(--soft)}.brand time{display:none}}
@media print{:root{color-scheme:light;--bg:#fff;--card:#fff;--ink:#000;--soft:#444;--line:#bbb;--tint:#fff;--warnbg:#fff;--warn:#000}main{max-width:none;padding:0}li,tr{break-inside:avoid}}"""

LOGO = ('<svg viewBox="-150 -135 300 280" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="26">'
        '<path d="M-91.7 74.24L0-88l91.7 162.24M-66.7 30H66.7" stroke-linejoin="round"/><circle cx="-104" cy="96" r="25"/>'
        '<circle cx="104" cy="96" r="25"/></g><circle cx="0" cy="-88" r="40" fill="#f3a2b4"/></svg>')


def _pre(lines: list[str]) -> str:
    return "<pre>" + escape("\n".join(line[2:] if line.startswith("  ") else line for line in lines[1:])) + "</pre>"


def html(report: dict[str, Any], *, memory: bool = True, privacy: bool = True) -> str:
    digest = base64.b64encode(hashlib.sha256(STYLE.encode()).digest()).decode("ascii")
    parts = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
             f"style-src 'sha256-{digest}'; img-src 'none'; base-uri 'none'; form-action 'none'\">",
             '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">',
             f"<title>Agent memory report</title><style>{STYLE}</style></head><body><main>",
             f'<div class="brand">{LOGO}<span>AtMem discover</span>'
             f'<time datetime="{escape(report["generated_at"])}">{escape(report["generated_at"][:16].replace("T", " "))} UTC</time></div>',
             "<h1>What your AI agents remember</h1>",
             f'<p class="summary">{escape(summary_line(report))}</p>']
    line = atmem_line(report)
    if line:
        parts.append(f'<p class="summary">{escape(line)}</p>')
    parts.append('<section><h2>Agents on this computer</h2>')
    data = list(rows(report))
    if data:
        parts.append("<table><thead><tr>" + "".join(f'<th scope="col">{c}</th>' for c in COLUMNS) + "</tr></thead><tbody>")
        for name, *cells in data:
            parts.append(f'<tr><th scope="row">{escape(name)}</th>')
            for cell, label in zip(cells, COLUMNS[1:]):
                parts.append(f'<td data-label="{label}">' + "".join(f"<div>{escape(v)}</div>" for v in cell) + "</td>")
            parts.append("</tr>")
        parts.append("</tbody></table>")
    else:
        parts.append("<p>No AI agents were found on this computer.</p>")
    parts.append("</section>")
    parts.append('<section class="attention"><h2>Attention</h2><ul class="list">')
    for item in report["attention"] or [{"text": "Nothing needs attention.", "command": None}]:
        command = f' Next: <code>{escape(item["command"])}</code>' if item.get("command") else ""
        parts.append(f"<li>{escape(item['text'])}{command}</li>")
    parts.append("</ul></section>")
    sections = []
    if memory:
        sections.append(("Memory in detail", memory_section(report)))
    if report.get("usage"):
        sections.append(("Usage", usage_section(report)))
    if report.get("health"):
        sections.append(("Memory health", health_section(report)))
    if privacy:
        sections.append(("Governance", privacy_section(report)))
    for title, lines in sections:
        parts.append(f"<section><h2>{escape(title)}</h2>{_pre(lines)}</section>")
    parts.append('<section><h2>What the labels mean</h2><ul class="list">')
    parts.extend(f"<li><strong>{escape(k)}</strong>: {escape(v)}</li>" for k, v in LABELS.items())
    parts.append("</ul></section>")
    parts.append('<section><h2>What this page cannot show</h2><ul class="list">')
    parts.extend(f"<li>{escape(v)}</li>" for v in report["limitations"])
    parts.append("</ul></section>")
    parts.append("<footer>Made on this computer by AtMem. Nothing was sent anywhere, nothing was changed, "
                 "and no key, password or memory text is in this page.</footer></main></body></html>\n")
    return "".join(parts)


def write_html(path: Path, report: dict[str, Any], **options: Any) -> None:
    output = html(report, **options)
    path = Path(os.path.abspath(path))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    created = os.fstat(fd)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            if os.name == "nt":
                from atmem.private_paths import protect_private_path

                protect_private_path(path)
            stream.write(output)
    except BaseException:
        try:
            if os.path.samestat(created, path.lstat()):
                path.unlink()
        except OSError:
            pass
        raise
