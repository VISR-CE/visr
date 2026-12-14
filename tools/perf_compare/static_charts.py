#!/usr/bin/env python3
"""Pre-render the default view of each headline chart to SVG, the page's no-JavaScript fallback.

Needs Playwright with Chromium (`uv run --with playwright python tools/perf_compare/static_charts.py`) and
network access for the pinned Mermaid script. Not part of CI: rerun it and commit the SVGs when the snapshot or a
chart spec changes. `refresh.py render` then shows each SVG as an `<img>`.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import charts
from site_page import MERMAID, SITE, static_chart


def main() -> int:
    from playwright.sync_api import sync_playwright
    rows, specs = charts.load_snapshot(charts.SNAPSHOT), charts.load_specs(charts.SPECS, charts.load_snapshot(charts.SNAPSHOT))
    (SITE / "benchmarks").mkdir(exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_content("<!doctype html><body></body>")
        page.add_script_tag(url=MERMAID)
        page.add_script_tag(path=str(SITE / "benchmarks/benchmarks.js"))
        page.evaluate("mermaid.initialize(mermaidConfig(true))")  # the dark chart theme the live page uses
        for spec in specs:
            target, text = static_chart(spec, rows, specs)
            if text is None:
                target.unlink(missing_ok=True)
                continue
            # benchmarks.js wraps long labels into `<tspan>` lines, adds value labels, and fits an even margin.
            svg = page.evaluate(
                "async (s) => finishChartSvg((await mermaid.render('static', prepareMermaidSource(s))).svg, s)",
                text,
            )
            # The value labels use `currentColor`, which an `<img>` resolves to black: set the dark theme's ink on the root.
            svg = svg.replace("<svg ", f'<svg color="#e8f6fa" {charts.STATIC_STAMP}="{charts.static_source_stamp(text)}" ', 1)
            target.write_text(svg + "\n", encoding="utf-8")
            print("wrote", target.relative_to(charts.ROOT))
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
