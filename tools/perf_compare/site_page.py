"""Build the interactive Pages version of the benchmarks page, with a no-JavaScript default view."""
from __future__ import annotations

from html import escape
import json
from pathlib import Path
import re
import sys
from string import Template

from markdown_it import MarkdownIt

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
from build_site import glyph  # the home page's platform icons (docs/site/icons/nav), with its `nav-icon` styles in style.css

try:
    from . import charts
    from .page import CAVEAT, SHEET_URL, last_measured, methodology
except ImportError:
    import charts
    from page import CAVEAT, SHEET_URL, last_measured, methodology

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "docs/site"
MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@11.12.0/dist/mermaid.min.js"
MERMAID_SRI = "sha384-o+g/BxPwhi0C3RK7oQBxQuNimeafQ3GE/ST4iT2BxVI4Wzt60SH4pq9iXVYujjaS"  # sha384 of the pinned file; recompute when the version changes

TITLE = "VISR performance benchmarks"
DESCRIPTION = "Frame-rate comparisons of VISR with other Halo: Combat Evolved ports on Apple devices."


def site_header() -> str:
    """The brand and site navigation shared with the home page (tools/site_header.html, filled by build_site.py)."""
    return Template((ROOT / "tools/site_header.html").read_text(encoding="utf-8")).substitute(
        home_current="", bench_current=' aria-current="page"').rstrip("\n")


def suite_info(name: str, info: dict) -> str:
    """The selected suite's description and the screenshots of the load each of its windows runs. The Suite bar shows
    only the panel of the checked suite (CSS), so it needs no script."""
    shots = "".join(
        "<li>" + (f'<img src="benchmarks/thumbs/{escape(w["shot"])}.jpg" width="64" height="40" alt="" loading="lazy" decoding="async">'
                  if w.get("shot") else "") + f'<span>{escape(w["label"])}</span></li>' for w in info.get("windows", []))
    return (f'<div class="suite-info" data-suite="{name}"><p class="suite-text">{escape(info["description"])}</p>'
            + (f'<ul class="suite-shots" aria-label="Windows sampled">{shots}</ul>' if shots else "") + "</div>")


def head_tags(metadata: dict[str, str]) -> dict[str, str]:
    """The icon and social-card tags shared with the other site pages (tools/site_head_*.html, read by build_site.py)."""
    icons = (ROOT / "tools/site_head_icons.html").read_text(encoding="utf-8").rstrip("\n")
    social = Template((ROOT / "tools/site_head_social.html").read_text(encoding="utf-8")).substitute(
        {key: escape(value, quote=True) for key, value in metadata.items()}).rstrip("\n")
    return {"head_icons": icons, "head_social": social}


# The icons before each platform heading, the same glyphs the home page puts before its platform sections.
HEADING_ICONS = {"mac": ["mac"], "iphone-ipad": ["iphone", "ipad"], "apple-tv": ["apple-tv"], "vision-pro": ["vision-pro"]}
FRAMES = {"mac": "device-mac", "iphone-ipad": "device-ipad", "apple-tv": "device-tv", "vision-pro": "device-vision device-glass"}
# The visor shape from the home page (`visor_segments` in `tools/build_site.py`), on the same 200x100 canvas.
GLASS_PATH = ("M32 5C66 0 134 0 168 5C187.2 8 200 16 200 42C200 76 178 100 150 100C126 100 122 79 100 79"
              "C78 79 74 100 50 100C22 100 0 76 0 42C0 16 12.8 8 32 5Z")
GLASS_VIEW = (0, 0, 200, 100)
# The chart's screen is clipped to the same path, scaled a little smaller so the outline's stroke stays visible and
# its curves cut into the screen's corners and edges.
GLASS_CLIP_SCALE = 0.98


def glass_svg(ident: str = "glass-clip") -> str:
    x, y, w, h = GLASS_VIEW
    inset = f"translate(.5 .5) scale({GLASS_CLIP_SCALE}) translate(-.5 -.5) scale({1 / w:.6f} {1 / h:.6f}) translate({-x} {-y})"
    return (f'<svg class="glass-shape" viewBox="{x} {y} {w} {h}" preserveAspectRatio="none" aria-hidden="true">'
            f'<defs><clipPath id="{ident}" clipPathUnits="objectBoundingBox"><path transform="{inset}" d="{GLASS_PATH}"/></clipPath></defs>'
            f'<path d="{GLASS_PATH}"/></svg>')


def slug(spec: dict) -> str:
    return re.sub(r"^\d+-", "", spec["name"])


def screen(chart: str, frame: str, ident: str = "glass-clip") -> str:
    inner = f'<div class="bench-chart">{chart}</div>'
    return f'<div class="glass-screen" style="clip-path: url(#{ident})">{inner}</div>' if "glass" in frame else inner


def spec_payload(specs: list[dict]) -> str:
    keep = ("heading", "paragraph", "empty", "box", "series_labels", "chart", "query", "rename", "sub")
    payload = [{"slug": slug(spec), **{key: spec[key] for key in keep if key in spec}} for spec in specs]
    return json.dumps(payload, ensure_ascii=False, indent=1).replace("</", "<\\/")


def anchor(text: str, url: str) -> str:
    """A build's label, linked to its release page when the data names one."""
    return (f'<a href="{escape(url)}" rel="noopener">{escape(text)}</a>' if url else escape(text))


def shot_scene(build: dict | None, shots: dict, suite: str) -> str | None:
    """The first scene of the selected suite that the build has a frame for, or None. Mirrors `shotScene` in benchmarks.js."""
    if not build or suite not in charts.SUITES:
        return None
    name = charts.SUITE_NAMES[suite]
    return next((s["key"] for s in shots.get("scenes", []) if s["suite"] == name and s["key"] in build["scenes"]), None)


def build_item(entry: dict, reasons: dict, off: dict | None = None, checked: bool = False, shots: dict | None = None, device: str = "", suite: str = "") -> str:
    """One build's row. A build the chart does not draw (`off`, from `charts.list_status`) is grayed out and cannot be
    ticked, tagged briefly; the tag opens the full reason in place (a `details` element, so it works by keyboard, by
    touch and without scripts), and the row's tooltip carries it too. Mirrored by `buildItem` in benchmarks.js."""
    meta = f"build {entry['build'] or 'unknown'}, {entry['date']}"
    link = anchor(entry["label"], entry.get("url", ""))
    key = escape(charts.entry_key(entry))
    # Only a frame from this row's own device, port and version; never another device's.
    shot_key = f"{entry['port']}@{entry['version']}@{device}"
    shot = (shots or {}).get("builds", {}).get(shot_key)
    # A frame accompanies a measured result: a grayed-out row has none.
    scene = None if off is not None else shot_scene(shot, shots or {}, suite)
    thumbnail = ""
    if scene:
        href = "benchmarks/shots/" + shot["scenes"][scene]
        thumbnail = (f'<a class="build-shot" href="{escape(href, quote=True)}" data-shot="{escape(shot_key, quote=True)}" '
                     f'data-scene="{escape(scene, quote=True)}" '
                     f'aria-label="{escape("Screenshots of " + shot["label"] + ", " + charts.SUITE_NAMES[suite] + " suite", quote=True)}" '
                     f'title="{escape("Captured on " + shot["device"], quote=True)}">'
                     f'<img src="{escape(href, quote=True)}" width="56" height="42" alt="" loading="lazy" decoding="async"></a>')
    if off is None:
        mark = " checked" if checked else ""
        return (f'<div class="build"><label class="build-label"><input type="checkbox" value="{key}"{mark}> '
                f'<span class="build-name">{link}</span> <span class="build-meta">{escape(meta)}</span></label>{thumbnail}</div>')
    reason = charts.plain_reason(off["reason"], reasons)
    return (f'<div class="build off" title="{escape(reason, quote=True)}"><label class="build-label"><input type="checkbox" value="{key}" disabled> '
            f'<span class="build-name">{link}</span> <span class="build-meta">{escape(meta)}</span></label>'
            f'<details class="why"><summary class="tag">{off["tag"]}</summary><p>{escape(reason)}</p></details></div>')


def builds_list(built: dict, reasons: dict, selected: set[str] | None = None, shots: dict | None = None, suite: str = "") -> str:
    """The Builds box: one group per port with its newest version, the port's other versions folded away. Its ticked,
    available rows are the builds the chart draws."""
    status = charts.list_status(built, selected)

    def item(entry: dict) -> str:
        key = charts.entry_key(entry)
        return build_item(entry, reasons, status.get(key), key not in status and (key in selected if selected is not None else entry["default"]), shots, built.get("device", ""), suite)

    parts = ["<legend>Builds</legend>"]
    for group in charts.build_groups(built):
        parts.append('<div class="build-group">' + item(group["primary"]))
        if group["others"]:
            count = len(group["others"])
            shown = sum(1 for e in group["others"] if charts.entry_key(e) not in status and (charts.entry_key(e) in selected if selected is not None else e["default"]))
            label = f"{count} other version{'' if count == 1 else 's'}" + (f" \u00b7 {shown} shown" if shown else "")
            parts.append(f'<details class="older" data-port="{escape(group["port"])}"><summary>{label}</summary>'
                         + "".join(item(e) for e in group["others"]) + "</details>")
        parts.append("</div>")
    return "".join(parts)


def caption_html(table: dict | None) -> str:
    """The table under a chart. Mirrored by `drawCaption` in benchmarks.js."""
    if table is None:
        return ""
    head = "".join(f"<th scope=\"col\">{escape(text)}</th>" for text in ["Build", "Measured", *table["headings"], "Notes"])
    body = ""
    for row in table["rows"]:
        cells = "".join(f'<td data-label="{escape(name, quote=True)}">{escape(cell)}</td>' for name, cell in zip(table["headings"], row["cells"]))
        body += (f'<tr><th scope="row">{anchor(row["label"], row["url"])} <span class="build-meta">build {escape(row["build"])}</span></th>'
                 f'<td data-label="Measured">{escape(row["measured"])}</td>{cells}<td data-label="Notes">{escape(row["notes"])}</td></tr>')
    caption = f"<caption>{escape(table['note'])}</caption>" if table["note"] else ""
    return (f'<table class="bench-table">{caption}'
            f'<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>')


def static_chart_path(spec: dict) -> Path:
    return SITE / f"benchmarks/static-{slug(spec)}.svg"


def static_chart(spec: dict, rows: list[dict], specs: list[dict], suite: str = charts.DEFAULT_SUITE) -> tuple[Path, str | None]:
    """The pre-rendered SVG path of a chart spec and the chart source it must show (None: the chart draws nothing)."""
    built = charts.model(rows, spec["query"], suite, spec.get("box"))
    return static_chart_path(spec), charts.source(spec, built, suite, charts.group_defaults(spec, specs, rows, suite))


def section(spec: dict, rows: list[dict], suite: str, reasons: dict, device_text: dict | None = None, shots: dict | None = None,
            specs: list[dict] | None = None) -> str:
    built = charts.model(rows, spec["query"], suite, spec.get("box"))
    name = slug(spec)
    selected = charts.group_defaults(spec, specs or [spec], rows, suite)
    text = charts.source(spec, built, suite, selected)
    if text is None:
        chart = f'<p class="bench-empty">{escape(charts.empty_text(spec, built))}</p>'
    elif static_chart_path(spec).exists():
        chart = (f'<img src="benchmarks/static-{name}.svg" alt="{escape(spec["heading"])}: '
                 f'{escape(" and ".join(label.lower() for label in spec["series_labels"]))} per build, '
                 f'{escape(charts.SUITE_NAMES[suite])} suite">')
    else:
        chart = f"<pre>{escape(text)}</pre>"
    rows_html = builds_list(built, reasons, selected, shots=shots, suite=suite)
    swatches = ""
    if built["entries"]:
        swatches = "  ".join(f'<span class="swatch {kind}" aria-hidden="true"></span> {escape(label)}'
                             for kind, label in zip(("avg", "low"), spec["series_labels"][:(2 if charts.has_lows(built, selected) else 1)]))
    if spec.get("sub"):
        # A companion chart of the platform above it: a smaller heading and the chart without the device frame.
        title = f'<h3 id="h-{name}">{escape(spec["heading"])}</h3>'
        # Every chart of a platform sits in the platform's own device frame, so switching charts keeps the frame.
        frame = FRAMES[re.sub(r"-(ms|fps)$", "", name)]
        media = f'<figure class="device {frame}">{glass_svg("glass-clip-" + name) if "glass" in frame else ""}{screen(chart, frame, "glass-clip-" + name)}</figure>'
        classes = "bench bench-sub"
    else:
        title = f'<h2 id="h-{name}">{"".join(glyph(icon) for icon in HEADING_ICONS[name])}{escape(spec["heading"])}</h2>'
        media = f'<figure class="device {FRAMES[name]}">{glass_svg("glass-clip-" + name) if "glass" in FRAMES[name] else ""}{screen(chart, FRAMES[name], "glass-clip-" + name)}</figure>'
        classes = "bench"
    return f"""<section class="{classes}" data-platform="{name}" aria-labelledby="h-{name}">
{title}
<p>{escape(charts.section_paragraph(spec, built, device_text))}</p>
<div class="bench-grid">
<div class="bench-media">{media}
<p class="bench-legend">{swatches}</p>
<p class="bench-direction">{escape(charts.direction_note(spec, built, selected))}</p>
<div class="bench-caption">{caption_html(charts.caption_table(built, selected, spec["query"].get("details"), spec["query"].get("windows")))}</div></div>
<fieldset class="bench-rows"{"" if built["entries"] else " hidden"}>{rows_html}</fieldset>
</div>
</section>"""


def render_site_page(summary: dict, rows: list[dict], specs: list[dict], legal_html: str) -> str:
    md = MarkdownIt("commonmark", {"html": False})
    reasons = charts.load_reasons()
    info = charts.load_suite_info()
    suites = "".join(
        f'<label><input type="radio" name="suite" value="{name}"{" checked" if name == charts.DEFAULT_SUITE else ""}> '
        f"{charts.SUITE_NAMES[name]}</label>" for name in charts.SUITE_CHOICES)
    intro = md.render(f"{CAVEAT}\n\nLast measured: {last_measured(summary, rows)}.\n\nThe "
                      f"[results spreadsheet]({SHEET_URL}) holds every number. The methodology is at the bottom of this page.")
    panels = "".join(suite_info(name, info[name]) for name in charts.SUITE_CHOICES)
    method = md.render("\n".join(methodology(summary, rows)))
    device_text = charts.load_device_text()
    shots_path = SITE / "benchmarks/shots/shots.json"
    shots = json.loads(shots_path.read_text(encoding="utf-8")) if shots_path.exists() else {}
    body = "\n".join(section(spec, rows, charts.DEFAULT_SUITE, reasons, device_text, shots, specs) for spec in specs)
    head = head_tags({"description": DESCRIPTION, "og_title": TITLE, "path": "benchmarks.html"})
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE}</title>
<meta name="description" content="{DESCRIPTION}">
<meta name="color-scheme" content="dark">
{head["head_icons"]}
<link rel="stylesheet" href="style.css">
<link rel="stylesheet" href="shell.css">
{head["head_social"]}
</head>
<body>
<a class="skip-link" href="#bench-root">Skip to content</a>
{site_header()}
<main class="page page-bench" id="bench-root" data-csv="benchmarks/results.csv" data-shots="benchmarks/shots/shots.json">
<header class="bench-head">
<h1>Performance benchmarks</h1>
{intro.rstrip()}
</header>
<fieldset class="bench-bar"><legend>Suite</legend><div class="suite-pills"><span class="suite-label" aria-hidden="true">Suite</span>{suites}</div>{panels}</fieldset>
{body}
<div class="method">
{method.replace("<h2>Methodology</h2>", "<h2>Methodology</h2>", 1).rstrip()}
</div>
<footer class="foot">
{legal_html}
</footer>
</main>
<script type="application/json" id="chart-specs">{spec_payload(specs)}</script>
<script type="application/json" id="chart-reasons">{json.dumps(reasons, ensure_ascii=False)}</script>
<script type="application/json" id="chart-devices">{json.dumps(device_text, ensure_ascii=False)}</script>
<script src="{MERMAID}" integrity="{MERMAID_SRI}" crossorigin="anonymous"></script>
<script src="benchmarks/benchmarks.js"></script>
</body>
</html>
"""
