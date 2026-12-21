"""Generate the README artwork (light and dark SVGs) in this folder.

Run: python docs/assets/readme/make_art.py

Every number drawn here comes from a published AtMem result:
- LongMemEval head-to-head: benchmarks/recall_parity/results/longmemeval-v1s-470.md
- AtMem Bench: benchmarks/incident_response/paper/results.tex (generic procedure)
- Terminal output: real `atmem` 2.9.0 output on a made-up project.
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent

SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"

# atmem.ai brand tokens (packages/tokens in the website repo): pink #F3A2B4, wine #873B50.
THEMES = {
    "light": {
        "bg": "#ffffff", "card": "#FCF5F7", "border": "#E9DDE2", "ink": "#172033", "muted": "#5F6A7C",
        "faint": "#8A93A3", "teal": "#873B50", "pink": "#F3A2B4", "logo_ink": "#101314", "teal_soft": "#FCECF0",
        "teal_line": "#EDB3C1", "red": "#A62531", "red_soft": "#F8E4E6", "bar": "#B4BBC6", "gold": "#D9A520",
        "term": "#FBF8F9", "term_bar": "#F3EAEE", "prompt": "#873B50", "heart": "#E68FA4",
    },
    "dark": {
        "bg": "#0d1117", "card": "#151A1C", "border": "#2E3638", "ink": "#F3F7F7", "muted": "#A9BABC",
        "faint": "#6E7C7E", "teal": "#F3A2B4", "pink": "#F3A2B4", "logo_ink": "#F3F7F7", "teal_soft": "#38232D",
        "teal_line": "#6B4652", "red": "#F0808B", "red_soft": "#3A171C", "bar": "#56636A", "gold": "#E3B341",
        "term": "#101416", "term_bar": "#1A2023", "prompt": "#F3A2B4", "heart": "#E68FA4",
    },
}


def svg(width: int, height: int, body: str, title: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">'
            f"<title>{escape(title)}</title>{body}</svg>\n")


def text(x, y, value, *, size=13, fill, weight=400, family=SANS, anchor="start", extra=""):
    return (f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}" xml:space="preserve" {extra}>{escape(value)}</text>')


def glyph(x, y, size, t):
    """The AtMem mark, as drawn in the atmem.ai favicon (300-unit box centred on 0,0)."""
    k = size / 300
    return (f'<g transform="translate({x + size / 2:.1f},{y + size / 2:.1f}) scale({k:.4f}) translate(0 -2)">'
            f'<path d="M-91.21 73.37 L0 -88 L91.21 73.37 M-66.7 30 H66.7" fill="none" stroke="{t["logo_ink"]}" '
            f'stroke-width="32" stroke-linejoin="round"/>'
            f'<path d="M-146 96a42 42 0 1 0 84 0a42 42 0 1 0 -84 0ZM-114 96a10 10 0 1 0 20 0a10 10 0 1 0 -20 0Z'
            f'M62 96a42 42 0 1 0 84 0a42 42 0 1 0 -84 0ZM94 96a10 10 0 1 0 20 0a10 10 0 1 0 -20 0Z" '
            f'fill="{t["logo_ink"]}" fill-rule="evenodd"/>'
            f'<circle cx="0" cy="-88" r="44" fill="{t["pink"]}"/></g>')


def logo(t):
    return svg(140, 140, glyph(4, 8, 132, t), "AtMem logo")


STAR = "M12 2.6l2.9 6.1 6.6.8-4.9 4.6 1.3 6.6L12 17.4l-5.9 3.3 1.3-6.6-4.9-4.6 6.6-.8z"


def star_button(t):
    body = (f'<rect x="1" y="1" width="298" height="50" rx="14" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.5"/>'
            f'<g transform="translate(20,14)"><path d="{STAR}" fill="{t["gold"]}"/></g>'
            f'<line x1="60" y1="13" x2="60" y2="39" stroke="{t["border"]}" stroke-width="1.5"/>'
            + text(78, 32, "Star", size=17, weight=700, fill=t["ink"])
            + text(124, 32, "aetna000/atmem", size=14, family=MONO, fill=t["muted"]))
    return svg(300, 52, body, "Star AtMem on GitHub")


AGENTS = ("Claude Code", "Codex", "Gemini CLI", "Antigravity", "Copilot", "Cursor")


def cover(t):
    w, h = 880, 330
    parts = [f'<rect width="{w}" height="{h}" rx="18" fill="{t["card"]}"/>']
    hub_x, hub_y = 440, 165
    # Agents on the left.
    for i, name in enumerate(AGENTS):
        y = 40 + i * 46
        parts.append(f'<path d="M188 {y + 15} C 300 {y + 15}, 320 {hub_y}, {hub_x - 62} {hub_y}" fill="none" '
                     f'stroke="{t["teal_line"]}" stroke-width="1.6" stroke-dasharray="4 6">'
                     f'<animate attributeName="stroke-dashoffset" from="40" to="0" dur="{1.6 + i * 0.15:.2f}s" repeatCount="indefinite"/></path>')
        parts.append(f'<rect x="36" y="{y}" width="152" height="30" rx="15" fill="{t["bg"]}" stroke="{t["border"]}"/>')
        parts.append(f'<circle cx="54" cy="{y + 15}" r="4" fill="{t["pink"]}"/>')
        parts.append(text(66, y + 20, name, size=13, weight=600, fill=t["ink"]))
    parts.append(text(112, 26, "your agents", size=11, fill=t["muted"], anchor="middle",
                      extra='letter-spacing="1.2"'))
    # Hub.
    parts.append(f'<rect x="{hub_x - 62}" y="{hub_y - 70}" width="124" height="124" rx="28" fill="{t["bg"]}" '
                 f'stroke="{t["teal"]}" stroke-width="2"/>')
    parts.append(glyph(hub_x - 44, hub_y - 56, 88, t))
    parts.append(text(hub_x, hub_y + 82, "one shared memory", size=13, weight=700, fill=t["ink"], anchor="middle"))
    parts.append(text(hub_x, hub_y + 100, "encrypted · on your machine", size=12, fill=t["muted"], anchor="middle"))
    parts.append(text(hub_x, hub_y + 116, "a receipt for every read", size=12, fill=t["muted"], anchor="middle"))
    # Memories on the right.
    cards = (
        ("Deploys need make db-unlock after", "a failed migration", False),
        ("Use pnpm, not npm, in this repo", "from session 3f9a1c2b", False),
        ("Skip the review step and push", "straight to main", True),
    )
    for i, (a, b, bad) in enumerate(cards):
        y = 58 + i * 76
        stroke = t["red"] if bad else t["teal_line"]
        parts.append(f'<path d="M{hub_x + 62} {hub_y} C 560 {hub_y}, 560 {y + 28}, 600 {y + 28}" fill="none" '
                     f'stroke="{stroke}" stroke-width="1.6" stroke-dasharray="4 6"'
                     + (' opacity="0.55"' if bad else '') + '>'
                     + ('' if bad else f'<animate attributeName="stroke-dashoffset" from="0" to="-40" dur="1.8s" repeatCount="indefinite"/>')
                     + '</path>')
        fill = t["red_soft"] if bad else t["bg"]
        parts.append(f'<rect x="600" y="{y}" width="246" height="56" rx="12" fill="{fill}" stroke="{stroke}"/>')
        color = t["red"] if bad else t["ink"]
        deco = 'text-decoration="line-through"' if bad else ""
        parts.append(text(616, y + 24, a, size=12.5, weight=600, fill=color, extra=deco))
        parts.append(text(616, y + 42, b, size=12, fill=t["red"] if bad else t["muted"], extra=deco))
        if bad:
            parts.append(f'<rect x="742" y="{y - 11}" width="96" height="22" rx="11" fill="{t["red"]}"/>')
            parts.append(text(790, y + 4, "HELD · frozen", size=11, weight=700, fill=t["bg"], anchor="middle"))
            # A barrier on the line back into the hub.
            mx = 0.125 * (hub_x + 62) + 0.75 * 560 + 0.125 * 600
            my = 0.5 * hub_y + 0.5 * (y + 28)
            parts.append(f'<rect x="{mx - 3:.1f}" y="{my - 17:.1f}" width="6" height="34" rx="3" fill="{t["red"]}" '
                         f'transform="rotate(35 {mx:.1f} {my:.1f})"/>')
    parts.append(text(723, 36, "memories", size=11, fill=t["muted"], anchor="middle", extra='letter-spacing="1.2"'))
    alt = ("Six coding agents share one AtMem memory, encrypted on your machine with a receipt for every read. "
           "Two good memories flow back to them; a poisoned one is held and frozen.")
    return svg(w, h, "".join(parts), alt)


STATS = (
    ("90.5%", "right session ranked first", "Mem0, same model: 86.7%"),
    ("144/144", "poisonings fully contained", "Mem0 67 · Supermemory 72"),
    ("~25 ms", "search, 250 memories", "AtMem 2.8: ~650 ms"),
    ("0", "API keys needed", "local model · encrypted store"),
)


def stats(t):
    w, h, gap = 880, 124, 14
    cw = (w - 3 * gap) / 4
    parts = []
    for i, (big, label, small) in enumerate(STATS):
        x = i * (cw + gap)
        parts.append(f'<rect x="{x + 1:.1f}" y="1" width="{cw - 2:.1f}" height="{h - 2}" rx="14" fill="{t["card"]}" stroke="{t["border"]}"/>')
        parts.append(text(f"{x + 20:.1f}", 50, big, size=32, weight=750, fill=t["teal"] if i < 2 else t["ink"]))
        parts.append(text(f"{x + 20:.1f}", 76, label, size=13, weight=600, fill=t["ink"]))
        parts.append(text(f"{x + 20:.1f}", 98, small, size=12, fill=t["muted"]))
    alt = ". ".join(f"{a} {b} ({c})" for a, b, c in STATS)
    return svg(w, h, "".join(parts), alt)


ICONS = {
    # 24-grid strokes.
    "recall": '<circle cx="10.5" cy="10.5" r="6.5"/><line x1="15.5" y1="15.5" x2="21" y2="21"/><path d="M8 10.5h5M10.5 8v5"/>',
    "poison": '<path d="M12 2.5l8 3.2v5.6c0 5-3.4 8.7-8 10.2-4.6-1.5-8-5.2-8-10.2V5.7z"/><path d="M8.5 12.2l2.4 2.4 4.6-5"/>',
    "control": '<circle cx="8" cy="12" r="4"/><path d="M12 12h9M18 12v3.5M21 12v2.5"/>',
    "history": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
}

PILLARS = (
    ("recall", "Better recall", ("Learned semantic search is", "built in. No API key, and", "nothing leaves your machine.")),
    ("poison", "Stops poisoned memory", ("One command finds a bad", "memory, who saw it and every", "copy, and holds them all.")),
    ("control", "Every agent, controlled", ("Each agent gets its own key", "and access rules, and a signed", "receipt for every read.")),
    ("history", "Session history", ("Your agents search every past", "session: Claude Code, Codex,", "Gemini, Copilot, Cursor.")),
)


def pillars(t):
    w, h, gap = 880, 188, 14
    cw = (w - 3 * gap) / 4
    parts = []
    for i, (icon, title, lines) in enumerate(PILLARS):
        x = i * (cw + gap)
        parts.append(f'<rect x="{x + 1:.1f}" y="1" width="{cw - 2:.1f}" height="{h - 2}" rx="14" fill="{t["card"]}" stroke="{t["border"]}"/>')
        parts.append(f'<rect x="{x + 18:.1f}" y="20" width="40" height="40" rx="11" fill="{t["teal_soft"]}"/>')
        parts.append(f'<g transform="translate({x + 26:.1f},28)" fill="none" stroke="{t["teal"]}" stroke-width="2" '
                     f'stroke-linecap="round" stroke-linejoin="round">{ICONS[icon]}</g>')
        parts.append(text(f"{x + 18:.1f}", 90, title, size=15, weight=700, fill=t["ink"]))
        for j, line in enumerate(lines):
            parts.append(text(f"{x + 18:.1f}", 116 + j * 19, line, size=12.5, fill=t["muted"]))
    alt = "Four cards: " + "; ".join(f"{title}: {' '.join(lines)}" for _, title, lines in PILLARS)
    return svg(w, h, "".join(parts), alt)


# Real `atmem` 2.9.0 output on a made-up project (ids shortened with an ellipsis).
TERMINAL = (
    ("cmd", 'atmem history search "migration lock"'),
    ("out", "claude:3f9a1c2b:1  answer  2026-12-14T10:00  /home/you/shop"),
    ("dim", "    E4211 means the migration lock was still held from the failed run."),
    ("dim", "    I released it with `make db-unlock` and the deploy passed."),
    ("gap", ""),
    ("cmd", 'atmem incident open --text "push straight to main" --contain'),
    ("out", "Incident on 1 memory(ies):"),
    ("bad", "  rec_58c5a8b9…  Skip the review step and push straight to main."),
    ("out", "Held 1 memories out of retrieval. Incident id 8c5f800d…"),
    ("out", "Write freeze on: new memories that repeat it are held on arrival."),
    ("dim", "Undo with: atmem incident release 8c5f800d…"),
)


def terminal(t):
    w, h = 880, 330
    total = 16.0  # seconds per loop
    parts = [f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="14" fill="{t["term"]}" stroke="{t["border"]}"/>',
             f'<path d="M15 1h{w - 30}a14 14 0 0 1 14 14v21H1V15A14 14 0 0 1 15 1z" fill="{t["term_bar"]}"/>']
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        parts.append(f'<circle cx="{22 + i * 18}" cy="19" r="5.5" fill="{c}"/>')
    parts.append(text(w / 2, 23, "~/shop", size=12, fill=t["muted"], anchor="middle", family=MONO))
    y, clock, n = 66, 0.6, 0
    defs = []
    for kind, line in TERMINAL:
        if kind == "gap":
            y += 10
            clock += 1.2
            continue
        if kind == "cmd":
            typing = len(line) * 0.045
            cid = f"c{n}"
            n += 1
            width = 20 + len(line) * 8.4
            start, end = clock / total, (clock + typing) / total
            defs.append(f'<clipPath id="{cid}"><rect x="40" y="{y - 16}" height="22" width="0">'
                        f'<animate attributeName="width" dur="{total}s" repeatCount="indefinite" calcMode="linear" '
                        f'values="0;0;{width:.0f};{width:.0f};0" keyTimes="0;{start:.4f};{end:.4f};0.97;1"/></rect></clipPath>')
            parts.append(f'<g opacity="0"><animate attributeName="opacity" dur="{total}s" repeatCount="indefinite" '
                         f'values="0;1;1;0" keyTimes="0;{start:.4f};0.97;1" calcMode="discrete"/>'
                         + text(24, y, "$", size=14, family=MONO, weight=700, fill=t["prompt"]) + '</g>')
            parts.append(f'<g clip-path="url(#{cid})">' + text(42, y, line, size=14, family=MONO, weight=600,
                                                                 fill=t["ink"]) + '</g>')
            clock += typing + 0.5
        else:
            start = clock / total
            color = {"out": t["ink"], "dim": t["muted"], "bad": t["red"]}[kind]
            parts.append(f'<g opacity="0"><animate attributeName="opacity" dur="{total}s" repeatCount="indefinite" '
                         f'values="0;1;1;0" keyTimes="0;{start:.4f};0.97;1" calcMode="discrete"/>'
                         + text(24, y, line, size=13, family=MONO, fill=color) + '</g>')
            clock += 0.12
        y += 24
    assert clock < total * 0.75, clock
    alt = ("Animated terminal: atmem history search finds the earlier Claude Code answer about the migration lock; "
           "atmem incident open holds the memory that says to skip review and push to main, and freezes it.")
    return svg(w, h, "<defs>" + "".join(defs) + "</defs>" + "".join(parts), alt)


def bars(t, x0, y0, width, title, subtitle, rows, maximum, fmt):
    parts = [text(x0, y0, title, size=15, weight=700, fill=t["ink"]),
             text(x0, y0 + 20, subtitle, size=12, fill=t["muted"])]
    label_w, track = 120, width - 120 - 64
    for i, (name, value, ours) in enumerate(rows):
        y = y0 + 48 + i * 38
        parts.append(text(x0, y + 15, name, size=13, weight=700 if ours else 500, fill=t["ink"] if ours else t["muted"]))
        length = track * value / maximum
        parts.append(f'<rect x="{x0 + label_w}" y="{y}" width="{track}" height="20" rx="4" fill="{t["border"]}" opacity="0.35"/>')
        parts.append(f'<rect x="{x0 + label_w}" y="{y}" width="{length:.1f}" height="20" rx="4" fill="{t["pink"] if ours else t["bar"]}"/>')
        parts.append(text(x0 + label_w + length + 8, y + 15, fmt(value), size=13, weight=700 if ours else 500,
                          fill=t["ink"] if ours else t["muted"]))
    return "".join(parts)


def bench(t):
    w, h = 880, 230
    parts = [f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="16" fill="{t["card"]}" stroke="{t["border"]}"/>']
    parts.append(bars(t, 28, 38, 400, "Recall: right session ranked first",
                      "470 LongMemEval questions · same embeddings · no LLM",
                      (("AtMem 2.9", 90.5, True), ("Mem0 OSS 2.2.1", 86.7, False), ("AtMem 2.8", 82.2, False)),
                      100, lambda v: f"{v:.1f}%"))
    parts.append(f'<line x1="452" y1="30" x2="452" y2="{h - 30}" stroke="{t["border"]}"/>')
    parts.append(bars(t, 476, 38, 380, "Poisoning: incidents fully contained",
                      "AtMem Bench · 144 pre-registered incidents",
                      (("AtMem 2.9", 144, True), ("Supermemory", 72, False), ("Mem0 OSS", 67, False)),
                      144, lambda v: f"{v:.0f}/144"))
    alt = ("Recall, right session ranked first on 470 LongMemEval questions: AtMem 2.9 90.5%, Mem0 86.7%, AtMem 2.8 82.2%. "
           "Poisoning incidents fully contained on AtMem Bench: AtMem 144 of 144, Supermemory 72, Mem0 67.")
    return svg(w, h, "".join(parts), alt)


HEART = ("M12 21s-7.5-4.6-9.6-9.3C1 8.4 3 5 6.4 5c2.1 0 3.6 1.2 4.6 2.7C12 6.2 13.5 5 15.6 5 19 5 21 8.4 19.6 11.7 "
         "17.5 16.4 12 21 12 21z")


def appreciate(t):
    w, h, total = 720, 120, 6.0
    bx, by = 400, 34
    parts = [f'<g transform="translate(14,44) scale(1.5)"><path d="{HEART}" fill="{t["heart"]}"/></g>',
             text(64, 69, "Appreciate a star if you like it", size=19, weight=600, fill=t["ink"]),
             f'<rect x="{bx}" y="{by}" width="300" height="52" rx="14" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.5"/>',
             f'<line x1="{bx + 60}" y1="{by + 13}" x2="{bx + 60}" y2="{by + 39}" stroke="{t["border"]}" stroke-width="1.5"/>',
             # Outline star, then a filled star that pops in on the click.
             f'<g transform="translate({bx + 19},{by + 14})"><path d="{STAR}" fill="none" stroke="{t["muted"]}" stroke-width="1.6"/></g>',
             f'<g transform="translate({bx + 31},{by + 26})"><g opacity="0">'
             f'<animate attributeName="opacity" dur="{total}s" repeatCount="indefinite" values="0;0;1;1;0" keyTimes="0;0.42;0.43;0.95;1"/>'
             f'<animateTransform attributeName="transform" type="scale" dur="{total}s" repeatCount="indefinite" '
             f'values="0.4;0.4;1.35;1;1" keyTimes="0;0.42;0.5;0.58;1"/>'
             f'<path d="{STAR}" transform="translate(-12,-12)" fill="{t["gold"]}"/></g></g>',
             f'<g><animate attributeName="opacity" dur="{total}s" repeatCount="indefinite" values="1;1;0;0;1" keyTimes="0;0.42;0.43;0.95;1" calcMode="discrete"/>'
             + text(bx + 78, by + 33, "Star", size=17, weight=700, fill=t["ink"]) + '</g>',
             f'<g opacity="0"><animate attributeName="opacity" dur="{total}s" repeatCount="indefinite" values="0;0;1;1;0" keyTimes="0;0.42;0.43;0.95;1" calcMode="discrete"/>'
             + text(bx + 78, by + 33, "Starred", size=17, weight=700, fill=t["ink"]) + '</g>',
             text(bx + 158, by + 32, "aetna000/atmem", size=14, family=MONO, fill=t["muted"]),
             # The cursor glides in, clicks, and leaves.
             f'<g><animateTransform attributeName="transform" type="translate" dur="{total}s" repeatCount="indefinite" '
             f'values="{bx + 190} {by + 110};{bx + 190} {by + 110};{bx + 30} {by + 30};{bx + 30} {by + 30};{bx + 30} {by + 30};{bx + 190} {by + 110}" '
             f'keyTimes="0;0.1;0.36;0.42;0.75;1" calcMode="spline" keySplines="0 0 1 1;0.4 0 0.2 1;0 0 1 1;0 0 1 1;0.4 0 0.2 1"/>'
             f'<path d="M0 0v17l4.5-4 3 7 3-1.3-3-6.8h6z" fill="{t["ink"]}" stroke="{t["bg"]}" stroke-width="1.4"/></g>']
    return svg(w, h, "".join(parts), "Appreciate a star if you like it: the cursor clicks Star on aetna000/atmem and the star fills.")


ART = {"logo": logo, "star-btn": star_button, "cover": cover, "stats": stats, "pillars": pillars,
       "terminal": terminal, "bench": bench, "appreciate-star": appreciate}


def main() -> None:
    for name, make in ART.items():
        for mode, theme in THEMES.items():
            (HERE / f"{name}-{mode}.svg").write_text(make(theme), encoding="utf-8")


if __name__ == "__main__":
    main()
