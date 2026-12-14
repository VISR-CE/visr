"""Sheet export, snapshot fetch, chart generation and page composition."""

from copy import deepcopy
import csv
import re
import io
import json
import struct
import random
import shutil
import subprocess
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from perf_compare import charts, page, sheet_export, sheet_fetch, site_page

ROOT = Path(__file__).resolve().parents[1]


def run(round_, scenario, fps, p99=19.0, machine="Mac mini (M4, 16 GB)"):
    return {"round": round_, "scenario": scenario, "machine": machine, "os": "macOS 27", "resolution": "1280×960",
            "cap": "60", "display_hz": 60, "thermal": "nominal → nominal",
            "metrics": {"fps": fps, "p50_ms": 16.6, "p95_ms": 18.0, "p99_ms": p99, "on_time_pct": 90.0,
                        "worst_ms": 40.0, "frames": 3600, "duration_s": 60.0}}


def record(port="visr", version="0.5.1", mode="capped", delay=0, date="2026-10-26", rounds=3, **extra):
    base = {"port": port, "version": version, "build": "7", "source": "abc123", "machine": "Mac mini (M4, 16 GB)",
            "os": "macOS 27", "browser": "", "method": "metalperftrace on-glass intervals", "frame_mode": mode,
            "native_delay_seconds": delay, "quality_preset": "defaults", "warmup_seconds": 15, "date": date,
            "status": "ok", "release_kind": "release", "artifact": "release build", "sha256": "ff", "scenarios": ["a10"],
            "runs": [run(n, "a10", fps) for n, fps in zip(range(1, rounds + 1), (58.0, 60.0, 62.0))]}
    base.update(extra)
    return base


def summary(*records, **extra):
    return {"schema": 2, "records": list(records), **extra}


def test_rows_aggregate_rounds_and_keep_column_order():
    [row] = sheet_export.rows(summary(record()))
    assert list(row) == list(sheet_export.COLUMNS)
    assert (row["host"], row["chip"], row["memory_gb"], row["machine"]) == ("M4 Mac mini", "M4", "16", "Mac mini")
    assert (row["fps_avg"], row["fps_min"], row["fps_max"], row["rounds"], row["status"]) == ("60.00", "58.00", "62.00", 3, "ok")
    assert row["label"] == "VISR 0.5.1" and row["window"] == "a10" and row["on_time_pct"] == "90.0"


def test_uncapped_rows_omit_cap_and_on_time_and_name_the_delayed_window():
    rec = record(mode="uncapped", delay=90, scenarios=["b30"])
    for item in rec["runs"]:
        item["scenario"] = "b30"
    [row] = sheet_export.rows(summary(rec))
    assert (row["window"], row["cap_fps"], row["on_time_pct"], row["delay_s"]) == ("b30 +90 s", "", "", 90)


def test_unavailable_and_incomplete_sets_stay_visible():
    gone = record(port="opence-web", version="", runs=[], status="unavailable", reason="safari-remote-automation-disabled")
    rows = sheet_export.rows(summary(gone, record(rounds=2)))
    by_port = {row["port"]: row for row in rows}
    assert by_port["opence-web"]["status"] == "unavailable" and by_port["opence-web"]["fps_avg"] == ""
    assert by_port["opence-web"]["notes"] == "safari-remote-automation-disabled"
    assert by_port["visr"]["status"] == "incomplete" and by_port["visr"]["rounds"] == 2


def test_csv_round_trips_with_a_stable_header_and_no_private_names():
    text = sheet_export.to_csv(sheet_export.COLUMNS, sheet_export.rows(summary(record())))
    assert text.splitlines()[0] == ",".join(sheet_export.COLUMNS)
    assert list(csv.DictReader(io.StringIO(text)))[0]["port"] == "visr"
    assert "\r" not in text


def test_every_column_is_documented():
    assert set(sheet_export.DESCRIPTIONS) == set(sheet_export.COLUMNS)


def test_layout_filters_each_port_over_the_results_tab():
    layout = sheet_export.layout(summary(record(), record(port="corece", version="0.3.0")))
    tabs = {tab["name"]: tab for tab in layout["tabs"]}
    assert list(tabs)[:3] == ["README", "charts", "results"]
    assert tabs["visr"]["formula"] .startswith("={results!A1:A")
    assert "corece" in tabs and "device-sweep" not in tabs
    last = sheet_export._column_letter(len(sheet_export.COLUMNS) - 1)
    assert f"results!A1:{last}1" in tabs["visr"]["formula"]


def test_summary_schema_is_checked():
    with pytest.raises(ValueError):
        sheet_export.rows({"schema": 1})


def box_record(port="visr", version="0.5.1", build="7", date="2026-10-26", mode="uncapped", fps=(500.0, 600.0), p99=5.0,
               **extra):
    """A matched-stock campaign set on the Mac reference box with three rounds per window."""
    rec = record(port=port, version=version, mode=mode, date=date, build=build, machine="Mac mini (M6, 24 GB)",
                 quality_preset="matched-stock", scenarios=["a10", "b30"], **extra)
    rec["runs"] = [run(n, scenario, value, p99, "Mac mini (M6, 24 GB)")
                   for n in (1, 2, 3) for scenario, value in (("a10", fps[0]), ("b30", fps[1]))]
    return rec


def csv_rows(rows):
    """Rows as the charts see them: read back from CSV, every value a string."""
    return list(csv.DictReader(io.StringIO(sheet_export.to_csv(sheet_export.COLUMNS, rows))))


def snapshot_rows(*extra):
    return csv_rows(sheet_export.rows(summary(
        box_record(), box_record(version="main", build="5", date="2026-10-24"),
        box_record(port="opence-macos", version="v1.0.2", build="2"),
        record(port="opence-web", version="", runs=[], status="unavailable", reason="safari-remote-automation-disabled"),
        *extra)))


QUERY = {"platform": "Mac", "metrics": ["fps_avg", "fps_1pct_low"], "port_order": ["visr", "opence-macos", "opence-web"],
         "no_data_reason": "no uncapped matched-stock measurement",
         "filter": {"frame_mode": "uncapped", "delay_s": "0", "quality_preset": "matched-stock", "status": "ok"}}


def spec(**overrides):
    base = {"name": "1-mac", "heading": "Mac", "paragraph": "P.", "empty": "No Mac results yet.", "box": "M6 Mac mini",
            "series_labels": ["Average fps", "1% low fps"], "rename": {"OpenCE-macOS": "OpenCE"},
            "chart": {"type": "bar", "horizontal": True, "x_label": "X", "y_label": "Y", "marks": ["A", "B"],
                      "header": "---\nconfig: {}\n---"},
            "query": QUERY}
    base.update(overrides)
    return base


def test_platform_and_reference_box_columns():
    rows = {row["host"]: row for row in snapshot_rows(record())}
    assert (rows["M6 Mac mini"]["platform"], rows["M6 Mac mini"]["reference_box"]) == ("Mac", "true")
    assert rows["M4 Mac mini"]["reference_box"] == "false"
    assert [sheet_export.platform_of(m) for m in ("iPad Pro", "iPhone 17 Pro", "Apple TV 4K", "Apple Vision Pro")] == [
        "iPhone/iPad", "iPhone/iPad", "Apple TV", "Vision Pro"]


def test_every_row_has_a_suite_and_rejected_attempts_get_their_own_rows():
    rec = box_record(rejected=[{"scenario": "a10", "round": 2, "reason": "background CPU"}])
    rows = sheet_export.rows(summary(rec))
    assert {row["suite"] for row in rows} == {"campaign"}
    [gone] = [row for row in rows if row["status"] == "rejected"]
    assert gone["notes"] == "round 2: background CPU" and gone["fps_avg"] == "" and gone["rounds"] == 0
    assert sum(row["status"] == "ok" for row in rows) == 2


def test_not_supported_is_its_own_status():
    rec = box_record(port="corece", version="0.3.0", status="not_supported", reason="Does not support split screen",
                     suite="co-op", runs=[])
    [row] = [r for r in sheet_export.rows(summary(rec)) if r["scenario"] == "a10"]
    assert (row["status"], row["suite"], row["notes"]) == ("not_supported", "co-op", "Does not support split screen")


def test_one_percent_low_is_the_rate_of_the_99th_percentile_interval():
    row = [r for r in snapshot_rows() if r["port"] == "visr" and r["version"] == "0.5.1"][0]
    assert row["fps_1pct_low"] == "200.00"  # 1000 / 5 ms


def test_model_ticks_the_newest_build_of_each_port_and_lists_the_rest_with_reasons():
    built = charts.model(snapshot_rows(), QUERY, "campaign")
    by_key = {charts.entry_key(e): e for e in built["entries"]}
    assert built["box"] == "M6 Mac mini"
    assert by_key["visr@0.5.1@7"]["default"] and not by_key["visr@main@5"]["default"]
    assert by_key["visr@main@5"]["value"] is not None
    assert by_key["opence-web@@7"]["reason"] == "safari-remote-automation-disabled"
    assert by_key["opence-web@@7"]["kind"] == "not_measured"
    assert by_key["visr@0.5.1@7"]["value"] == {"avg": pytest.approx(547.7226, abs=1e-3), "low": pytest.approx(200.0), "details": {}, "windows": ["a10", "b30"], "rows": by_key["visr@0.5.1@7"]["value"]["rows"]}


def entry(port, version, build, date, value, **extra):
    return {"port": port, "port_name": port, "version": version, "build": build, "date": date, "label": f"{port} {version}",
            "url": "", "value": value, "reason": "", "kind": "" if value else "not_measured", "default": False, **extra}


def test_builds_group_by_port_with_the_newest_version_first_and_the_rest_folded_away():
    built = charts.model(snapshot_rows(), QUERY, "campaign")
    groups = {g["port"]: g for g in charts.build_groups(built)}
    visr = groups["visr"]
    assert charts.entry_key(visr["primary"]) == "visr@0.5.1@7" and visr["primary"]["default"]
    assert [charts.entry_key(e) for e in visr["others"]] == ["visr@main@5"]
    assert sum(1 + len(g["others"]) for g in groups.values()) == len(built["entries"])
    assert [g["port"] for g in charts.build_groups(built)] == list(dict.fromkeys(e["port"] for e in built["entries"]))


def test_the_newest_version_leads_even_when_an_older_one_was_measured_later():
    value = {"avg": 1.0, "low": None, "details": {}, "rows": []}
    older_later = entry("visr", "0.6.0", "1", "2026-10-28", value)
    newer = entry("visr", "0.6.1", "2", "2026-10-27", value)
    web = [entry("web", "build-280", "280", "2026-10-27", None), entry("web", "build-314", "314", "2026-10-26", None)]
    built = {"overall": False, "box": "", "entries": [older_later, newer, *web]}
    groups = {g["port"]: g for g in charts.build_groups(built)}
    assert groups["visr"]["primary"] is newer and groups["visr"]["others"] == [older_later]
    assert groups["web"]["primary"]["build"] == "314"
    assert charts.version_key(newer) > charts.version_key(older_later) > charts.version_key(entry("visr", "main", "", "2099-01-01", None))


def test_the_primary_is_the_newest_measured_version_and_a_newer_unmeasured_one_goes_in_the_fold():
    value = {"avg": 1.0, "low": None, "details": {}, "rows": []}
    measured = entry("visr", "0.6.2", "1", "2026-10-27", value, default=True)
    missing = entry("visr", "0.6.3", "2", "2026-10-28", None, reason="no campaign measurements yet")
    group = charts.build_groups({"overall": False, "box": "", "entries": [measured, missing]})[0]
    assert group["primary"] is measured and group["others"] == [missing]
    html = site_page.builds_list({"entries": [measured, missing], "overall": False, "box": ""}, charts.load_reasons())
    assert '<details class="older" data-port="visr"><summary>1 other version</summary>' in html
    assert 'value="visr@0.6.2@1" checked' in html and "not measured here" in html


def test_a_port_with_no_measured_build_is_listed_once_by_its_newest_build():
    built = charts.model(snapshot_rows(), QUERY, "campaign")
    web = next(g for g in charts.build_groups(built) if g["port"] == "opence-web")
    assert web["primary"]["value"] is None and not web["primary"]["default"]


def test_builds_list_shows_one_row_per_port_dims_unmeasured_builds_and_opens_the_reason_in_place():
    reasons = charts.load_reasons()
    built = charts.model(snapshot_rows(), QUERY, "campaign")
    html = site_page.builds_list(built, reasons)
    assert html.count('class="build-group"') == len(charts.build_groups(built))
    assert 'type="checkbox" value="visr@0.5.1@7" checked' in html
    assert 'type="checkbox" value="visr@main@5">' in html and "<details" in html
    off = next(e for e in built["entries"] if e["value"] is None)
    item = site_page.build_item(off, reasons, charts.list_status(built, None)[charts.entry_key(off)])
    reason = charts.plain_reason(off["reason"], reasons)
    assert 'class="build off"' in item and "disabled" in item and "not measured here" in item
    assert f'title="{reason}"' in item and f"<p>{reason}</p>" in item and '<summary class="tag">' in item
    assert "Not measured:" not in item and "<button" not in item


def test_caption_table_has_one_row_per_drawn_build_with_the_detail_columns_and_notes():
    value = {"avg": 10.0, "low": None, "details": {"gpu_p50_ms": 4.15, "gpu_p90_ms": 5.0}, "windows": ["a10"], "rows": []}
    bare = {"avg": 10.0, "low": None, "details": {"gpu_p50_ms": None, "gpu_p90_ms": None}, "windows": ["a10", "b30"], "rows": []}
    one = entry("visr", "0.6.1", "7", "2026-10-27", value, default=True)
    two = entry("gl", "1.0", "", "2026-10-28", bare, default=True, gpu_note="GPU time per frame not available (OpenGL)")
    built = {"overall": False, "box": "M6 Mac mini", "entries": [one, two]}
    table = charts.caption_table(built, None, ["gpu_p50_ms", "gpu_p90_ms"], ["a10", "b30"])
    assert table["headings"] == ["Median GPU time (ms)", "90th-percentile GPU time (ms)"]
    assert table["rows"][0]["cells"] == ["4.15", "5"] and table["rows"][0]["notes"] == "b30 not measured yet"
    assert table["rows"][1]["cells"] == ["\u2013", "\u2013"] and table["rows"][1]["notes"] == "GPU time per frame not available (OpenGL)"
    html = site_page.caption_html(table)
    assert html.count("<tr>") == 3 and "<caption>" not in html and 'data-label="Median GPU time (ms)"' in html
    assert charts.caption_table({**built, "entries": [{**one, "value": None}]}, None, []) is None


def test_suites_without_data_show_not_measured_rows():
    built = charts.model(snapshot_rows(), QUERY, "multiplayer")
    assert all(e["value"] is None for e in built["entries"])
    assert {e["reason"] for e in built["entries"] if e["port"] == "visr"} == {"no multiplayer measurements yet"}


def overall_rows(*extra):
    return snapshot_rows(*extra)


def overall_entry(rows, port, version, selected=None):
    built = charts.model(rows, QUERY, "overall")
    [entry] = [e for e in charts._drawn(built, selected) if e["port"] == port and e["version"] == version]
    return built, entry["value"]


def test_overall_leaves_out_a_build_that_shares_too_few_suites_with_the_rest():
    # VISR also has Multiplayer; OpenCE-macOS has Campaign only. They share one suite, so OpenCE is left out and VISR keeps both.
    extra = [{**box_record(fps=(100.0, 100.0), p99=10.0), "suite": "multiplayer"}]
    rows = overall_rows(*extra)
    built = charts.model(rows, QUERY, "overall")
    suites, kept, left = charts.overall_split(charts._pool(built, None))
    assert suites == ["campaign", "multiplayer"]
    assert [e["port"] for e in kept] == ["visr"] and [e["port"] for e in left] == ["opence-macos"]
    visr = charts._drawn(built, None)[0]["value"]
    assert visr["avg"] == pytest.approx(((500 * 600) ** 0.5 * 100) ** 0.5)
    note = charts.overall_note(built)
    assert note.startswith("Overall covers Campaign and Multiplayer.")
    assert f"OpenCE-macOS v1.0.2: {charts.NOT_IN_OVERALL}. It lacks a suite the other builds share." in note


def test_overall_suite_set_follows_the_ticked_builds():
    extra = [{**box_record(fps=(100.0, 100.0), p99=10.0), "suite": "multiplayer"}]
    built = charts.model(overall_rows(*extra), QUERY, "overall")
    assert charts.overall_note(built, {"visr@0.5.1@7"}) == "Overall covers Campaign and Multiplayer."
    both = {"visr@0.5.1@7", "opence-macos@v1.0.2@2"}
    assert f"OpenCE-macOS v1.0.2: {charts.NOT_IN_OVERALL}" in charts.overall_note(built, both)
    only_opence = charts.overall_note(built, {"opence-macos@v1.0.2@2"})
    assert only_opence == "Overall covers Campaign."
    text = charts.source(spec(), built, "overall", {"visr@0.5.1@7"})
    assert 'title "Overall: uncapped fps, Mac mini M6"' in text and '["VISR 0.5.1"]' in text
    assert charts.source(spec(), built, "overall", set()) is None


def test_overall_draws_one_build_when_two_share_nothing():
    rows = snapshot_rows({**box_record(port="corece", version="0.3.0", build="9", fps=(100.0, 100.0)), "suite": "co-op"})
    built = charts.model(rows, {**QUERY, "port_order": ["visr", "corece"]}, "overall")
    keys = {"visr@0.5.1@7", "corece@0.3.0@9"}
    assert 'title "Overall' in charts.source(spec(), built, "overall", keys)
    assert charts.source(spec(), built, "overall", set()) is None
    assert charts.empty_text(spec(), built) == "No build in this chart has a suite to average."


def window_chart_rows(extra_windows=()):
    """VISR with every Combat window; a second port with only the listed ones."""
    full = box_record(version="0.6.1")
    full["scenarios"] = ["a50-hangar", "b40-exta", "b30-bot"]
    full["runs"] = [run(n, w, 300.0, 5.0, "Mac mini (M6, 24 GB)") for n in (1, 2, 3) for w in ("a50-hangar", "b40-exta", "b30-bot")]
    part = box_record(port="opence-macos", version="v1.0.2", build="2")
    part["scenarios"] = list(extra_windows)
    part["runs"] = [run(n, w, 200.0, 5.0, "Mac mini (M6, 24 GB)") for n in (1, 2, 3) for w in extra_windows]
    for record in (full, part):
        record["suite"] = "combat"
    return csv_rows(sheet_export.rows(summary(full, part)))


def test_a_build_is_drawn_in_a_suite_only_with_every_window_of_that_suite():
    query = {**QUERY, "suite_windows": {"combat": ["a50-hangar", "b40-exta", "b30-bot"]}}
    built = charts.model(window_chart_rows(("b40-exta",)), query, "combat")
    by = {e["port"]: e for e in built["entries"]}
    assert by["visr"]["value"] is not None
    assert by["opence-macos"]["value"] is None
    assert by["opence-macos"]["reason"] == "not measured in Combat: a50-hangar, b30-bot"
    assert charts.plain_reason(by["opence-macos"]["reason"], charts.load_reasons()).startswith("The Combat suite is only measured")
    full = charts.model(window_chart_rows(("a50-hangar", "b40-exta", "b30-bot")), query, "combat")
    assert all(e["value"] is not None for e in full["entries"] if e["port"] in ("visr", "opence-macos"))
    # Without the spec key, partial builds are charted from their windows, as the device charts do.
    loose = charts.model(window_chart_rows(("b40-exta",)), QUERY, "combat")
    assert next(e for e in loose["entries"] if e["port"] == "opence-macos")["value"] is not None


def test_overall_lists_builds_with_no_data_and_defaults_to_the_newest_build_of_each_port():
    built = charts.model(snapshot_rows(), QUERY, "overall")
    by_key = {charts.entry_key(e): e for e in built["entries"]}
    assert by_key["opence-web@@7"]["value"] is None and by_key["opence-web@@7"]["reason"]
    assert by_key["visr@0.5.1@7"]["default"] and not by_key["visr@main@5"]["default"]


def test_not_supported_suite_is_reported_as_not_supported_not_not_measured():
    rec = box_record(port="corece", version="0.3.0", status="not_supported", reason="Does not support split screen",
                     suite="co-op", runs=[])
    built = charts.model(snapshot_rows() + csv_rows(sheet_export.rows(summary(rec))), QUERY, "co-op")
    [entry] = [e for e in built["entries"] if e["port"] == "corece"]
    assert (entry["kind"], entry["reason"]) == ("not_supported", "Does not support split screen")
    text = charts.render_section(spec(), snapshot_rows() + csv_rows(sheet_export.rows(summary(rec))), "co-op")
    assert "Not supported: [CoreCE 0.3.0](https://github.com/mastercheese-dev/CoreCE/releases/tag/build-7) (Does not support split screen)." in text


def test_chart_source_draws_average_then_low_for_the_ticked_builds():
    built = charts.model(snapshot_rows(), QUERY, "campaign")
    text = charts.source(spec(), built, "campaign")
    lines = text.splitlines()
    end_fm = lines.index("---", 1)
    assert lines[0] == "---" and lines[end_fm + 1] == "xychart-beta horizontal"
    assert "width: 520" in text and "plotReservedSpacePercent: 30" in text
    assert 'title "Campaign: uncapped fps, Mac mini M6"' in text
    assert 'x-axis "X" ["VISR 0.5.1", "OpenCE v1.0.2"]' in text
    assert "    bar [547.7, 547.7]" in text and "    bar [200, 200]" in text
    chosen = charts.source(spec(), built, "campaign", {"visr@main@5"})
    assert '["VISR main"]' in chosen
    assert charts.source(spec(), built, "campaign", set()) is None
    assert charts.legend(spec()) == "A Average fps B 1% low fps"
    assert "VISR 0.5.1 (build 7, measured 2026-10-26)" in charts.caption(built)


def test_platform_without_builds_shows_its_explanation_not_a_chart():
    text = charts.render_section(spec(query={**QUERY, "platform": "Vision Pro"}), snapshot_rows(), "campaign")
    assert "No Mac results yet." in text and "```mermaid" not in text


def test_apply_replaces_only_the_marked_block_and_is_idempotent():
    text = f"top\n{charts.BEGIN}\nold\n{charts.END}\nbottom\n"
    once = charts.apply(text, "new")
    assert once.startswith("top\n") and once.endswith("bottom\n") and "old" not in once and "new" in once
    assert charts.apply(once, "new") == once
    with pytest.raises(ValueError):
        charts.apply("no markers", "new")


def test_y_axis_ceiling_gives_headroom():
    assert charts._nice_ceiling(64.8) == 80 and charts._nice_ceiling(0) == 1


def test_fetch_accepts_the_results_header_and_normalizes_line_ends():
    text = sheet_export.to_csv(sheet_export.COLUMNS, snapshot_rows()).replace("\n", "\r\n")
    assert "\r" not in sheet_fetch.validate("\ufeff" + text)


@pytest.mark.parametrize("text", ["<!DOCTYPE html><html>sign in", "a,b\n1,2\n", ",".join(sheet_export.COLUMNS) + "\n"])
def test_fetch_rejects_pages_wrong_tabs_and_empty_results(text):
    with pytest.raises(ValueError):
        sheet_fetch.validate(text)


def test_export_url_names_the_tab():
    assert sheet_fetch.export_url("ID", "12") == "https://docs.google.com/spreadsheets/d/ID/export?format=csv&gid=12"


def test_markdown_page_has_charts_first_methodology_last_and_no_result_tables():
    data = summary(box_record(), box_record(port="opence-macos", version="v1.0.2", build="2"))
    rows = csv_rows(sheet_export.rows(data))
    text = page.render_page(data, rows, [spec()])
    assert text.index("## Results") < text.index("```mermaid") < text.index("## Methodology")
    assert page.SHEET_URL in text and page.SITE_PAGE_URL in text and "—" not in text
    assert "### Suites" in text and "not_supported" in text and "0 rejected attempts" in text
    assert not any(line.startswith("| ") for line in text.splitlines())


def test_site_page_has_a_default_view_suite_switch_and_the_pinned_mermaid():
    data = summary(box_record())
    html = site_page.render_site_page(data, csv_rows(sheet_export.rows(data)), [spec()], "<p>legal</p>")
    assert 'name="suite" value="overall"' in html and 'value="campaign" checked' in html
    assert f'src="{site_page.MERMAID}"' in html and "mermaid@11.12.0" in site_page.MERMAID
    assert site_page.MERMAID_SRI.startswith("sha384-") and 'crossorigin="anonymous"' in html
    assert 'type="checkbox" value="visr@0.5.1@7" checked' in html
    assert '"slug": "mac"' in html and "</script><script" not in html


def test_site_page_groups_benchmarks_heading_and_intro_in_shared_shell():
    data = summary(box_record())
    html = site_page.render_site_page(data, csv_rows(sheet_export.rows(data)), [spec()], "<p>legal</p>")
    head = html.split('<header class="bench-head">', 1)[1].split('</header>', 1)[0]
    assert '<h1>Performance benchmarks</h1>' in head
    assert '<p>' in head and head.index('</h1>') < head.index('<p>')
    assert 'class="bench-bar"' not in head
    assert html.index('<header class="bench-head">') < html.index('<fieldset class="bench-bar">')
    assert '<a class="skip-link" href="#bench-root">Skip to content</a>' in html
    assert '<main class="page page-bench" id="bench-root"' in html
    assert '<link rel="stylesheet" href="shell.css">' in html


def test_committed_snapshot_has_the_export_columns_and_every_spec_renders_from_it():
    rows = charts.load_snapshot(ROOT / "docs/benchmarks/results.csv")
    assert rows and list(rows[0]) == list(sheet_export.COLUMNS)
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        for suite in charts.SUITE_CHOICES:
            assert charts.render_section(item, rows, suite).startswith("#")


def test_pages_copy_of_the_snapshot_is_the_committed_snapshot():
    assert (ROOT / "docs/site/benchmarks/results.csv").read_bytes() == (ROOT / "docs/benchmarks/results.csv").read_bytes()


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_model_draws_the_same_charts_as_python_for_every_suite():
    rows = charts.load_snapshot(ROOT / "docs/benchmarks/results.csv")
    specs = charts.load_specs(ROOT / "docs/benchmarks/charts")
    script = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const rows = m.parseCsv(fs.readFileSync(process.argv[1] + '/docs/benchmarks/results.csv', 'utf8'));
const out = {};
const deviceText = JSON.parse(process.argv[2]);
const reasons = JSON.parse(process.argv[3]);
for (const spec of JSON.parse(fs.readFileSync(0, 'utf8'))) for (const suite of m.SUITES.concat(['overall'])) {
  const built = m.model(rows, spec.query, suite, null, deviceText, reasons);
  out[spec.slug + '/' + suite] = [m.chartSource(spec, built, suite), m.captionText(built, null, spec.query.details, spec.query.windows), built.entries.map((e) => [m.entryKey(e), e.default, e.kind, e.reason]),
    m.buildGroups(built).map((g) => [g.port, m.entryKey(g.primary), g.others.map(m.entryKey)]), m.captionTable(built, null, spec.query.details, spec.query.windows)];
  const firstKey = built.entries.length ? new Set([m.entryKey(built.entries[0])]) : new Set();
  out[spec.slug + '/' + suite + '/first'] = [m.chartSource(spec, built, suite, firstKey), m.captionText(built, firstKey, spec.query.details, spec.query.windows)];
}
console.log(JSON.stringify(out));
"""
    payload = json.dumps([{**item, "slug": site_page.slug(item)} for item in specs])
    done = subprocess.run(["node", "-e", script, str(ROOT), json.dumps(charts.load_device_text()), json.dumps(charts.load_reasons())], input=payload, capture_output=True, text=True, check=True)
    browser = json.loads(done.stdout)
    for item in specs:
        for suite in charts.SUITE_CHOICES:
            built = charts.model(rows, item["query"], suite)
            expected = [charts.source(item, built, suite), charts.caption(built, None, item["query"].get("details"), "", item["query"].get("windows")),
                        [[charts.entry_key(e), e["default"], e["kind"], e["reason"]] for e in built["entries"]],
                        [[g["port"], charts.entry_key(g["primary"]), [charts.entry_key(e) for e in g["others"]]] for g in charts.build_groups(built)],
                        charts.caption_table(built, None, item["query"].get("details"), item["query"].get("windows"))]
            assert browser[f"{site_page.slug(item)}/{suite}"] == expected
            first = {charts.entry_key(built["entries"][0])} if built["entries"] else set()
            assert browser[f"{site_page.slug(item)}/{suite}/first"] == [
                charts.source(item, built, suite, first), charts.caption(built, first, item["query"].get("details"), "", item["query"].get("windows"))]


def test_fetch_lowercases_sheets_booleans_and_keeps_dropped_zeros_readable():
    rows = snapshot_rows()
    for row in rows:
        row["reference_box"] = row["reference_box"].upper()
        row["fps_avg"] = row["fps_avg"].rstrip("0").rstrip(".") if row["fps_avg"] else ""
    text = sheet_export.to_csv(sheet_export.COLUMNS, rows)
    cleaned = list(csv.DictReader(io.StringIO(sheet_fetch.validate(text))))
    assert {row["reference_box"] for row in cleaned} <= {"true", "false"}
    model = charts.model(cleaned, QUERY, "campaign")
    assert any(e["default"] for e in model["entries"])
    assert model["box"] == "M6 Mac mini"


def test_readme_tab_describes_every_column_in_order():
    rows = list(csv.DictReader(io.StringIO(sheet_export.readme_csv())))
    assert [row["column"] for row in rows] == list(sheet_export.COLUMNS) and all(row["meaning"] for row in rows)


def test_nothing_from_the_device_sweep_reaches_the_public_outputs():
    assert not hasattr(sheet_export, "sweep_rows")
    layout = sheet_export.layout(summary(record(), sweep=[{"device": "iPad"}]))
    assert "device-sweep" not in {tab["name"] for tab in layout["tabs"]}
    assert "device-sweep" not in page.render_page(summary(record(), sweep=[{"device": "iPad"}]), [], [])


def test_label_is_the_first_column_and_port_filters_sit_on_column_b():
    assert sheet_export.COLUMNS[:2] == ("label", "port")
    layout = sheet_export.layout(summary(record()))
    assert 'results!B2:B="visr"' in {tab["name"]: tab for tab in layout["tabs"]}["visr"]["formula"]


def test_fetch_reads_columns_by_name_so_a_reordered_sheet_works():
    rows = snapshot_rows()[:3]
    shuffled = list(reversed(sheet_export.COLUMNS)) + ["sheet_only"]
    text = sheet_export.to_csv(shuffled, [{**row, "sheet_only": "x"} for row in rows])
    cleaned = list(csv.DictReader(io.StringIO(sheet_fetch.validate(text))))
    assert list(cleaned[0]) == list(sheet_export.COLUMNS)
    assert [r["label"] for r in cleaned] == [r["label"] for r in rows]
    with pytest.raises(ValueError, match="lacks results columns: window"):
        sheet_fetch.validate(sheet_export.to_csv([c for c in sheet_export.COLUMNS if c != "window"],
                                                 [{k: v for k, v in rows[0].items() if k != "window"}]))


def test_reason_codes_become_plain_sentences_and_unknown_text_passes_through():
    reasons = charts.load_reasons()
    assert charts.plain_reason("console-unavailable", reasons) == "The app has no frame-time readout we could capture."
    assert charts.plain_reason("no co-op measurements yet", reasons) == "The split-screen co-op suite has not been run for this build."
    assert charts.plain_reason("missing multiplayer, co-op", reasons) == "No overall result: missing multiplayer, co-op."
    assert charts.plain_reason("Does not support split screen", reasons) == "Does not support split screen"


def test_every_reason_code_in_the_committed_data_has_a_plain_sentence():
    rows = charts.load_snapshot(ROOT / "docs/benchmarks/results.csv")
    reasons = charts.load_reasons()
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        for suite in charts.SUITE_CHOICES:
            for entry in charts.model(rows, item["query"], suite)["entries"]:
                if entry["value"] is None:
                    assert charts.plain_reason(entry["reason"], reasons) != entry["reason"], entry["reason"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_plain_reasons_match_python():
    codes = ["safari-remote-automation-disabled", "console-unavailable", "no multiplayer measurements yet",
             "missing campaign, co-op", "Does not support split screen", "toString"]
    reasons = charts.load_reasons()
    script = ("const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');"
              "const r = JSON.parse(process.argv[2]); console.log(JSON.stringify(JSON.parse(process.argv[3]).map((c) => m.plainReason(c, r))));")
    done = subprocess.run(["node", "-e", script, str(ROOT), json.dumps(reasons), json.dumps(codes)],
                          capture_output=True, text=True, check=True)
    assert json.loads(done.stdout) == [charts.plain_reason(code, reasons) for code in codes]


def test_only_released_builds_reach_the_public_rows():
    kept = [record(), record(port="opence-web", version="build-280", release_kind="hosted web build (release channel)")]
    dropped = [record(version="main", release_kind="pre-release main build"),
               record(port="opence-web", version="", release_kind="hosted web build")]
    rows = sheet_export.rows(summary(*kept, *dropped))
    assert {(row["port"], row["version"]) for row in rows} == {("visr", "0.5.1"), ("opence-web", "build-280")}
    assert not any(row["release_kind"] == "pre-release main build" for row in rows)
    assert "main" not in {row["version"] for row in rows}


def test_fetch_drops_unreleased_rows_even_if_the_sheet_still_has_them():
    rows = [row for row in snapshot_rows() if row["port"] != "opence-web"]
    unreleased = {**rows[0], "label": "VISR dev", "version": "dev", "release_kind": "pre-release main build"}
    text = sheet_export.to_csv(sheet_export.COLUMNS, [*rows, unreleased])
    cleaned = list(csv.DictReader(io.StringIO(sheet_fetch.validate(text))))
    assert "VISR dev" not in {row["label"] for row in cleaned} and len(cleaned) == len(rows)


def test_fetch_drops_the_opence_web_port_even_if_the_sheet_still_has_it():
    rows = [row for row in snapshot_rows() if row["port"] != "opence-web"]
    web = {**rows[0], "label": "OpenCE web build-314", "port": "opence-web", "release_kind": "hosted web build (release channel)"}
    text = sheet_export.to_csv(sheet_export.COLUMNS, [*rows, web])
    cleaned = list(csv.DictReader(io.StringIO(sheet_fetch.validate(text))))
    assert "opence-web" not in {row["port"] for row in cleaned} and len(cleaned) == len(rows)


def test_chart_palette_is_applied_to_every_spec_and_the_site_uses_the_icon_colors():
    css = (ROOT / "docs/site/style.css").read_text()
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        palette = item["chart"]["palette"]
        assert "__PALETTE__" in item["chart"]["header"]
        assert ", ".join(palette) in charts.header_text(item["chart"])
    assert "--visr-blue: #1fa9d4" in css and "--visr-gold: #ffc24d" in css
    assert "--chart-avg: var(--visr-blue)" in css and "--chart-low: var(--visr-gold)" in css


def test_home_page_links_to_the_benchmarks_page_and_the_readme_to_its_site_address():
    assert 'href="benchmarks.html"' in (ROOT / "docs/site/index.html").read_text()
    readme = (ROOT / "README.md").read_text()
    assert "(https://visr.gg/benchmarks.html)" in readme and "docs/benchmarks.md" not in readme


def test_pages_chart_script_fits_an_even_margin_and_draws_no_gridlines():
    script = (ROOT / "docs/site/benchmarks/benchmarks.js").read_text()
    assert "function finishChart" in script and "finishChartSvg" in script and "gridline" not in script.replace("no gridline", "")


def _method_row(port, port_name, platform, host, method, mode, suite="campaign", cap="60", hz="60", resolution="1280×960"):
    row = dict.fromkeys(sheet_export.COLUMNS, "")
    row.update(port=port, port_name=port_name, platform=platform, host=host, method=method, frame_mode=mode, suite=suite,
               cap_fps=cap, display_hz=hz, resolution=resolution, status="ok", fps_avg="60", fps_1pct_low="50")
    return row


def test_methodology_states_each_platforms_timing_method_from_the_rows():
    rows = [_method_row("visr", "VISR", "Mac", "M6 Mac mini", "metalperftrace on-glass intervals", "uncapped"),
            _method_row("visr", "VISR", "iPhone/iPad", "M1 iPad Pro", "Instruments Metal System Trace displayed-surfaces-interval", "capped"),
            _method_row("master-chef", "master-chef", "Vision Pro", "M2 Vision Pro", "app telemetry, engine frames per second",
                        "capped", cap="30", hz="90"),
            _method_row("halo-og", "Halo OG", "Mac", "M6 Mac mini", "metalperftrace on-glass intervals", "capped",
                        resolution="3200×2400")]
    text = "\n".join(page.methodology({"records": []}, rows))
    assert "**iPhone/iPad** (M1 iPad Pro; frame cap on): Instruments Metal System Trace" in text
    assert "within 1%" in text
    assert "**Vision Pro** (M2 Vision Pro; frame cap on): The app's own benchmark report" in text
    assert "master-chef runs at a fixed 30 fps as shipped, below the 90 Hz display" in text
    assert "iPhone/iPad and Vision Pro charts use runs presented at the device's display rate" in text
    assert "limited by its CPU command submission, not by a frame cap" in text and "shadow size, model LOD and field of view" in text
    assert "Multiplayer:** a hosted Slayer match on Chill Out and one on Blood Gulch" in text
    assert "No measurements yet" in text.split("**Multiplayer:**")[1].split("**Co-op:**")[0]


def test_multiplayer_line_reports_measured_ports_when_the_data_has_rows():
    rows = [_method_row("visr", "VISR", "Mac", "M6 Mac mini", "metalperftrace on-glass intervals", "uncapped", suite="multiplayer")]
    text = "\n".join(page.methodology({"records": []}, rows))
    assert "Measured on 1 port: VISR." in text.split("**Multiplayer:**")[1].split("**Co-op:**")[0]


def test_device_chart_titles_name_the_display_rate_not_uncapped():
    spec = {"chart": {"title_unit": "fps at display rate"}}
    assert charts.chart_title(spec, {"box": "M1 iPad Pro"}, "campaign") == "Campaign: fps at display rate, M1 iPad Pro"
    assert charts.chart_title({"chart": {}}, {"box": "M6 Mac mini"}, "campaign") == "Campaign: uncapped fps, M6 Mac mini"


def test_a_build_without_a_1pct_low_keeps_the_series_for_the_builds_that_have_one():
    base = {**_method_row("master-chef", "master-chef", "Vision Pro", "M2 Vision Pro", "app telemetry", "capped", cap="30", hz="90"),
            "reference_box": "true", "suite": "campaign", "window": "a10", "date": "2026-10-27", "quality_preset": "defaults"}
    chef = {**base, "label": "master-chef 1.0.3", "version": "1.0.3", "build": "103", "fps_avg": "29.87", "fps_1pct_low": ""}
    visr = {**base, "port": "visr", "port_name": "VISR", "label": "VISR 0.6.0", "version": "0.6.0", "build": "7",
            "frame_mode": "display", "fps_avg": "89.18", "fps_1pct_low": "72.77", "p95_ms": "12.01", "on_time_pct": "91.98"}
    query = {"platform": "Vision Pro", "metrics": ["fps_avg", "fps_1pct_low"], "port_order": ["visr", "master-chef"],
             "details": ["p95_ms", "on_time_pct"],
             "filter": {"frame_mode": ["capped", "display"], "quality_preset": "defaults", "status": "ok"}}
    spec = {"chart": {"horizontal": True}, "series_labels": ["Average fps", "1% low fps"], "query": query, "heading": "Vision Pro",
            "paragraph": "x", "empty": "none"}
    built = charts.model([chef, visr], query, "campaign")
    by_port = {e["port"]: e["value"] for e in built["entries"]}
    assert by_port["master-chef"]["low"] is None and by_port["visr"]["low"] == pytest.approx(72.77)
    text = charts.source(spec, built, "campaign")
    assert "bar [89.2, 29.9]" in text and "bar [72.8, 0]" in text
    assert "1% low" in charts.legend({**spec, "chart": {"marks": ["a", "b"]}}, built)
    note = charts.caption(built, None, query["details"])
    assert "12 ms 95th-percentile frame time, 92% of frames on time" in note and "no frame times reported" in note
    assert "bar [29.9]" in charts.source(spec, built, "campaign", {"master-chef@1.0.3@103"})
    only_chef = charts.model([chef], query, "campaign")
    assert "1% low" not in charts.legend({**spec, "chart": {"marks": ["a", "b"]}}, only_chef)


def test_pinned_source_builds_link_to_their_commit():
    assert sheet_export.release_url("117", "b25332ef9", "130") == "https://github.com/zschwendi/117-vision/commit/b25332ef9"
    assert sheet_export.release_url("117", "", "130") == ""


def test_release_urls_name_each_ports_release_page_and_never_a_download():
    cases = [("visr", "0.6.0", "", "https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.0"),
             ("beeman", "0.3.0", "", "https://github.com/bmanturner/halo-ce-universal/releases/tag/apple-v0.3.0"),
             ("corece", "0.3.0", "44", "https://github.com/mastercheese-dev/CoreCE/releases/tag/build-44"),
             ("snailbbq", "0.2.118-beta", "", "https://github.com/SnailBBQ/Halo-CE-IOS/releases/tag/v0.2.118-beta"),
             ("halopad", "0.3.12", "", "https://github.com/chrissotraidis/projectreach/releases/tag/v0.3.12"),
             ("opence-web", "build-280", "280", "https://halocombatevolved.com/")]
    for port, version, build, expected in cases:
        assert sheet_export.release_url(port, version, build) == expected
    assert sheet_export.release_url("unknown-port", "1", "") == ""
    assert sheet_export.release_url("visr", "main", "") == ""  # a pre-release build has no release page
    assert sheet_export.release_url("corece", "0.3.0", "") == ""  # its release page is named by build
    assert all("/download" not in url and "/assets/" not in url for url in sheet_export.RELEASE_PAGES.values())


def test_a_builds_label_links_to_its_release_in_the_caption_and_the_builds_list():
    rows = charts.load_snapshot(ROOT / "docs/benchmarks/results.csv")
    spec = next(item for item in charts.load_specs(ROOT / "docs/benchmarks/charts", rows) if item["query"]["platform"] == "Apple TV")
    built = charts.model(rows, spec["query"], "campaign")
    entry = next(e for e in built["entries"] if e["port"] == "visr" and e["default"])
    url = f"https://github.com/VISR-CE/visr/releases/tag/visr-v{entry['version']}"
    assert entry["url"] == url
    assert f"]({url}) (build" in charts.caption(built, None, None, "markdown")
    assert charts.caption(built) == "".join(text for text, _ in charts.caption_parts(built))
    html = site_page.section(spec, rows, "campaign", charts.load_reasons())
    assert f'href="{url}"' in html


def test_gpu_columns_average_the_rounds_and_stay_empty_unless_every_round_has_them():
    rec = box_record()
    for index, item in enumerate(rec["runs"]):
        item["metrics"].update(gpu_p50_ms=0.4 + 0.1 * (index % 3), gpu_p90_ms=1.0)
    [first, *_] = [r for r in sheet_export.rows(summary(rec)) if r["window"] == "a10"]
    assert (first["gpu_p50_ms"], first["gpu_p90_ms"]) == ("0.50", "1.00")
    del rec["runs"][0]["metrics"]["gpu_p50_ms"]
    [first, *_] = [r for r in sheet_export.rows(summary(rec)) if r["window"] == "a10"]
    assert first["gpu_p50_ms"] == "" and first["gpu_p90_ms"] == "1.00"


def test_hook_columns_carry_the_union_time_and_the_saturated_flag():
    rec = box_record()
    for item in rec["runs"]:
        item["metrics"].update(gpu_p50_ms=4.0, gpu_p90_ms=5.0, gpu_union_ms=3.5)
    [first, *_] = [r for r in sheet_export.rows(summary(rec)) if r["window"] == "a10"]
    assert (first["gpu_union_ms"], first["gpu_saturated"]) == ("3.50", "")
    rec["runs"][0]["metrics"]["gpu_saturated"] = True
    [first, *_] = [r for r in sheet_export.rows(summary(rec)) if r["window"] == "a10"]
    assert first["gpu_saturated"] == "true"
    assert {"gpu_union_ms", "gpu_saturated"} <= set(sheet_export.OPTIONAL)   # an older sheet without them still reads


def test_uncapped_charts_draw_the_average_alone_and_list_gpu_frame_time_under_the_chart():
    rows = snapshot_rows()
    for row in rows:
        if row["port"] == "visr" and row["version"] == "0.5.1":
            row.update(gpu_p50_ms="0.45", gpu_p90_ms="1.2")
    query = {**QUERY, "metrics": ["fps_avg"], "details": ["gpu_p50_ms", "gpu_p90_ms"]}
    built = charts.model(rows, query, "campaign")
    visr = next(e for e in built["entries"] if e["port"] == "visr" and e["version"] == "0.5.1")
    assert visr["value"]["low"] is None
    note = charts.caption(built, {charts.entry_key(visr)}, query["details"])
    assert "0.45 ms median GPU time per rendered frame, 1.2 ms 90th-percentile GPU time per rendered frame" in note
    other = next(e for e in built["entries"] if e["port"] == "opence-macos")
    assert "no GPU times reported" in charts.caption(built, {charts.entry_key(other)}, query["details"])


def test_overall_lists_the_geometric_mean_of_each_suites_gpu_time_and_never_claims_no_data_when_there_is_some():
    extra = [{**box_record(fps=(100.0, 100.0), p99=10.0), "suite": "multiplayer"}]
    rows = snapshot_rows(*extra)
    for row in rows:
        if row["port"] == "visr" and row["version"] == "0.5.1":
            row.update(gpu_p50_ms="1.0" if row["suite"] == "campaign" else "4.0", gpu_p90_ms="2.0")
    query = {**QUERY, "metrics": ["fps_avg"], "details": ["gpu_p50_ms", "gpu_p90_ms"]}
    built = charts.model(rows, query, "overall")
    keys = {"visr@0.5.1@7"}
    assert "2 ms median GPU time per rendered frame, 2 ms 90th" in charts.caption(built, keys, query["details"])
    # One suite without a median GPU time leaves that clause out instead of averaging the rest.
    for row in rows:
        if row["suite"] == "multiplayer":
            row["gpu_p50_ms"] = ""
    built = charts.model(rows, query, "overall")
    text = charts.caption(built, keys, query["details"])
    assert "median GPU time" not in text and "2 ms 90th-percentile GPU time per rendered frame" in text


def test_capped_charts_keep_the_one_percent_low_and_list_on_time_share():
    query = {**QUERY, "details": ["on_time_pct"]}
    rows = snapshot_rows()
    for row in rows:
        row.update(on_time_pct="93.26")
    built = charts.model(rows, query, "campaign")
    entry = built["entries"][0]
    assert entry["value"]["low"] is not None
    assert "93.3% of frames on time" in charts.caption(built, {charts.entry_key(entry)}, ["on_time_pct"])


def test_a_one_percent_low_above_the_average_is_drawn_at_the_average():
    rows = snapshot_rows()
    for row in rows:
        row.update(fps_1pct_low="900")
    built = charts.model(rows, QUERY, "campaign")
    entry = built["entries"][0]
    text = charts.source(spec(), built, "campaign", {charts.entry_key(entry)})
    average = text.split("    bar [")[1].split("]")[0]
    low = text.split("    bar [")[2].split("]")[0]
    assert low == average


def test_last_measured_is_the_newest_date_among_the_summary_and_every_row():
    from perf_compare.page import last_measured
    rows = snapshot_rows()
    assert last_measured({"records": [{"date": "2026-10-26"}]}, []) == "2026-10-26"
    assert last_measured({"records": [{"date": "2026-10-26"}]}, [{**rows[0], "date": "2026-10-27"}]) == "2026-10-27"
    assert last_measured({}, [{**rows[0], "date": "2026-10-24"}, {**rows[0], "date": "2026-10-25"}]) == "2026-10-25"
    assert last_measured({}, []) == "unknown"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_overall_matches_python_on_mixed_suites():
    extra = [{**box_record(fps=(100.0, 100.0), p99=10.0), "suite": "multiplayer"},
             {**box_record(fps=(300.0, 300.0), p99=20.0), "suite": "combat"},
             {**box_record(port="opence-macos", version="v1.0.2", build="2", fps=(50.0, 50.0), p99=40.0), "suite": "combat"}]
    rows = snapshot_rows(*extra)
    script = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const built = m.model(input.rows, input.spec.query, 'overall', null, input.deviceText);
console.log(JSON.stringify(input.selections.map((keys) => {
  const picked = keys === null ? null : new Set(keys);
  return [m.chartSource(input.spec, built, 'overall', picked), m.captionText(built, picked, [])];
})));
"""
    selections = [None, ["visr@0.5.1@7"], ["visr@0.5.1@7", "opence-macos@v1.0.2@2"], []]
    done = subprocess.run(["node", "-e", script, str(ROOT)], capture_output=True, text=True, check=True,
                          input=json.dumps({"rows": rows, "spec": spec(), "selections": selections, "deviceText": charts.load_device_text()}))
    built = charts.model(rows, QUERY, "overall")
    expected = [[charts.source(spec(), built, "overall", None if keys is None else set(keys)),
                 charts.caption(built, None if keys is None else set(keys), [])] for keys in selections]
    assert json.loads(done.stdout) == expected
    assert "Overall covers Campaign and Combat." in expected[0][1] and charts.NOT_IN_OVERALL not in expected[0][1]
    assert "Overall covers Campaign, Combat and Multiplayer." in expected[1][1]


def window_record(key, runs_extra=None, **extra):
    rec = box_record(**extra)
    rec["scenarios"] = [key]
    rec["runs"] = [{**run(n, key, 200.0 + n, 5.0, "Mac mini (M6, 24 GB)"), "drawable": "2560×1920", **(runs_extra or {})}
                   for n in (1, 2, 3)]
    return rec


def test_new_windows_get_their_suite_kind_drawable_and_fingerprint_columns():
    fingerprint = {"kind": "battle", "end": {"(ai_living_count ext_a_area_a_cov)": "27"}}
    rec = window_record("b40-exta", {"fingerprint": fingerprint, "cpu_p50_ms": 6.1})
    [row] = sheet_export.rows(summary(rec))
    assert (row["suite"], row["window"], row["window_kind"], row["drawable"]) == ("combat", "b40-exta", "battle", "2560×1920")
    assert row["cpu_p50_ms"] == "6.10"
    assert json.loads(row["fingerprint"]) == {"(ai_living_count ext_a_area_a_cov)": ["27", "27", "27"]}
    [cut] = sheet_export.rows(summary(window_record("x70-bridge")))
    assert (cut["suite"], cut["window_kind"]) == ("cutscenes", "cutscene")
    [old] = sheet_export.rows(summary(record()))
    assert (old["suite"], old["window_kind"], old["drawable"], old["cpu_p50_ms"]) == ("campaign", "opening", "", "")


def test_a_window_without_a_console_is_a_not_measured_row_with_its_reason():
    rec = window_record("x70-bridge", port="corece", version="0.3.0", window_status={
        "x70-bridge": {"status": "not_measured", "reason": "no unattended console"}})
    rec["runs"], rec["status"] = [], "unavailable"
    [row] = sheet_export.rows(summary(rec))
    assert (row["status"], row["notes"], row["suite"]) == ("not_measured", "no unattended console", "cutscenes")
    built = charts.model(snapshot_rows() + csv_rows([row]), QUERY, "cutscenes")
    [entry] = [e for e in built["entries"] if e["port"] == "corece"]
    assert (entry["kind"], entry["reason"]) == ("not_measured", "no unattended console")
    assert charts.plain_reason(entry["reason"], charts.load_reasons()) != entry["reason"]


def test_outlier_flags_reach_the_notes_column():
    rec = window_record("a50-hangar")
    rec["runs"][2]["flags"] = ["(ai_living_count hangar_marines) ended at 0, outside the other rounds (3 to 4)"]
    [row] = sheet_export.rows(summary(rec))
    assert row["notes"].startswith("round 3: (ai_living_count hangar_marines)")


def test_fetch_accepts_a_sheet_from_before_the_new_columns():
    old = [c for c in sheet_export.COLUMNS if c not in sheet_export.OPTIONAL]
    text = sheet_export.to_csv(old, [{k: v for k, v in r.items() if k in old} for r in snapshot_rows()])
    cleaned = list(csv.DictReader(io.StringIO(sheet_fetch.validate(text))))
    assert list(cleaned[0]) == list(sheet_export.COLUMNS) and cleaned[0]["drawable"] == ""
    with pytest.raises(ValueError, match="lacks results columns: window"):
        sheet_fetch.validate(sheet_export.to_csv([c for c in old if c != "window"], [{k: "" for k in old if k != "window"}]))


def test_methodology_describes_combat_and_cutscenes_only_once_they_have_rows():
    from perf_compare import page
    plain = "\n".join(page.suite_section(snapshot_rows()))
    assert "**Combat:**" not in plain and "the opening of a10" in plain
    rows = snapshot_rows() + csv_rows(sheet_export.rows(summary(window_record("a50-hangar"), window_record("c10"))))
    text = "\n".join(page.suite_section(rows))
    assert "**Combat:**" in text and "**Cutscenes:**" in text and "the openings of c10" in text
    assert "2560×1920 drawable" in text and "equivalent workloads, not replays" in text
    assert "Overall:" in text and "the same suites for every build drawn in it" in text
    assert "TestFlight" not in text


def _listed(html):
    """(checked and enabled keys, disabled keys) from a rendered Builds box."""
    inputs = re.findall(r'<input type="checkbox" value="([^"]+)"([^>]*)>', html)
    return ({key for key, attrs in inputs if "checked" in attrs and "disabled" not in attrs},
            {key for key, attrs in inputs if "disabled" in attrs})


def test_the_builds_list_matches_the_chart_for_every_platform_and_suite_in_the_data():
    rows = charts.load_snapshot(ROOT / "docs/benchmarks/results.csv")
    reasons = charts.load_reasons()
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        for suite in charts.SUITE_CHOICES:
            built = charts.model(rows, item["query"], suite)
            drawn = {charts.entry_key(e) for e in charts._drawn(built, None)}
            checked, disabled = _listed(site_page.builds_list(built, reasons))
            assert checked == drawn, (item["name"], suite)
            assert checked.isdisjoint(disabled)
            # Ticking every available build keeps the two in step, and so does unticking them all.
            status = charts.list_status(built, None)
            available = {charts.entry_key(e) for e in built["entries"] if charts.entry_key(e) not in status and e["value"] is not None}
            for selected in (available, set()):
                checked, _ = _listed(site_page.builds_list(built, reasons, selected))
                assert checked == {charts.entry_key(e) for e in charts._drawn(built, selected)}, (item["name"], suite)


def test_a_build_missing_a_suite_is_grayed_out_in_overall_with_the_suites_it_lacks():
    extra = [{**box_record(fps=(100.0, 100.0), p99=10.0), "suite": "multiplayer"}]
    built = charts.model(snapshot_rows(*extra), QUERY, "overall")
    status = charts.list_status(built, None)
    assert status["opence-macos@v1.0.2@2"] == {"kind": "not_in_overall", "tag": charts.NOT_IN_OVERALL,
                                                "reason": "Overall averages at least two suites that the most drawn builds share, and this build lacks one of them."}
    html = site_page.builds_list(built, charts.load_reasons())
    assert "lacks one of them" in html and charts.NOT_IN_OVERALL in html
    checked, disabled = _listed(html)
    assert "opence-macos@v1.0.2@2" in disabled and "visr@0.5.1@7" in checked


def test_port_notes_land_in_the_notes_cell_of_that_ports_builds():
    rows = snapshot_rows()
    built = charts.model(rows, {**QUERY, "build_notes": {"visr": "Replays a recorded route."}}, "campaign")
    table = charts.caption_table(built, None, [])
    notes = {r["label"]: r["notes"] for r in table["rows"]}
    assert notes[next(e["label"] for e in built["entries"] if e["port"] == "visr" and e["default"])].startswith("Replays a recorded route")
    assert all("recorded route" not in r["notes"] for r in table["rows"] if "VISR" not in r["label"] and "visr" not in r["label"].lower())


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_list_status_matches_python_for_every_platform_and_suite():
    rows = charts.load_snapshot(ROOT / "docs/benchmarks/results.csv")
    specs = charts.load_specs(ROOT / "docs/benchmarks/charts")
    script = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
console.log(JSON.stringify(input.specs.map((spec) => input.suites.map((suite) => {
  const built = m.model(input.rows, spec.query, suite, null, input.deviceText, input.reasons);
  return [m.listStatus(built, null), m.captionTable(built, null, spec.query.details, spec.query.windows)];
}))));
"""
    done = subprocess.run(["node", "-e", script, str(ROOT)], capture_output=True, text=True, check=True,
                          input=json.dumps({"rows": rows, "specs": specs, "suites": list(charts.SUITE_CHOICES),
                                          "deviceText": charts.load_device_text(), "reasons": charts.load_reasons()}))
    expected = [[[charts.list_status(b, None), charts.caption_table(b, None, s["query"].get("details"), s["query"].get("windows"))]
                 for b in (charts.model(rows, s["query"], suite) for suite in charts.SUITE_CHOICES)] for s in specs]
    assert json.loads(done.stdout) == json.loads(json.dumps(expected))


def test_both_pages_share_the_site_header_stylesheet_and_footer():
    site = ROOT / "docs/site"
    home, bench = (site / "index.html").read_text(), (site / "benchmarks.html").read_text()
    for page, current in ((home, "Home"), (bench, "Benchmarks")):
        header = re.search(r'<nav class="site-nav".*?</nav>', page, re.S).group(0)
        links = re.findall(r'<a href="([^"]+)"([^>]*)>(.*?)</a>', header, re.S)
        assert [(href, re.sub(r'<svg.*?</svg>|<span class="sr-only">.*?</span>', '', text)) for href, _, text in links] == [
            ("./", "Home"), ("benchmarks.html", "Benchmarks"),
            ("https://github.com/VISR-CE/visr/milestones?sort=due_date&amp;direction=asc", "Roadmap"),
            ("https://forms.gle/bhjDV4XhRWbZjQet8", "Become a tester")]
        assert [href for href, attrs, _ in links if 'target="_blank"' in attrs] == [
            "https://github.com/VISR-CE/visr/milestones?sort=due_date&amp;direction=asc", "https://forms.gle/bhjDV4XhRWbZjQet8"]
        assert re.findall(r'aria-current="page">([^<]+)<', header) == [current]
        assert '<link rel="stylesheet" href="style.css">' in page and "<style>" not in page
        assert "TestFlight" not in page and '<footer class="foot">' in page
    assert re.search(r'<footer class="foot">(.*?)</footer>', home, re.S).group(1).strip() == re.search(r'<footer class="foot">(.*?)</footer>', bench, re.S).group(1).strip()


def test_every_suite_describes_itself_and_its_window_screenshots_exist():
    info = charts.load_suite_info()
    assert set(info) == set(charts.SUITE_CHOICES)
    html = (ROOT / "docs/site/benchmarks.html").read_text()
    for name, item in info.items():
        assert f'<div class="suite-info" data-suite="{name}">' in html and item["description"]
        assert (name == "overall") == ("windows" not in item)
        for window in item.get("windows", []):
            if "shot" in window:
                thumb = ROOT / "docs/site/benchmarks/thumbs" / f'{window["shot"]}.jpg'
                assert thumb.is_file() and thumb.stat().st_size < 12_000, thumb.name


def test_platform_text_names_no_port_and_no_suite_windows():
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        text = item["paragraph"]
        for word in ("Halo OG", "Chupathingy", "OpenGL", "master-chef", "Campaign", "Combat", "Cutscenes", "b30", "c10"):
            assert word not in text, (item["name"], word)


def test_the_co_op_suite_is_named_split_screen_co_op_wherever_a_reader_sees_it():
    assert charts.SUITE_NAMES["co-op"] == "Split-screen co-op"
    html = (ROOT / "docs/site/benchmarks.html").read_text()
    assert "Split-screen co-op</label>" in html and 'value="co-op"' in html
    assert not re.search(r"(?<![-\w])Co-op(?!\w)", re.sub(r"<script.*?</script>", "", html, flags=re.S))
    assert "Split-screen co-op is drawn flat" in html
    assert "Split-screen co-op" in (ROOT / "docs/benchmarks.md").read_text()


def test_the_sticky_suite_bar_is_nearly_opaque_without_a_blur_and_keeps_its_full_width_bleed_and_line():
    css = (ROOT / "docs/site/style.css").read_text()
    bar = css[css.index(".bench-bar::before"):]
    # A backdrop blur on the sticky bar makes Safari repaint it on every scroll frame.
    assert "backdrop-filter" not in css and "backdrop-filter" not in (ROOT / "docs/site/shell.css").read_text()
    assert re.search(r"color-mix\(in srgb, var\(--bg\) 9[5-9]%, transparent\)", bar)
    assert "position: sticky" in css
    script = (ROOT / "docs/site/benchmarks/benchmarks.js").read_text()
    assert not re.search(r"""addEventListener\(\s*["']scroll["']|onscroll""", script)  # the bar is CSS only
    assert "width: 100vw" in bar and "border-bottom: 1px solid var(--line)" in bar
    assert "display: contents" in css and ".suite-text { order: 2; flex: 1 1 100%" in css


def test_the_suite_label_wraps_with_the_pills_and_the_legend_takes_no_room_so_the_bar_background_covers_its_whole_box():
    css = (ROOT / "docs/site/style.css").read_text()
    legend = re.search(r"\.bench-bar legend \{([^}]*)\}", css).group(1)
    assert "position: absolute" in legend and "float" not in legend
    html = (ROOT / "docs/site/benchmarks.html").read_text()
    assert re.search(r'<legend>Suite</legend><div class="suite-pills"><span class="suite-label" aria-hidden="true">Suite</span><label>', html)


def test_the_pills_row_reserves_the_height_of_a_screenshot_so_the_suite_bar_never_changes_height():
    css = (ROOT / "docs/site/style.css").read_text()
    assert re.search(r"@media \(min-width: 900px\) \{[^@]*\.suite-pills \{ min-height: 50px; \}", css)


def test_benchmark_platform_headings_carry_the_home_pages_icons_hidden_from_screen_readers():
    site = ROOT / "docs/site"
    bench, home = (site / "benchmarks.html").read_text(), (site / "index.html").read_text()
    expected = {"mac": ["mac"], "iphone-ipad": ["iphone", "ipad"], "apple-tv": ["apple-tv"], "vision-pro": ["vision-pro"]}
    for slug, icons in expected.items():
        heading = re.search(rf'<h2 id="h-{slug}">(.*?)</h2>', bench, re.S).group(1)
        glyphs = re.findall(r'<span class="nav-icon">(<svg.*?</svg>)</span>', heading, re.S)
        assert len(glyphs) == len(icons) and all('aria-hidden="true"' in g for g in glyphs)
        for icon, markup in zip(icons, glyphs):
            assert markup == (site / "icons/nav" / f"{icon}.svg").read_text().strip()
            assert markup in home


def test_other_versions_stay_closed_and_the_summary_counts_the_ones_drawn():
    rows = charts.load_snapshot(ROOT / "docs/benchmarks/results.csv")
    reasons = charts.load_reasons()
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        for suite in charts.SUITE_CHOICES:
            built = charts.model(rows, item["query"], suite)
            html = site_page.builds_list(built, reasons)
            assert not re.search(r"<details class=\"older\"[^>]* open", html), (item["name"], suite)
    value = {"avg": 1.0, "low": None, "details": {}, "rows": []}
    newer = entry("visr", "0.6.2", "1", "2026-10-27", value, default=True)
    older = entry("visr", "0.6.0", "2", "2026-10-20", value)
    built = {"overall": False, "box": "", "entries": [newer, older]}
    html = site_page.builds_list(built, reasons, {"visr@0.6.2@1", "visr@0.6.0@2"})
    assert "<summary>1 other version \u00b7 1 shown</summary>" in html
    script = (ROOT / "docs/site/benchmarks/benchmarks.js").read_text()
    assert "more.open = state.open.has(id);" in script and "shown" in script


def _suite_build(name, *suites):
    found = {suite: {"avg": 100.0, "low": None, "details": {}, "rows": []} for suite in suites}
    return {"port": name, "label": name, "suites": found}


def _split(*builds):
    suites, kept, left = charts.overall_split(list(builds))
    return suites, [e["port"] for e in kept], [e["port"] for e in left]


ALL5 = ("campaign", "combat", "cutscenes", "multiplayer", "co-op")


def test_overall_on_the_mac_drops_the_build_that_shares_nothing_and_averages_campaign_and_combat():
    visr = _suite_build("visr", "multiplayer", "co-op")
    opence = _suite_build("opence", "campaign", "combat", "cutscenes", "multiplayer")
    corece = _suite_build("corece", "campaign", "combat", "cutscenes")
    chupa = _suite_build("chupa", "campaign", "combat", "cutscenes")
    og = _suite_build("og", "campaign", "combat")
    suites, kept, left = _split(visr, opence, corece, chupa, og)
    assert (suites, kept, left) == (["campaign", "combat"], ["opence", "corece", "chupa", "og"], ["visr"])
    # Once VISR has Campaign, Combat and Cutscenes, every build shares Campaign and Combat and none is dropped.
    visr = _suite_build("visr", *ALL5)
    assert _split(visr, opence, corece, chupa, og) == (["campaign", "combat"], ["visr", "opence", "corece", "chupa", "og"], [])
    assert _split(visr, opence, corece, chupa) == (["campaign", "combat", "cutscenes"], ["visr", "opence", "corece", "chupa"], [])


def test_overall_breaks_ties_by_builds_kept_then_most_suites_then_suite_order():
    # Only A has two suites, so Overall covers A's three and B is left out.
    assert _split(_suite_build("a", "campaign", "combat", "cutscenes"), _suite_build("b", "multiplayer")) == (["campaign", "combat", "cutscenes"], ["a"], ["b"])
    # Neither build has two suites: each one-suite set keeps one build, and Campaign comes first in suite order.
    assert _split(_suite_build("a", "campaign"), _suite_build("b", "combat")) == (["campaign"], ["a"], ["b"])
    # Campaign and Combat keep two builds, more than any other set of two or more suites.
    big = _suite_build("big", "campaign", "combat")
    small = _suite_build("small", "multiplayer", "co-op")
    other = _suite_build("other", "campaign", "combat", "cutscenes")
    assert _split(big, small, other) == (["campaign", "combat"], ["big", "other"], ["small"])


def test_overall_keeps_a_single_build_whole_and_does_not_drop_builds_that_cannot_share_more():
    assert _split(_suite_build("solo", "campaign", "multiplayer", "co-op")) == (["campaign", "multiplayer", "co-op"], ["solo"], [])
    assert _split(_suite_build("solo", "campaign")) == (["campaign"], ["solo"], [])
    # Three builds that all have only Campaign stay together: no build has two suites.
    assert _split(_suite_build("a", "campaign"), _suite_build("b", "campaign"), _suite_build("c", "campaign")) == (["campaign"], ["a", "b", "c"], [])
    # Vision Pro: VISR with four suites and a build with only Campaign.
    assert _split(_suite_build("visr", "campaign", "combat", "cutscenes", "multiplayer"), _suite_build("chef", "campaign")) == (
        ["campaign", "combat", "cutscenes", "multiplayer"], ["visr"], ["chef"])
    assert _split() == ([], [], [])


def test_overall_covers_two_suites_even_when_no_single_drop_adds_one():
    # Three Campaign-only builds: dropping any one of them still leaves Campaign alone shared, so a search that drops one
    # build at a time stopped there and Overall equaled Campaign. The two-suite floor holds and the three are left out.
    builds = [_suite_build("a", "campaign"), _suite_build("x", "campaign", "combat"), _suite_build("b", "campaign"),
              _suite_build("y", "campaign", "combat", "cutscenes"), _suite_build("c", "campaign")]
    assert _split(*builds) == (["campaign", "combat"], ["x", "y"], ["a", "b", "c"])


def _floor_holds(pool):
    suites = charts.overall_split(pool)[0]
    return len(suites) >= charts.OVERALL_MIN_SUITES or not any(
        sum(1 for n in charts.SUITES if e["suites"].get(n)) >= charts.OVERALL_MIN_SUITES for e in pool)


def test_overall_covers_two_suites_on_every_live_pool_where_a_build_has_two():
    rows, texts = snapshot(), charts.load_device_text()
    checked = 0
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts", rows):
        platform_rows = charts.visible_rows([row for row in rows if row["platform"] == item["query"]["platform"]], texts)
        for device in charts.devices(platform_rows, "", texts):
            built = charts.model(rows, item["query"], "overall", device["label"], texts)
            for pool in (charts._pool(built, None), [e for e in built["entries"] if e["value"] is not None]):
                assert _floor_holds(pool), (item["name"], device["label"])
                checked += 1
    assert checked


def test_overall_defaults_to_an_older_version_that_has_the_shared_suites():
    def build(port, version, *suites):
        return {"port": port, "version": version, "build": version, "date": "2026-11-01", "value": {}, "suites": dict.fromkeys(suites, True)}
    entries = [build("p", "2", "campaign"), build("p", "1", "campaign", "combat"), build("q", "1", "campaign", "combat"),
               build("r", "1", "campaign"), build("s", "1", "campaign")]
    picked = charts._default_builds(entries, True)
    assert {port: e["version"] for port, e in picked.items()} == {"p": "1", "q": "1", "r": "1", "s": "1"}
    assert charts._default_builds(entries, False)["p"]["version"] == "2"
    # A port's newest build outranks an extra suite: VISR 2 alone with three suites beats VISR 1 with four.
    entries = [build("visr", "2", "campaign", "combat", "cutscenes"), build("visr", "1", "campaign", "combat", "cutscenes", "multiplayer"),
               build("chef", "1", "campaign")]
    assert charts._default_builds(entries, True)["visr"]["version"] == "2"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_overall_matches_python_on_every_pool_of_the_live_data():
    rows, texts = snapshot(), charts.load_device_text()
    cases = []
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts", rows):
        platform_rows = charts.visible_rows([row for row in rows if row["platform"] == item["query"]["platform"]], texts)
        for device in charts.devices(platform_rows, "", texts):
            built = charts.model(rows, item["query"], "overall", device["label"], texts)
            entries = [{"port": e["port"], "version": e["version"], "build": e["build"], "date": e["date"],
                        "value": None if e["value"] is None else {}, "suites": {n: True for n in charts.SUITES if (e.get("suites") or {}).get(n)}}
                       for e in built["entries"]]
            cases.append(entries)
    done = subprocess.run(["node", "-e", _OVERALL_JS, str(ROOT)], capture_output=True, text=True, check=True, input=json.dumps(cases))
    assert len(cases) > 10 and json.loads(done.stdout)["cases"] == [_overall_python(entries) for entries in cases]


_OVERALL_JS = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const key = (e) => [e.port, e.version, e.build].join('@');
console.log(JSON.stringify({ tag: m.NOT_IN_OVERALL, cases: JSON.parse(fs.readFileSync(0, 'utf8')).map((entries) => {
  const chosen = m.defaultBuilds(entries, true);
  const pools = [entries.filter((e) => e.value !== null), entries.filter((e) => chosen.get(e.port) === e)];
  return [[...chosen.values()].map(key).sort(), pools.map((pool) => { const r = m.overallSplit(pool); return [r.suites, r.kept.map(key)]; })];
}) }));
"""


def _overall_python(entries):
    chosen = charts._default_builds(entries, True)
    pools = [[e for e in entries if e["value"] is not None], [e for e in entries if chosen.get(e["port"]) is e]]
    return [sorted(charts.entry_key(e) for e in chosen.values()),
            [[charts.overall_split(pool)[0], [charts.entry_key(e) for e in charts.overall_split(pool)[1]]] for pool in pools]]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_overall_matches_python_and_keeps_the_floor_on_random_pools():
    # Seeded random pools: 0-6 ports, 1-3 versions each, random suites, and some builds with no value.
    rng = random.Random(7)
    cases = []
    for _ in range(2000):
        entries = []
        for port in range(rng.randint(0, 6)):
            for version in range(rng.randint(1, 3)):
                odds = rng.choice([0.2, 0.5, 0.8])
                suites = [n for n in charts.SUITES if rng.random() < odds]
                entries.append({"port": f"p{port}", "version": str(version), "build": str(version), "date": f"2026-11-0{version + 1}",
                                "value": None if not suites or rng.random() < 0.1 else {}, "suites": dict.fromkeys(suites, True)})
        rng.shuffle(entries)
        cases.append(entries)
    done = subprocess.run(["node", "-e", _OVERALL_JS, str(ROOT)], capture_output=True, text=True, check=True, input=json.dumps(cases))
    found = json.loads(done.stdout)
    assert found["tag"] == charts.NOT_IN_OVERALL
    for entries, browser in zip(cases, found["cases"]):
        assert browser == _overall_python(entries), entries
        chosen = charts._default_builds(entries, True)
        for pool in ([e for e in entries if e["value"] is not None], [e for e in entries if chosen.get(e["port"]) is e]):
            assert _floor_holds(pool), entries


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_overall_split_matches_python_on_the_tie_and_mac_cases():
    cases = [[("visr", "multiplayer", "co-op"), ("opence", "campaign", "combat", "cutscenes", "multiplayer"), ("corece", "campaign", "combat", "cutscenes"),
              ("chupa", "campaign", "combat", "cutscenes"), ("og", "campaign", "combat")],
             [("a", "campaign", "combat", "cutscenes"), ("b", "multiplayer")], [("a", "campaign"), ("b", "combat")],
             [("big", "campaign", "combat"), ("small", "multiplayer", "co-op"), ("other", "campaign", "combat", "cutscenes")],
             [("solo", "campaign")], [("a", "campaign"), ("b", "campaign"), ("c", "campaign")],
             [("a", "campaign"), ("x", "campaign", "combat"), ("b", "campaign"), ("y", "campaign", "combat", "cutscenes"), ("c", "campaign")]]
    script = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const cases = JSON.parse(fs.readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map((c) => {
  const r = m.overallSplit(c.map(([port, ...suites]) => ({ port, suites: Object.fromEntries(suites.map((s) => [s, {}])) })));
  return [r.suites, r.kept.map((e) => e.port), r.left.map((e) => e.port)];
})));
"""
    done = subprocess.run(["node", "-e", script, str(ROOT)], capture_output=True, text=True, check=True, input=json.dumps(cases))
    expected = [list(_split(*[_suite_build(port, *suites) for port, *suites in case])) for case in cases]
    assert json.loads(done.stdout) == expected


def test_chart_labels_use_the_same_port_names_as_the_builds_list():
    rows = charts.load_snapshot(ROOT / "docs/benchmarks/results.csv")
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        assert "rename" not in item, item["name"]
        for suite in charts.SUITE_CHOICES:
            built = charts.model(rows, item["query"], suite)
            text = charts.source(item, built, suite)
            for e in charts._drawn(built, None):
                assert f'{e["port_name"]} {e["version"]}' in text, (item["name"], suite, e["label"])
    mac = charts.source(charts.load_specs(ROOT / "docs/benchmarks/charts")[0], charts.model(rows, charts.load_specs(ROOT / "docs/benchmarks/charts")[0]["query"], "campaign"), "campaign")
    assert "OpenCE-macOS v1.0.2" in mac and "OpenCE v1.0.2" not in mac
    assert "OpenCE-macOS v1.0.2" in (ROOT / "docs/site/benchmarks/static-mac.svg").read_text()


def primary_rows():
    """VISR 0.5.1 has Campaign and Combat, VISR 0.6.3 only Multiplayer, OpenCE-macOS Campaign and Combat, and two builds of a
    port have nothing measured."""
    combat = lambda **kw: {**box_record(**kw), "suite": "combat"}
    mp = {**box_record(version="0.6.3", build="9", date="2026-10-28"), "suite": "multiplayer"}
    gone = [record(port="opence-web", version=f"build-{n}", runs=[], status="unavailable", reason="safari-remote-automation-disabled") for n in (1, 2)]
    return csv_rows(sheet_export.rows(summary(
        box_record(), combat(), mp, box_record(port="opence-macos", version="v1.0.2", build="2"),
        combat(port="opence-macos", version="v1.0.2", build="2"), *gone)))


def primaries(built):
    return {g["port"]: (g["primary"]["version"], g["primary"]["default"], [e["version"] for e in g["others"]]) for g in charts.build_groups(built)}


def test_the_primary_is_the_newest_build_measured_for_the_selected_suite():
    rows = primary_rows()
    port_order = {**QUERY, "port_order": ["visr", "opence-macos", "opence-web"]}
    # Overall: VISR 0.6.3 shares nothing with OpenCE-macOS, so the default falls back to 0.5.1, which is drawn and ticked.
    overall = charts.model(rows, port_order, "overall")
    assert primaries(overall)["visr"] == ("0.5.1", True, ["0.6.3"])
    assert {charts.entry_key(e) for e in charts._drawn(overall, None)} == {"visr@0.5.1@7", "opence-macos@v1.0.2@2"}
    status = charts.list_status(overall, None)
    assert "visr@0.5.1@7" not in status and status["visr@0.6.3@9"]["tag"] == charts.NOT_IN_OVERALL
    html = site_page.builds_list(overall, charts.load_reasons())
    assert re.search(r'value="visr@0.5.1@7" checked', html) and re.search(r'value="visr@0.6.3@9"[^>]*>', html)
    # Multiplayer: only 0.6.3 is measured, so it leads.
    multiplayer = charts.model(rows, port_order, "multiplayer")
    assert primaries(multiplayer)["visr"] == ("0.6.3", True, ["0.5.1"])
    # Campaign: 0.6.3 has no Campaign rows, so 0.5.1 leads and 0.6.3 sits in the fold with its reason.
    campaign = charts.model(rows, port_order, "campaign")
    assert primaries(campaign)["visr"] == ("0.5.1", True, ["0.6.3"])
    assert charts.list_status(campaign, None)["visr@0.6.3@9"]["tag"] == "not measured here"
    # A port with nothing measured keeps its newest version on top, unticked, with the reason.
    assert primaries(campaign)["opence-web"] == ("build-2", False, ["build-1"])
    assert "visr@0.6.3@9" in charts.list_status(campaign, None) and "opence-web@build-2@7" in charts.list_status(campaign, None)


def test_the_default_selection_and_the_drawn_set_agree_for_every_platform_and_suite():
    rows = charts.load_snapshot(ROOT / "docs/benchmarks/results.csv")
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        for suite in charts.SUITE_CHOICES:
            built = charts.model(rows, item["query"], suite)
            status = charts.list_status(built, None)
            ticked = {charts.entry_key(e) for e in built["entries"] if e["default"] and charts.entry_key(e) not in status}
            assert ticked == {charts.entry_key(e) for e in charts._drawn(built, None)}, (item["name"], suite)
            for group in charts.build_groups(built):
                if any(e["value"] is not None for e in [group["primary"], *group["others"]]):
                    assert group["primary"]["value"] is not None, (item["name"], suite, group["port"])


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_primaries_match_python():
    rows, query = primary_rows(), {**QUERY, "port_order": ["visr", "opence-macos", "opence-web"]}
    script = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
console.log(JSON.stringify(input.suites.map((suite) => m.buildGroups(m.model(input.rows, input.query, suite, null, input.deviceText)).map((g) => [g.port, g.primary.version, g.primary.default, g.others.map((e) => e.version)]))));
"""
    suites = list(charts.SUITE_CHOICES)
    done = subprocess.run(["node", "-e", script, str(ROOT)], capture_output=True, text=True, check=True, input=json.dumps({"rows": rows, "query": query, "suites": suites,
                                                                                  "deviceText": charts.load_device_text()}))
    expected = [[[port, *values] for port, values in primaries(charts.model(rows, query, suite)).items()] for suite in suites]
    assert json.loads(done.stdout) == expected


def snapshot():
    return charts.load_snapshot(ROOT / "docs/benchmarks/results.csv")


def frozen_rows():
    """Rows for the chart-behavior tests below, frozen so that new benchmark data cannot break them: the Apple TV rows as of
    the 0.6.23 Apple TV HD data, and one row per Mac and Vision Pro host. Tests about the live data read `snapshot()`."""
    return charts.load_snapshot(ROOT / "tools/fixtures/benchmark-chart-rows.csv")


def apple_tv_rows():
    return [row for row in frozen_rows() if row["platform"] == "Apple TV"]


def test_a_platforms_devices_are_listed_by_label_with_the_default_first():
    rows = apple_tv_rows()
    assert [d["label"] for d in charts.devices(rows)] == ["Apple TV 4K", "Apple TV HD"]
    assert [d["label"] for d in charts.devices(rows, "Apple TV HD")] == ["Apple TV HD", "Apple TV 4K"]
    mac = [row for row in frozen_rows() if row["platform"] == "Mac"]
    assert {d["label"] for d in charts.devices(mac)} == {"M4 Mac mini", "M6 Mac mini"}
    # One device's hosts can differ in spelling; the label is the one that starts with the chip.
    vision = [row for row in frozen_rows() if row["platform"] == "Vision Pro"]
    assert [d["label"] for d in charts.devices(vision)] == ["M2 Vision Pro"]


def test_every_chart_spec_names_a_default_device_that_has_rows():
    rows = snapshot()
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        platform_rows = [row for row in rows if row["platform"] == item["query"]["platform"]]
        assert charts.pick_device(platform_rows, item["box"])["label"] == item["box"], item["name"]


def test_the_device_picked_decides_which_rows_a_chart_draws():
    rows = apple_tv_rows()
    query = next(s for s in charts.load_specs(ROOT / "docs/benchmarks/charts") if s["name"] == "30-apple-tv")["query"]
    k4, hd = charts.model(rows, query, "campaign", "Apple TV 4K"), charts.model(rows, query, "campaign", "Apple TV HD")
    assert (k4["box"], hd["box"]) == ("Apple TV 4K", "Apple TV HD")
    drawn = lambda built: {charts.entry_key(e): e for e in built["entries"] if e["value"] is not None}
    assert set(drawn(k4)) == {"visr@0.6.8@20261101.231341", "visr@0.6.10@20261104.114703", "visr@0.6.14@20261108.25946", "visr@0.6.19@20261117.111529", "beeman@main e3abbd1@"}
    assert drawn(k4)["visr@0.6.8@20261101.231341"]["value"]["avg"] != drawn(hd)["visr@0.6.8@20261101.231341"]["value"]["avg"]
    assert set(drawn(hd)) - set(drawn(k4))  # a build measured only on the HD
    # A build measured on both devices is named for the device shown; one measured only elsewhere, for the port and version.
    # The picker names the device, so labels carry no device suffix.
    assert drawn(k4)["visr@0.6.8@20261101.231341"]["label"] == drawn(hd)["visr@0.6.8@20261101.231341"]["label"] == "VISR 0.6.8"
    assert drawn(k4)["visr@0.6.10@20261104.114703"]["label"] == "VISR 0.6.10"
    only_hd = next(e for e in k4["entries"] if e["version"] == "0.6.3")
    assert (only_hd["label"], only_hd["reason"]) == ("VISR 0.6.3", "not measured on this device")
    # The axis ends at the budget for the device's play cap: 60 fps on the 4K (its cutscene runs hold 30), 30 fps on the HD.
    assert k4["budget_ms"] == pytest.approx(1000 / 60) and hd["budget_ms"] == pytest.approx(1000 / 30)


def test_every_devices_frame_budget_is_its_play_cap_or_the_lowest_cap_of_its_runs():
    rows = snapshot()
    texts = charts.load_device_text()
    expected = {"A10X iPad Pro": 30, "A14 iPad Air": 60, "A14 iPhone 12 Pro": 60, "A19 Pro iPhone 17 Pro": 60, "A20 Pro iPhone Duo": 60, "M1 iPad Pro": 120, "Apple TV 4K": 60, "Apple TV HD": 30, "M2 Vision Pro": 90}
    seen = set()
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts", rows):
        if not item["query"].get("budget"):
            continue
        shown = charts.devices(charts.visible_rows([row for row in rows if row["platform"] == item["query"]["platform"]], texts))
        missing = sorted(d["label"] for d in shown if d["label"] not in expected)
        assert not missing, f"add the play cap of {missing} to `expected` in this test"
        for device in shown:
            built = charts.model(rows, item["query"], "campaign", device["label"], texts)
            assert built["budget_ms"] == pytest.approx(1000 / expected[device["label"]]), device["label"]
            seen.add(device["label"])
    assert seen == set(expected), f"`expected` lists devices that no budget chart shows: {sorted(set(expected) - seen)}"


def test_the_apple_tv_4k_chart_draws_the_beeman_build_from_the_frozen_rows():
    query = next(s for s in charts.load_specs(ROOT / "docs/benchmarks/charts") if s["name"] == "30-apple-tv")["query"]
    built = charts.model(apple_tv_rows(), query, "campaign", "Apple TV 4K")
    assert [e["label"] for e in built["entries"] if e["port"] == "beeman" and e["default"] and e["value"] is not None] == ["Beeman main e3abbd1"]


def test_the_device_can_be_named_by_label_or_id_and_unknown_names_draw_nothing():
    rows = apple_tv_rows()
    query = {"platform": "Apple TV", "metrics": ["fps_avg"], "filter": {"status": "ok"}}
    by_id = charts.model(rows, query, "campaign", charts.devices(rows)[0]["id"])
    assert by_id["box"] == "Apple TV 4K"
    nowhere = charts.model(rows, query, "campaign", "Apple TV 9K")
    assert nowhere["box"] == "" and all(e["value"] is None for e in nowhere["entries"])


def test_paragraphs_name_the_device_shown_and_its_rate():
    texts = charts.load_device_text()
    paragraph = "Measured on {device} from runs presented at {pace}."
    assert charts.fill_device_text(paragraph, "Apple TV HD", texts) == "Measured on an Apple TV HD from runs presented at the frame cap of its profile, 30 fps."
    assert charts.fill_device_text(paragraph, "Apple TV 4K", texts) == (
        "Measured on an Apple TV 4K (3rd generation) from runs presented at the frame caps of its profile: 60 fps in play, 30 fps in cutscenes.")
    # No entry: the label with its article, and the display rate.
    assert charts.fill_device_text(paragraph, "M1 iPad Pro", texts) == "Measured on an iPad Pro (M1) from runs presented at the display rate."
    assert charts.fill_device_text("{device}", "M6 Mac mini", texts) == "a Mac mini M6"
    assert charts.with_article("Mac mini") == "a Mac mini" and charts.with_article("A14 iPad Air") == "an A14 iPad Air"


def test_no_chart_paragraph_hard_codes_a_device():
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        for key in ("paragraph", "primary_paragraph"):
            if key in item:
                assert "{device}" in item[key] and "Mac mini" not in item[key] and "Apple TV" not in item[key], (item["name"], key)


def test_the_site_page_opens_on_each_charts_default_device_and_carries_the_device_text():
    rows = snapshot()
    specs = charts.load_specs(ROOT / "docs/benchmarks/charts", rows)
    html = (ROOT / "docs/site/benchmarks.html").read_text(encoding="utf-8")
    assert "Measured on an Apple TV 4K (3rd generation) from runs presented at the frame caps" in html
    assert '<script type="application/json" id="chart-devices">' in html and "Apple TV HD" in html.split('id="chart-devices"')[1].split("</script>")[0]
    assert "<caption>Apple TV" not in html and "(Apple TV 4K)" not in html
    assert all(item["box"] for item in specs)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_draws_the_same_charts_as_python_for_every_device_and_suite():
    rows = snapshot()
    specs = charts.load_specs(ROOT / "docs/benchmarks/charts", rows)
    script = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const rows = m.parseCsv(fs.readFileSync(process.argv[1] + '/docs/benchmarks/results.csv', 'utf8'));
const deviceText = JSON.parse(process.argv[2]);
const reasons = JSON.parse(process.argv[3]);
const out = {};
for (const spec of JSON.parse(fs.readFileSync(0, 'utf8'))) {
  const platformRows = rows.filter((r) => r.platform === spec.query.platform);
  const visible = m.visibleRows(platformRows, deviceText);
  out[spec.slug + '/devices'] = m.devices(visible, spec.box, deviceText).map((d) => [d.id, d.label, d.name]);
  for (const device of m.devices(visible, '', deviceText)) for (const suite of m.SUITES.concat(['overall'])) {
    const built = m.model(rows, spec.query, suite, device.label, deviceText, reasons);
    out[[spec.slug, device.label, suite].join('/')] = [built.box, built.device, built.budget_ms ?? null, m.chartSource(spec, built, suite),
      built.entries.map((e) => [m.entryKey(e), e.label, e.date, e.default, e.kind, e.reason]), m.captionTable(built, null, spec.query.details, spec.query.windows),
      m.sectionParagraph(spec, built, deviceText)];
  }
}
console.log(JSON.stringify(out));
"""
    texts = charts.load_device_text()
    payload = json.dumps([{**item, "slug": site_page.slug(item)} for item in specs])
    done = subprocess.run(["node", "-e", script, str(ROOT), json.dumps(texts), json.dumps(charts.load_reasons())], input=payload, capture_output=True, text=True, check=True)
    browser = json.loads(done.stdout)
    for item in specs:
        platform_rows = charts.visible_rows([row for row in rows if row["platform"] == item["query"]["platform"]], texts)
        slug = site_page.slug(item)
        assert browser[f"{slug}/devices"] == [[d["id"], d["label"], d["name"]] for d in charts.devices(platform_rows, item["box"], texts)]
        for device in charts.devices(platform_rows, "", texts):
            for suite in charts.SUITE_CHOICES:
                built = charts.model(rows, item["query"], suite, device["label"], texts)
                assert browser[f"{slug}/{device['label']}/{suite}"] == [
                    built["box"], built["device"], built.get("budget_ms"), charts.source(item, built, suite),
                    [[charts.entry_key(e), e["label"], e["date"], e["default"], e["kind"], e["reason"]] for e in built["entries"]],
                    charts.caption_table(built, None, item["query"].get("details"), item["query"].get("windows")),
                    charts.section_paragraph(item, built, texts)], (slug, device["label"], suite)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_build_with_numbers_has_an_empty_note_in_the_table_not_not_measured():
    rows = snapshot()
    specs = [{**s, "slug": site_page.slug(s)} for s in charts.load_specs(ROOT / "docs/benchmarks/charts", rows) if s["query"]["platform"] == "Apple TV"]
    script = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const rows = m.parseCsv(fs.readFileSync(process.argv[1] + '/docs/benchmarks/results.csv', 'utf8'));
const out = {};
const specs = JSON.parse(fs.readFileSync(0, 'utf8'));
const group = m.groupByPlatform(specs)[0];
for (const device of ['Apple TV 4K', 'Apple TV HD']) {
  const state = { models: {}, selected: {}, reasons: { exact: {}, patterns: {} } };
  for (const spec of group) state.models[spec.slug] = m.model(rows, spec.query, 'campaign', device);
  const platform = group[0].query.platform;
  state.selected[platform] = m.requestedBuilds(group, state.models, new URLSearchParams());
  const shared = m.sharedRows(group, state);
  const spec = group[0];
  const table = m.captionTable(state.models[spec.slug], state.selected[platform], spec.query.details, spec.query.windows);
  out[device] = m.unionTable(group, spec, shared, table, state).rows.map((r) => [r.label, r.notes]);
}
console.log(JSON.stringify(out));
"""
    done = subprocess.run(["node", "-e", script, str(ROOT)], input=json.dumps(specs), capture_output=True, text=True, check=True)
    notes = json.loads(done.stdout)
    texts = charts.load_device_text()
    for device, table in notes.items():
        models = [charts.model(rows, spec["query"], "campaign", device, texts) for spec in specs]
        measured = {entry["label"] for built in models for entry in built["entries"] if entry["default"] and entry["value"] is not None}
        assert [label for label, _ in table] and {label for label, _ in table} == measured, device
        assert [note for _, note in table] == [""] * len(table), device


def test_merged_devices_have_no_picker_entry_and_no_builds_on_the_page():
    rows, texts = frozen_rows(), charts.load_device_text()
    phones = [row for row in rows if row["platform"] == "iPhone/iPad"]
    assert [d["label"] for d in charts.devices(charts.visible_rows(phones, texts), "M1 iPad Pro", texts)] == [
        "M1 iPad Pro", "A14 iPad Air", "A10X iPad Pro", "A14 iPhone 12 Pro", "A19 Pro iPhone 17 Pro"]
    assert {d["label"] for d in charts.devices(phones)} - {d["label"] for d in charts.devices(charts.visible_rows(phones, texts))} == {"A18 Pro iPhone 16 Pro"}
    query = {"platform": "iPhone/iPad", "metrics": ["fps_avg"], "filter": {}}
    hidden_hosts = {row["host"] for row in phones if row["machine"] == "iPhone 16 Pro"}
    for device in ("M1 iPad Pro", "A19 Pro iPhone 17 Pro"):
        built = charts.model(rows, query, "campaign", device, texts)
        assert not [e for e in built["entries"] if e["label"] in hidden_hosts]
    assert charts.pick_device(charts.visible_rows(phones, texts), "A18 Pro iPhone 16 Pro") is None


def test_no_chart_defaults_to_a_merged_device():
    rows, texts = snapshot(), charts.load_device_text()
    for item in charts.load_specs(ROOT / "docs/benchmarks/charts"):
        platform_rows = charts.visible_rows([row for row in rows if row["platform"] == item["query"]["platform"]], texts)
        assert charts.pick_device(platform_rows, item["box"]), item["name"]


def test_hidden_devices_leave_no_port_or_build_out_of_the_page_silently():
    """Lists the builds whose rows are all on merged devices, so each one is a decision. Today there are none; a new case fails
    here until it is added to the list (or its device is shown)."""
    rows, texts = snapshot(), charts.load_device_text()
    only_hidden = {}
    for platform in {row["platform"] for row in rows}:
        platform_rows = [row for row in rows if row["platform"] == platform]
        shown = {(row["port"], row["version"], row["build"]) for row in charts.visible_rows(platform_rows, texts)}
        for row in platform_rows:
            key = (row["port"], row["version"], row["build"])
            if key not in shown:
                only_hidden.setdefault((platform, *key), set()).add(row["host"])
    assert only_hidden == {}


def test_the_picker_and_paragraph_use_each_devices_plain_name():
    rows, texts = snapshot(), charts.load_device_text()
    names, catalog = {}, {}
    for platform in ("iPhone/iPad", "Mac", "Apple TV", "Vision Pro"):
        platform_rows = charts.visible_rows([row for row in rows if row["platform"] == platform], texts)
        shown = charts.devices(platform_rows, "", texts)
        names[platform] = [d["name"] for d in shown]
        # The name is devices.toml's `display` (the device's label when the catalog has none), so a new device needs no edit here.
        catalog[platform] = sorted(texts.get(d["label"], {}).get("display") or d["label"] for d in shown)
    assert names == catalog
    assert "iPhone 17 Pro (A19 Pro)" in names["iPhone/iPad"] and "Apple TV HD" in names["Apple TV"] and "M2 Vision Pro" in names["Vision Pro"]
    query = {"platform": "iPhone/iPad", "metrics": ["fps_avg"], "filter": {}}
    built = charts.model(rows, query, "campaign", "A19 Pro iPhone 17 Pro", texts)
    assert (built["box"], built["name"]) == ("A19 Pro iPhone 17 Pro", "iPhone 17 Pro (A19 Pro)")
    assert charts.chart_title({"chart": {}}, built, "campaign").endswith(", iPhone 17 Pro (A19 Pro)")
    assert charts.fill_device_text("{device}", built["box"], texts) == "an iPhone 17 Pro (A19 Pro)"
    # The name or the label picks the device alike.
    phones = [row for row in rows if row["platform"] == "iPhone/iPad"]
    assert charts.pick_device(phones, "iPhone 17 Pro (A19 Pro)", texts)["label"] == "A19 Pro iPhone 17 Pro"
    # Links hold the label, so the plain name can change without breaking them.
    assert all(charts.pick_device(phones, d["label"], texts) == d for d in charts.devices(phones, "", texts))


def test_every_published_row_with_cpu_or_gpu_time_appears_on_the_page_or_is_an_intentional_exclusion():
    """A row (status ok, with a CPU or GPU time) is drawn for its device in some view of its platform, unless it is one of two
    intentional exclusions: its drawable size was not recorded (rows from before the column, whose geometry cannot be
    matched), or its build lacks other windows of the suite, which a suite bar needs for every port."""
    rows, texts = snapshot(), charts.load_device_text()
    specs = charts.load_specs(ROOT / "docs/benchmarks/charts", rows)
    missed = []
    for platform in sorted({row["platform"] for row in rows}):
        visible = charts.visible_rows([row for row in rows if row["platform"] == platform], texts)
        for device in charts.devices(visible, "", texts):
            for row in visible:
                if charts.device_id(row) != device["id"] or row["status"] != "ok" or not (row["gpu_p50_ms"] or row["cpu_p50_ms"]):
                    continue
                drawn = any(any(entry["value"] and any(r is row for r in entry["value"]["rows"]) for entry in
                                charts.model(rows, spec["query"], row["suite"], device["label"], texts)["entries"])
                            for spec in specs if spec["query"]["platform"] == platform)
                if drawn:
                    continue
                build = [r for r in visible if charts.device_id(r) == device["id"] and (r["port"], r["version"], r["build"]) == (row["port"], row["version"], row["build"])
                         and r["suite"] == row["suite"] and r["status"] == "ok"]
                required = next((s["query"].get("suite_windows", {}).get(row["suite"], []) for s in specs if s["query"]["platform"] == platform), [])
                no_drawable = row["drawable"] == ""
                lacks_windows = bool(set(required) - {r["window"] for r in build})
                if not (no_drawable or lacks_windows):
                    missed.append((platform, device["label"], row["label"], row["suite"], row["window"]))
    assert missed == []


def test_a_port_measured_uncapped_on_a_faster_display_draws_like_any_other_in_the_cpu_and_gpu_view():
    rows, texts = snapshot(), charts.load_device_text()
    specs = {s["name"]: s for s in charts.load_specs(ROOT / "docs/benchmarks/charts", rows)}
    built = charts.model(rows, specs["1-mac"]["query"], "campaign", "M4 Mac mini", texts)
    entry = next(e for e in built["entries"] if e["port"] == "openh1" and e["build"] == "1463")
    assert "fallback" not in entry["value"]
    assert entry["value"]["avg"] == pytest.approx(3.05, abs=0.01) and entry["value"]["low"] == pytest.approx(7.91, abs=0.01)
    assert '"OpenH1 build-1662"' in charts.source(specs["1-mac"], built, "campaign")  # the chart draws a port's newest build
    assert {row["display_hz"] for row in entry["value"]["rows"]} == {"240"}
    assert specs["1-mac"]["paragraph"].endswith("The FPS view shows average fps.") and "1% low" not in specs["1-mac"]["paragraph"]
    # Its uncapped rows also draw in the frame-rate view, with an average and no 1% low (it reports per-second counts only).
    fps = charts.model(rows, specs["2-mac-fps"]["query"], "campaign", "M4 Mac mini", texts)
    value = next(e for e in fps["entries"] if e["port"] == "openh1" and e["build"] == "1463")["value"]
    assert value["avg"] == pytest.approx(152.1, abs=0.1) and value["low"] is None
    # A later build carries its own Instruments pass: it draws in both views with its own numbers.
    newer = next(e for e in built["entries"] if e["port"] == "openh1" and e["build"] == "1662")
    assert newer["value"]["avg"] == pytest.approx(3.02, abs=0.01) and newer["value"]["low"] == pytest.approx(6.21, abs=0.01)
    newer_fps = next(e for e in fps["entries"] if e["port"] == "openh1" and e["build"] == "1662")["value"]
    assert newer_fps["avg"] == pytest.approx(163.15, abs=0.1) and newer_fps["low"] is None


def test_a_build_measured_on_another_device_is_not_run_here_not_blamed_on_that_devices_unavailable_note():
    # Drop the M6 rows of the newest Chupathingy release so the build is measured on the M4 only.
    rows = [row for row in snapshot() if not (row["port"] == "chupathingy" and row["version"] == "v0.9.0" and row["host"] == "M6 Mac mini")]
    query = next(s for s in charts.load_specs(ROOT / "docs/benchmarks/charts") if s["name"] == "2-mac-fps")["query"]
    m6 = charts.model(rows, query, "co-op", "M6 Mac mini")
    m4 = charts.model(rows, query, "co-op", "M4 Mac mini")
    newest = lambda built: next(e for e in built["entries"] if e["port"] == "chupathingy" and e["version"] == "v0.9.0")
    assert newest(m6)["reason"] == "not measured on this device"
    # Where the newest release was measured, it is the drawn build and the older ones sit behind it.
    assert newest(m4)["default"] is True


# A page without a browser: enough of the DOM for `drawList`, whose checkboxes the tests read and click.
SHARED_PAGE = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const rows = m.parseCsv(fs.readFileSync(process.argv[1] + '/docs/benchmarks/results.csv', 'utf8'));
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const node = (tag) => ({ tag, children: [], attributes: {}, listeners: {},
  setAttribute(name, value) { this.attributes[name] = value; }, append(...items) { this.children.push(...items); },
  replaceChildren(...items) { this.children = items; }, addEventListener(name, listener) { this.listeners[name] = listener; } });
global.document = { createElement: node };
const inputs = (item) => (item.children || []).flatMap((child) => (child.tag === 'input' ? [child] : inputs(child)));
const groups = m.groupByPlatform(input.specs);
function open(group, suite, device, hash = '') {
  const state = { suite, models: {}, selected: {}, shots: null, open: new Set(), reasons: input.reasons, refresh() {} };
  for (const spec of group) state.models[spec.slug] = m.model(rows, spec.query, suite, device, input.deviceText);
  state.selected[group[0].query.platform] = m.requestedBuilds(group, state.models, new URLSearchParams(hash));
  return state;
}
function listed(spec, state) {
  const list = node('fieldset');
  m.drawList(list, spec, state.models[spec.slug], state);
  return inputs(list);
}
const bands = (group, state) => Object.fromEntries(group.map((spec) => [spec.slug, m.sharedRows(group, state)[spec.slug].map((e) => [m.entryKey(e), e.placeholder || null])]));
const ticked = (group, state) => Object.fromEntries(group.map((spec) => [spec.slug, listed(spec, state).filter((i) => i.checked && !i.disabled).map((i) => i.attributes.value)]));
"""


def shared_page(script):
    specs = [{**s, "slug": site_page.slug(s)} for s in charts.load_specs(ROOT / "docs/benchmarks/charts", snapshot())]
    done = subprocess.run(["node", "-e", SHARED_PAGE + script, str(ROOT)], capture_output=True, text=True, check=True,
                          input=json.dumps({"specs": specs, "deviceText": charts.load_device_text(), "reasons": charts.load_reasons()}))
    return json.loads(done.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_no_drawn_build_is_unticked_or_called_not_measured_where_it_has_a_value():
    """Every platform, device and suite, as the page opens, with every build ticked and with only the first chart's builds ticked."""
    views = shared_page("""
const out = [];
for (const group of groups) {
  const visible = m.visibleRows(rows.filter((r) => r.platform === group[0].query.platform), input.deviceText);
  for (const device of m.devices(visible, '', input.deviceText)) for (const suite of m.SUITES.concat(['overall'])) {
    const state = open(group, suite, device.label), platform = group[0].query.platform;
    const defaults = [...state.selected[platform]].sort();
    const every = state.models[group[0].slug].entries.map(m.entryKey);
    for (const [name, keys] of [['default', defaults], ['every', every], ['first', state.models[group[0].slug].entries.filter((e) => e.default).map(m.entryKey)]]) {
      state.selected[platform] = new Set(keys);
      out.push({ view: [platform, device.label, suite, name], defaults, bands: bands(group, state), ticked: ticked(group, state),
        values: Object.fromEntries(group.map((spec) => [spec.slug, state.models[spec.slug].entries.filter((e) => e.value !== null).map(m.entryKey)])) });
    }
  }
}
console.log(JSON.stringify(out));
""")
    rows, texts = snapshot(), charts.load_device_text()
    specs = charts.load_specs(ROOT / "docs/benchmarks/charts", rows)
    assert {tuple(v["view"][:1]) for v in views} == {(s["query"]["platform"],) for s in specs}
    # Every device the pickers offer was opened, and each ticks one of VISR's builds wherever one has a value.
    assert {tuple(v["view"][:2]) for v in views} == {(platform, d["label"]) for platform in {s["query"]["platform"] for s in specs}
                                                    for d in charts.devices(charts.visible_rows([r for r in rows if r["platform"] == platform], texts))}
    visr = lambda found: {key for keys in found.values() for key in keys if key.startswith("visr@")}
    assert all(visr(v["ticked"]) for v in views if v["view"][2] != "overall" and v["view"][3] == "default" and visr(v["values"]))
    for v in views:
        platform, device, suite, name = v["view"]
        for slug, found in v["bands"].items():
            for key, says in found:
                where = (*v["view"], slug, key)
                if says == "not measured":
                    assert key not in v["values"][slug], where
                elif says == charts.NOT_IN_OVERALL:
                    assert suite == "overall" and key in v["values"][slug], where
                else:
                    assert says is None and key in v["values"][slug], where
                assert (says is None) == (key in v["ticked"][slug]), where
            # Every ticked row has its band, so a build is never ticked and left out.
            assert set(v["ticked"][slug]) <= {key for key, _ in found}, (*v["view"], slug)
        # All charts of a platform have the same bands, and the static page opens on the same builds.
        assert len({json.dumps([key for key, _ in found]) for found in v["bands"].values()}) == 1, v["view"]
        if name == "default":
            spec = next(s for s in specs if s["query"]["platform"] == platform)
            assert sorted(charts.group_defaults(spec, specs, rows, suite, device, texts)) == v["defaults"], v["view"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_tick_in_one_chart_applies_to_every_chart_of_the_platform():
    found = shared_page("""
const out = [];
for (const group of groups.filter((g) => g.length > 1)) {
  const state = open(group, 'campaign', group[0].box);
  // A build both charts have a value for.
  const both = state.models[group[0].slug].entries.filter((e) => group.every((s) => state.models[s.slug].entries.some((x) => m.entryKey(x) === m.entryKey(e) && x.value !== null))).map(m.entryKey);
  for (const key of both.slice(0, 2)) for (const spec of group) {
    const box = listed(spec, state).find((i) => i.attributes.value === key);
    const before = group.map((s) => ticked(group, state)[s.slug].includes(key));
    box.checked = !box.checked;
    box.listeners.change();
    out.push([key, before, group.map((s) => ticked(group, state)[s.slug].includes(key)), group.map((s) => bands(group, state)[s.slug].some(([k, says]) => k === key && says === null))]);
  }
}
console.log(JSON.stringify(out));
""")
    assert found
    for key, before, after, drawn in found:
        assert len(set(before)) == 1 and after == [not flag for flag in before] == drawn, key


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_link_names_one_selection_per_platform_and_older_links_name_one_per_chart():
    found = shared_page("""
const group = groups.find((g) => g[0].query.platform === 'Mac');
const keys = (hash) => [...open(group, 'campaign', 'M6 Mac mini', hash).selected.Mac].sort();
const [fps, ms] = group.map((spec) => spec.slug);
const own = (slug) => open(group, 'campaign', 'M6 Mac mini').models[slug].entries.filter((e) => e.default).map(m.entryKey);
console.log(JSON.stringify({ fpsOwn: own(fps), msOwn: own(ms), none: keys(''), platform: keys('builds.Mac=a@1@2,b@1@3'), empty: keys('builds.Mac='),
  oldOne: keys(fps + '=a@1@2'), oldBoth: keys(fps + '=a@1@2&' + ms + '=b@1@3'), oldEmpty: keys(fps + '=&' + ms + '='), newWins: keys('builds.Mac=a@1@2&' + fps + '=b@1@3') }));
""")
    assert found["none"] == sorted({*found["fpsOwn"], *found["msOwn"]})
    assert found["platform"] == ["a@1@2", "b@1@3"] and found["empty"] == []
    assert found["oldOne"] == sorted({"a@1@2", *found["msOwn"]})  # a chart the link leaves out keeps its defaults, as it did
    assert found["oldBoth"] == ["a@1@2", "b@1@3"] and found["oldEmpty"] == []
    assert found["newWins"] == ["a@1@2"]


def test_the_static_page_ticks_and_draws_the_platforms_shared_builds_in_every_chart():
    rows, reasons = snapshot(), charts.load_reasons()
    specs = charts.load_specs(ROOT / "docs/benchmarks/charts", rows)
    for item in specs:
        for suite in charts.SUITE_CHOICES:
            built = charts.model(rows, item["query"], suite, item["box"])
            selected = charts.group_defaults(item, specs, rows, suite)
            drawn = {charts.entry_key(e) for e in charts._drawn(built, selected)}
            valued = {charts.entry_key(e) for e in built["entries"] if e["value"] is not None}
            html = site_page.section(item, rows, suite, reasons, specs=specs)
            assert _listed(html)[0] == drawn, (item["name"], suite)
            assert suite == "overall" or drawn == selected & valued, (item["name"], suite)
            assert site_page.static_chart(item, rows, specs, suite)[1] == charts.source(item, built, suite, selected)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_picker_lists_no_device_without_a_result_to_draw():
    rows, texts = snapshot(), charts.load_device_text()
    specs = charts.load_specs(ROOT / "docs/benchmarks/charts", rows)
    listed = {}
    for platform in {item["query"]["platform"] for item in specs}:
        group = [item for item in specs if item["query"]["platform"] == platform]
        platform_rows = [row for row in rows if row["platform"] == platform]
        found = charts.devices(charts.visible_rows(platform_rows, texts), "", texts)
        listed[platform] = [d["label"] for d in found]
        for device in found:
            assert any(charts.source(item, charts.model(rows, item["query"], suite, device["label"], texts), suite)
                       for item in group for suite in charts.SUITES), (platform, device["label"])
        # A device with results only in a suite the page does not show, or one merged away, cannot be picked by a link either.
        for row in platform_rows:
            if charts.device_id(row) not in {d["id"] for d in found}:
                assert charts.pick_device(charts.visible_rows(platform_rows, texts), row["host"], texts) is None, row["host"]
    browser = shared_page("""
console.log(JSON.stringify(Object.fromEntries(groups.map((g) => [g[0].query.platform,
  m.devices(m.visibleRows(rows.filter((r) => r.platform === g[0].query.platform), input.deviceText), '', input.deviceText).map((d) => d.label)]))));
""")
    assert browser == listed


def test_a_device_is_not_listed_until_it_has_a_result_in_a_suite_the_page_shows():
    row = {"machine": "iPad", "chip": "A12", "host": "A12 iPad", "status": "ok", "suite": "visr"}
    assert charts.devices([row]) == []
    assert charts.devices([row, {**row, "suite": "combat", "status": "not_measured"}]) == []
    assert [d["label"] for d in charts.devices([row, {**row, "suite": "combat"}])] == ["A12 iPad"]


def in_app_row(**changes):
    row = {**snapshot()[0], "machine": "Apple TV HD", "chip": "A8", "suite": sheet_fetch.IN_APP_SUITE,
           "method": "VISR in-app benchmark report (Full benchmark, presented frames)",
           "notes": "VISR's own in-app benchmark reports (ABCD2345,EFGH6789; scene a10-heroic, 2 runs); median"}
    return {**row, **changes}


def test_the_page_holds_only_results_of_devices_we_control():
    """Reports from devices we do not control are profile-tuning data and never page rows. A new device of ours goes in
    `own_devices.toml`."""
    own = sheet_fetch.load_own_devices()
    for path in ("docs/benchmarks/results.csv", "docs/site/benchmarks/results.csv"):
        for row in charts.load_snapshot(ROOT / path):
            where = (path, row["label"], row["host"], row["suite"], row["window"])
            assert not sheet_fetch.is_outside_report(row, own), where
            assert charts.device_id(row) in own["devices"], where


def test_a_report_is_an_outside_one_unless_its_device_and_every_report_code_are_listed():
    own = {"devices": ["Apple TV HD|A8"], "reports": ["ABCD2345", "EFGH6789"]}
    assert not sheet_fetch.is_outside_report(in_app_row(), own)
    assert sheet_fetch.is_outside_report(in_app_row(machine="iPhone 99"), own)
    assert sheet_fetch.is_outside_report(in_app_row(), {**own, "reports": ["ABCD2345"]})  # the same model, another owner's report
    assert sheet_fetch.is_outside_report(in_app_row(notes=""), own)
    # A report is recognized by its method, its notes or its suite; a run of the harness is not a report.
    for changes in ({"suite": "campaign"}, {"method": ""}, {"method": "", "suite": "campaign"}):
        assert sheet_fetch.is_outside_report(in_app_row(**changes), {**own, "reports": []}), changes
    assert not sheet_fetch.is_outside_report(in_app_row(suite="campaign", method="harness", notes=""), {"devices": [], "reports": []})


def test_fetch_drops_outside_reports_even_if_the_sheet_still_has_them(capsys):
    rows = [row for row in snapshot_rows() if row["port"] != "opence-web"]
    text = sheet_export.to_csv(sheet_export.COLUMNS, [*rows, in_app_row(), in_app_row(suite="campaign", machine="iPhone 99")])
    cleaned = list(csv.DictReader(io.StringIO(sheet_fetch.validate(text))))
    assert len(cleaned) == len(rows) and not any(sheet_fetch.is_in_app_report(row) for row in cleaned)
    said = capsys.readouterr().err
    assert said.startswith("dropped 2 rows ") and said.count(in_app_row()["label"]) == 2 and "visr/" in said and "campaign/" in said


def test_the_shared_defaults_never_shrink_the_suites_overall_covers():
    rows, texts = snapshot(), charts.load_device_text()
    specs = charts.load_specs(ROOT / "docs/benchmarks/charts", rows)
    for item in specs:
        platform_rows = charts.visible_rows([row for row in rows if row["platform"] == item["query"]["platform"]], texts)
        for device in charts.devices(platform_rows, "", texts):
            built = charts.model(rows, item["query"], "overall", device["label"], texts)
            shared = charts.group_defaults(item, specs, rows, "overall", device["label"], texts)
            own_suites = charts.overall_split(charts._pool(built, None))[0]
            assert len(charts.overall_split(charts._pool(built, shared))[0]) >= len(own_suites), (item["name"], device["label"])


def test_a_port_whose_every_version_overall_leaves_out_defaults_to_its_newest():
    def build(port, version, *suites):
        return {"port": port, "version": version, "build": version, "date": "2026-11-01", "value": {}, "suites": dict.fromkeys(suites, True)}
    entries = [build("a", "1", "campaign", "combat"), build("b", "1", "campaign", "combat"), build("c", "1", "co-op"), build("c", "2", "cutscenes")]
    assert charts._default_builds(entries, True)["c"]["version"] == "2"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_selection_written_to_the_link_is_the_selection_read_from_it():
    found = shared_page("""
const out = {};
for (const group of groups) {
  const platform = group[0].query.platform, states = {};
  for (const name of ['every', 'one', 'none', 'default']) {
    const all = Object.fromEntries(groups.map((g) => [g[0].query.platform, open(g, 'campaign', g[0].box)]));
    const state = { ...all[platform], models: Object.assign({}, ...Object.values(all).map((s) => s.models)), selected: Object.assign({}, ...Object.values(all).map((s) => s.selected)), views: {}, devices: {}, defaultDevices: {} };
    const every = group.flatMap((spec) => state.models[spec.slug].entries.map(m.entryKey));
    const keys = { every, one: every.slice(0, 1), none: [], default: [...state.selected[platform]] }[name];
    state.selected[platform] = new Set(keys);
    let url = '';
    global.location = { pathname: '/benchmarks.html', search: '' };
    global.history = { replaceState(a, b, text) { url = text; } };
    m.writeHash(state, groups);
    // The browser keeps the fragment as written.
    global.location.hash = url.includes('#') ? url.slice(url.indexOf('#')) : '';
    states[name] = [[...new Set(keys)].sort(), [...m.requestedBuilds(group, state.models, m.readHash())].sort(), url.includes('builds.')];
  }
  out[platform] = states;
}
console.log(JSON.stringify(out));
""")
    assert set(found) == {"Mac", "iPhone/iPad", "Apple TV", "Vision Pro"}
    for platform, states in found.items():
        for name, (chosen, read, in_link) in states.items():
            assert read == chosen, (platform, name)
            assert in_link == (name != "default" and chosen != states["default"][0]), (platform, name)


def test_a_display_that_reports_a_fraction_of_a_hertz_has_the_budget_of_its_whole_rate():
    query = {"filter": {}, "metrics": ["fps_avg"]}
    row = {"machine": "", "chip": "", "host": "Phone", "fps_avg": "59", "cap_fps": "0"}
    for reported, rate in (("59.8", 60), ("59.94", 60), ("60", 60), ("119.9", 120)):
        assert charts._budget_ms([{**row, "display_hz": reported}], query, "Phone") == 1000 / rate


def test_every_device_text_entry_names_a_device_of_the_results_or_one_of_ours():
    known = {row["host"] for row in snapshot()}
    for ident in sheet_fetch.load_own_devices()["devices"]:
        machine, _, chip = ident.partition("|")
        known |= {machine, f"{chip} {machine}"}
    assert set(charts.load_device_text()) <= known


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_python_and_the_page_summarize_the_same_numbers_to_the_same_bits_and_digits():
    rng = random.Random(20261201)
    every_x5 = [x / 20 for x in range(1, 4000, 2)]  # every x.x5 from 0.05 to 199.95, where a rounding rule shows
    tie_lists = [[v] * n for v in every_x5 + [x / 200 for x in range(1, 40000, 2)] for n in (1, 2, 3)]
    lists = tie_lists + [[99.3, 99.4, 99.35], [99.35, 99.35], [0.05, 0.15, 0.25], [16.65, 16.75], [2.5], [0.25, 0.75]]
    for _ in range(300):
        size = rng.randint(1, 8)
        lists.append([round(rng.uniform(0.5, 200), rng.choice((1, 2, 3))) for _ in range(size)])
    ties = every_x5
    script = """
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const hex = (x) => { const b = new DataView(new ArrayBuffer(8)); b.setFloat64(0, x); return b.getBigUint64(0).toString(16); };
console.log(JSON.stringify({
  mean: input.lists.map((l) => hex(m.mean(l))), geometric: input.lists.map((l) => hex(m.geometricMean(l))),
  summarize: input.columns.map((c) => input.lists.map((l) => hex(m.summarize(c, l)))),
  number: input.ties.map(m.number),
  digits: input.lists.map((l) => [m.geometricMean(l).toFixed(1), m.geometricMean(l).toFixed(2)]) }));
"""
    done = subprocess.run(["node", "-e", script, str(ROOT)], input=json.dumps({"lists": lists, "ties": ties, "columns": list(charts.DETAILS)}), capture_output=True, text=True, check=True)
    page = json.loads(done.stdout)
    bits = lambda x: format(struct.unpack(">Q", struct.pack(">d", x))[0], "x")
    assert page["mean"] == [bits(charts._mean(l)) for l in lists]
    # Means are plain float sums, so they match bit for bit on every list. A geometric mean goes through `exp` and `log`, which V8 and the
    # platform's libm compute differently: it matches bit for bit on the tie lists (the snap lands on the value itself) and by shown digits everywhere.
    n = len(tie_lists)
    assert page["geometric"][:n] == [bits(charts._geometric_mean(l)) for l in tie_lists]
    for column, column_bits in zip(charts.DETAILS, page["summarize"]):
        assert column_bits[:n] == [bits(charts._summarize(column, l)) for l in tie_lists], column
        if not charts.DETAILS[column].geometric:
            assert column_bits == [bits(charts._summarize(column, l)) for l in lists], column
    assert page["digits"] == [[charts._to_fixed(charts._geometric_mean(l), 1), charts._to_fixed(charts._geometric_mean(l), 2)] for l in lists]
    assert page["number"] == [charts._number(x) for x in ties]


def test_the_arithmetic_mean_sums_left_to_right_like_the_page():
    values = [99.3, 99.4, 99.35]
    total = 0.0
    for value in values:
        total += value
    assert charts._mean(values) == total / len(values)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_every_no_gpu_code_shows_its_sentence_in_python_and_the_browser_and_never_the_raw_tag():
    reasons = charts.load_reasons()
    rows = snapshot()
    spec = next(s for s in charts.load_specs(ROOT / "docs/benchmarks/charts", rows) if s["query"]["platform"] == "Mac")
    query = {**spec["query"], "no_gpu_notes": {}}
    target = next(r for r in rows if r["platform"] == "Mac" and r["status"] == "ok")
    key = (target["port"], target["version"], target["build"])

    def injected(code):
        return [{**r, "gpu_p50_ms": "", "gpu_p90_ms": "", "notes": f"[no-gpu: {code}]"}
                if (r["port"], r["version"], r["build"]) == key and r["status"] == "ok" else r for r in rows]

    codes = [*reasons["no_gpu"], "made-up-code"]
    script = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = {};
for (const [code, rows] of Object.entries(input.rows)) {
  const built = m.model(rows, input.query, 'overall', null, {}, input.reasons);
  out[code] = [built.entries.map((e) => e.gpu_note), JSON.stringify(built) + JSON.stringify(m.captionTable(built, null, input.query.details, input.query.windows))];
}
console.log(JSON.stringify(out));
"""
    payload = json.dumps({"query": query, "reasons": reasons, "rows": {code: injected(code) for code in codes}})
    browser = json.loads(subprocess.run(["node", "-e", script, str(ROOT)], input=payload, capture_output=True, text=True, check=True).stdout)
    for code in codes:
        built = charts.model(injected(code), query, "overall", None, {}, reasons)
        python_notes = [e["gpu_note"] for e in built["entries"]]
        assert browser[code][0] == python_notes, code
        expected = reasons["no_gpu"].get(code, "")
        assert expected in python_notes if expected else True, code
        assert "[no-gpu:" not in browser[code][1] and "[no-gpu:" not in json.dumps(built), code


def test_a_recorded_no_gpu_code_becomes_the_tag_on_a_blank_ok_row_and_passes_the_guard():
    from test_benchmark_gpu_required import violations
    reasons = charts.load_reasons()
    tagged = record(no_gpu={"a10": "not-yet-captured"})
    [row] = sheet_export.rows(summary(tagged))
    assert row["gpu_p50_ms"] == "" and row["notes"].endswith("[no-gpu: not-yet-captured]")
    assert not violations([row], {**reasons, "no_gpu_ceiling": {}})
    # A row that has GPU time never carries the tag, and an untagged blank still fails the guard.
    for item in tagged["runs"]:
        item["metrics"].update(gpu_p50_ms=3.0, gpu_p90_ms=4.0)
    [with_gpu] = sheet_export.rows(summary(tagged))
    assert with_gpu["gpu_p50_ms"] and "[no-gpu:" not in with_gpu["notes"]
    [blank] = sheet_export.rows(summary(record()))
    assert violations([blank], reasons)


def test_label_wrapping_follows_natural_boundaries():
    assert charts.wrap_label("VISR 0.6.25") == ["VISR 0.6.25"]
    assert charts.wrap_label("OpenCE-macOS v1.0.2") == ["OpenCE-macOS v1.0.2"]
    assert charts.wrap_label("Halo Content Evolved 154") == ["Halo Content Evolved", "154"]
    assert charts.wrap_label("OpenCE for Mac (bitmoda) 0.3.1") == ["OpenCE for Mac", "(bitmoda) 0.3.1"]
    assert charts.wrap_label("Chupathingy (iOS/tvOS) v0.9.2c") == ["Chupathingy", "(iOS/tvOS) v0.9.2c"]
    assert charts.wrap_label("Chupathingy (iOS/tvOS) v0.4.1 (pre-release)") == [
        "Chupathingy", "(iOS/tvOS)", "v0.4.1 (pre-release)",
    ]
    assert charts.wrap_label("Chupathingy (iOS/tvOS) release-0.9.0 d9068ec6f") == [
        "Chupathingy", "(iOS/tvOS)", "release-0.9.0 d9068ec6f",
    ]
    # A single long version or token is never split mid-token.
    unbreakable = "Extremely Long Hypothetical Benchmarked Port v9.8.7-alpha.1+build.42"
    wrapped = charts.wrap_label(unbreakable)
    assert wrapped[-1] == "v9.8.7-alpha.1+build.42" and " ".join(wrapped) == unbreakable
    assert charts.wrap_label("") == [""]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_python_and_js_wrap_fit_and_header_parity():
    labels_cases = [
        [],
        [""],
        ["VISR 0.6.25"],
        ["OpenCE for Mac (bitmoda) 0.3.1", "VISR 0.6.24"],
        ["Chupathingy (iOS/tvOS) v0.4.1 (pre-release)", "117-vision b25332ef9"],
        ["Chupathingy (iOS/tvOS) release-0.9.0 d9068ec6f"],
        ["Port [beta] 1.0", "WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW"],
        ["Very Long Example Port Name v1.2.3 (pre-release)"],
        ["Extremely Long Hypothetical Benchmarked Port v9.8.7-alpha.1+build.42"],
    ]
    fit_cases = [
        (w, labels, has_title, max_font)
        for w in (376, 520, 536)
        for labels in labels_cases
        for has_title in (True, False)
        for max_font in (10, 14)
    ]
    headers = [
        "---\nconfig: {}\n---",
        "---\nconfig:\n  xyChart:\n    width: 520\n    height: 297\n  themeVariables:\n    xyChart:\n      plotColorPalette: \"__PALETTE__\"\n---",
        "---\nconfig:\n  xyChart:\n    width: 520\n    height: 300\n    plotReservedSpacePercent: 30\n    titleFontSize: 13\n    xAxis:\n      showLabel: true\n      labelFontSize: 11\n    yAxis:\n      labelFontSize: 11\n---",
    ]
    header_cases = [
        {"header": h, "palette": ["#1fa9d4", "#ffc24d"], "horizontal": horiz, "rows": rows, "labels": labels, "has_title": has_title}
        for h in headers
        for horiz in (True, False)
        for rows in (0, 6)
        for labels in ([], ["VISR 0.6.25", "Chupathingy (iOS/tvOS) v0.4.1 (pre-release)"])
        for has_title in (True, False)
    ]
    script = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
console.log(JSON.stringify({
  wraps: input.wrapCases.map((s) => m.wrapLabel(s)),
  fits: input.fitCases.map(([w, labels, hasTitle, maxFont]) => {
    const r = m.leftAxisFit(w, labels, hasTitle, maxFont);
    return [r.width, r.labelFontSize];
  }),
  headers: input.headerCases.map((c) => m.headerText({ header: c.header, palette: c.palette, horizontal: c.horizontal }, c.palette, c.rows, c.labels, c.has_title)),
}));
"""
    wrap_cases = [s for group in labels_cases for s in group]
    done = subprocess.run(
        ["node", "-e", script, str(ROOT)],
        input=json.dumps({"wrapCases": wrap_cases, "fitCases": fit_cases, "headerCases": header_cases}),
        capture_output=True, text=True, check=True,
    )
    js = json.loads(done.stdout)
    assert js["wraps"] == [charts.wrap_label(s) for s in wrap_cases]
    assert js["fits"] == [list(charts.left_axis_fit(w, labels, ht, mf)) for w, labels, ht, mf in fit_cases]
    for case, js_header in zip(header_cases, js["headers"]):
        chart = {"header": case["header"], "palette": case["palette"], "horizontal": case["horizontal"]}
        assert js_header == charts.header_text(chart, case["rows"], case["labels"], case["has_title"]), case


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_prepare_mermaid_source_and_wrap_axis_labels_round_trip():
    script = """
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const labels = [
  'Chupathingy (iOS/tvOS) v0.4.1 (pre-release)',
  'Chupathingy (iOS/tvOS) v0.4.1 (pre-release)',
  'Port [beta] 1.0',
  'VISR 0.6.25',
];
const source = `xychart-beta horizontal\\n    x-axis "Port and version" [${labels.map((l) => `"${l}"`).join(', ')}]\\n    bar [1, 2, 3, 4]`;
const prepared = m.prepareMermaidSource(source);
const pLabels = [...prepared.match(/x-axis "[^"]*" \\[(.*)\\]$/m)[1].matchAll(/"([^"]*)"/g)].map((x) => x[1]);
function makeText(initial) {
  const attrs = { 'font-size': '14' };
  const children = [];
  return {
    getAttribute: (k) => attrs[k] ?? null,
    setAttribute: (k, v) => { attrs[k] = String(v); },
    get textContent() { return children.length ? children.map((c) => c.textContent).join('') : this._text; },
    set textContent(v) { this._text = v; children.length = 0; },
    appendChild: (c) => children.push(c),
    children,
    _text: initial,
  };
}
const textNodes = pLabels.map(makeText);
const svg = {
  ownerDocument: { createElementNS: () => makeText('') },
  querySelectorAll: (sel) => (sel === 'g.left-axis g.label text' ? textNodes : []),
};
m.wrapAxisLabels(svg, source);
console.log(JSON.stringify({
  pLabels,
  unique: new Set(pLabels).size === pLabels.length,
  rendered: textNodes.map((n) => n.children.length ? n.children.map((c) => ({ y: c.getAttribute('y'), text: c.textContent })) : n.textContent),
}));
"""
    out = json.loads(subprocess.run(["node", "-e", script, str(ROOT)], capture_output=True, text=True, check=True).stdout)
    assert out["unique"]
    assert out["rendered"][0] == [
        {"y": "-16.1", "text": "Chupathingy"},
        {"y": "0", "text": "(iOS/tvOS)"},
        {"y": "16.1", "text": "v0.4.1 (pre-release)"},
    ]
    assert out["rendered"][2] == "Port [beta] 1.0"
    assert out["rendered"][3] == "VISR 0.6.25"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_horizontal_charts_fit_their_left_axis_labels_across_devices_suites_and_widths():
    rows, texts = snapshot(), charts.load_device_text()
    specs = [{**s, "slug": site_page.slug(s)} for s in charts.load_specs(ROOT / "docs/benchmarks/charts", rows)]
    # Synthetic 47-, 68-, bracketed, and wide-glyph port labels verify the class-level fix without matching any port name.
    def long_record(port, port_name, version):
        rec = record(port=port, version=version, mode="uncapped", build="7", machine="Mac mini (M6, 24 GB)",
                     quality_preset="matched-stock", scenarios=["c10", "b30"])
        rec["runs"] = [run(n, scenario, value, 5.0, "Mac mini (M6, 24 GB)")
                       for n in (1, 2, 3) for scenario, value in (("c10", 500.0), ("b30", 600.0))]
        return rec, port_name

    long_a, name_a = long_record("long-port-a", "Very Long Example Port Name", "v1.2.3 (pre-release)")
    long_b, name_b = long_record("long-port-b", "Extremely Long Hypothetical Benchmarked Port", "v9.8.7-alpha.1+build.42")
    wide_c, name_c = long_record("wide-port-c", "WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW", "1.0")
    bracket_d, name_d = long_record("bracket-port-d", "Port [beta]", "1.0")
    names = {"long-port-a": name_a, "long-port-b": name_b, "wide-port-c": name_c, "bracket-port-d": name_d}
    synthetic_rows = [
        {**row, "port_name": names[row["port"]], "label": f"{names[row['port']]} {row['version']}", "drawable": "2560×1920"}
        for row in csv_rows(sheet_export.rows(summary(long_a, long_b, wide_c, bracket_d)))
    ]
    script = """
const fs = require('fs');
const m = require(process.argv[1] + '/docs/site/benchmarks/benchmarks.js');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
global.getComputedStyle = () => ({ paddingLeft: '0', paddingRight: '0', paddingTop: '0', paddingBottom: '0' });
const containers = [654, 524, 340].map((w) => ({ clientWidth: w, clientHeight: Math.round(w * 0.75) }));
const groups = m.groupByPlatform(input.specs);
const out = [];
for (const group of groups) {
  const platform = group[0].query.platform;
  const platformRows = m.visibleRows(input.rows.filter((r) => r.platform === platform), input.deviceText);
  for (const device of m.devices(platformRows, '', input.deviceText)) {
    for (const suite of m.SUITES.concat(['overall'])) {
      const builtBySlug = Object.fromEntries(group.map((spec) => [spec.slug, m.model(input.rows, spec.query, suite, device.label, input.deviceText)]));
      const allKeys = new Set(group.flatMap((spec) => builtBySlug[spec.slug].entries.map(m.entryKey)));
      for (const [mode, selectedBySlug] of [['default', null], ['all', allKeys]]) {
        const state = { models: builtBySlug, selected: { [platform]: selectedBySlug || new Set(group.flatMap((s) => builtBySlug[s.slug].entries.filter((e) => e.default).map(m.entryKey))) } };
        const shared = group.length > 1 ? m.sharedRows(group, state) : null;
        for (const spec of group) {
          const rows = shared ? shared[spec.slug] : null;
          const source = m.chartSource(spec, builtBySlug[spec.slug], suite, state.selected[platform], null, rows && rows.length ? rows : null);
          if (!source) continue;
          const push = (tag, text) => out.push({ tag, text, prepared: m.prepareMermaidSource(text), horizontal: true });
          push([spec.slug, device.label, suite, mode, 'static'].join('/'), source);
          for (const box of containers) push([spec.slug, device.label, suite, mode, String(box.clientWidth)].join('/'), m.fitCanvas(source, box));
        }
      }
    }
  }
}
const synthSpec = input.specs.find((s) => s.slug === 'mac-fps');
const synthBuilt = m.model(input.syntheticRows, { ...synthSpec.query, port_order: [] }, 'campaign', null, input.deviceText);
const synthSource = m.chartSource(synthSpec, synthBuilt, 'campaign');
out.push({ tag: 'synthetic/static', text: synthSource, prepared: m.prepareMermaidSource(synthSource), horizontal: true });
for (const box of containers) {
  const fitted = m.fitCanvas(synthSource, box);
  out.push({ tag: 'synthetic/' + box.clientWidth, text: fitted, prepared: m.prepareMermaidSource(fitted), horizontal: true });
}
const verticalSpec = { ...synthSpec, slug: 'vertical-test', chart: { ...synthSpec.chart, horizontal: false } };
const verticalSource = m.chartSource(verticalSpec, synthBuilt, 'campaign');
out.push({ tag: 'vertical/static', text: verticalSource, prepared: m.prepareMermaidSource(verticalSource), horizontal: false });
out.push({ tag: 'vertical/340', text: m.fitCanvas(verticalSource, containers[2]), prepared: m.prepareMermaidSource(m.fitCanvas(verticalSource, containers[2])), horizontal: false });
console.log(JSON.stringify(out));
"""
    done = subprocess.run(
        ["node", "-e", script, str(ROOT)],
        input=json.dumps({"specs": specs, "rows": rows, "syntheticRows": synthetic_rows, "deviceText": texts}),
        capture_output=True, text=True, check=True,
    )
    rendered = json.loads(done.stdout)
    assert rendered
    synth_spec = next(s for s in specs if s["slug"] == "mac-fps")
    synth_built = charts.model(synthetic_rows, {**synth_spec["query"], "port_order": []}, "campaign", None, texts)
    assert rendered[-6]["text"] == charts.source(synth_spec, synth_built, "campaign")

    def worst_case_em(s):
        return sum(0.85 if ch in "MWmw@%&+=" else 0.75 if "A" <= ch <= "Z" else 0.60 for ch in s)

    for item in rendered:
        text = item["text"]
        width = int(re.search(r"^\s*width:\s*(\d+)", text, re.M).group(1))
        for key in ("width", "height", "plotReservedSpacePercent", "titleFontSize", "xAxis", "yAxis"):
            assert len(re.findall(rf"^\s*{key}:", text, re.M)) <= 1, (item["tag"], key)
        if not item["horizontal"]:
            assert "xychart-beta horizontal" not in text and "plotReservedSpacePercent" not in text, item["tag"]
            continue
        assert "xychart-beta horizontal" in text, item["tag"]
        reserved = int(re.search(r"^\s*plotReservedSpacePercent:\s*(\d+)", text, re.M).group(1))
        assert reserved <= 40, item["tag"]
        axis = charts.X_AXIS_RE.search(item["prepared"])
        assert axis, item["tag"]
        placeholders = re.findall(r'"([^"]*)"', axis.group(2))
        assert placeholders and all(placeholders) and len(set(placeholders)) == len(placeholders), item["tag"]
        x_font_match = re.search(r"^\s*xAxis:\s*\n\s*labelFontSize:\s*(\d+)", text, re.M)
        x_font = int(x_font_match.group(1)) if x_font_match else 14
        overhead = 48 if axis.group(1) else 20
        needed = overhead + max(worst_case_em(label) for label in placeholders) * x_font
        # Independent budget: must stay strictly under Mermaid's actual 100 - plotReservedSpacePercent cutoff.
        cutoff = width * (100 - reserved) / 100
        assert needed < cutoff, (item["tag"], needed, cutoff, width, x_font)


def test_rendered_mermaid_svgs_preserve_wrapped_axis_labels():
    playwright = pytest.importorskip("playwright.sync_api")
    script = (ROOT / "docs/site/benchmarks/benchmarks.js").read_text(encoding="utf-8")
    specs = charts.load_specs(ROOT / "docs/benchmarks/charts", snapshot())
    base = next(s for s in specs if site_page.slug(s) == "mac-fps")
    labels = [
        "VISR 0.6.25",
        "Chupathingy (iOS/tvOS) v0.4.1 (pre-release)",
        "OpenCE for Mac (bitmoda) 0.3.1",
        "Port [beta] 1.0",
        "WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW",
    ]
    header = charts.header_text(base["chart"], len(labels), labels, True)
    source = "\n".join([
        header,
        "xychart-beta horizontal",
        '    title "Synthetic label wrapping check"',
        '    x-axis "Port and version" [' + ", ".join(f'"{l}"' for l in labels) + "]",
        '    y-axis "Frames per second" 0 --> 200',
        "    bar [120, 110, 100, 90, 80]",
    ])
    try:
        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.set_content("<!doctype html><body></body>")
            page.add_script_tag(url=site_page.MERMAID)
            page.add_script_tag(content=script)
            page.evaluate("mermaid.initialize(mermaidConfig(true))")
            svg = page.evaluate(
                "async (s) => finishChartSvg((await mermaid.render('test', prepareMermaidSource(s))).svg, s)",
                source,
            )
            browser.close()
    except Exception as exc:
        pytest.skip(f"Playwright Mermaid render unavailable in this environment: {exc}")
    stamped = svg.replace("<svg ", f'<svg {charts.STATIC_STAMP}="{charts.static_source_stamp(source)}" ', 1)
    assert charts.static_svg_problems(source, stamped) == []
    assert "<tspan" in svg
