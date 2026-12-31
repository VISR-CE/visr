"""A report that leaves the device carries text from a fixed list, never a name the system hands over.

Bug class: a system-supplied string passed straight into an uploaded report. The benchmark report's display
block held the audio port's own name, which for an AirPlay receiver is the name its owner gave it.
`host_report_text.h` holds the lists; the snapshot is written from the port's type, the report checks the
word again, and the sender checks a report an earlier build saved (`benchmark_summary_probe.m`).
"""
import re
import subprocess
import sys
from pathlib import Path

import pytest
from probekit import cc
from probekit import source as probe_source

HOST = Path(__file__).resolve().parent.parent / "port/ios/host"
# What the system calls something a person can rename: a port, a device, a controller, a screen, an account.
SYSTEM_NAMES = re.compile(
    r"\bport_name\s*\(|\.portName\b|\.localizedName\b|\.vendorName\b|\.hostName\b|\bNSFullUserName\b|\bNSUserName\b"
    r"|UIDevice\.currentDevice\.name\b|currentDevice\s*\]\s*\.name\b|\bgethostname\s*\(")
# Every file that builds or sends a report.
REPORT_FILES = ("host_benchmark.m", "host_benchmark_send.m", "host_benchmark_snapshot.m", "host_perf_reports.m",
                "host_report_delivery.m", "host_shader_upload.m")


def code(name: str) -> str:
    return probe_source.mask(probe_source.text(HOST / name), strings=False)


@pytest.mark.parametrize("name", REPORT_FILES)
def test_no_report_file_asks_the_system_for_a_name(name):
    assert not SYSTEM_NAMES.findall(code(name))


def test_the_display_snapshot_is_only_ever_given_a_kind():
    text = code("host_external.m")
    writes = re.findall(r"snprintf\(snapshot\.name\s*,[^;]*;", text)
    assert writes and all(re.search(r',\s*"%s"\s*,\s*port_kind\(\)\s*\)', write) for write in writes), writes
    # any other write of the field is the empty string that means "no other display"
    others = re.findall(r"snapshot\.name\s*(?:\[[^]]*\]\s*)?=[^=;][^;]*;|(?:strcpy|strlcpy|memcpy)\(snapshot\.name[^;]*;", text)
    assert all(re.fullmatch(r"snapshot\.name\[0\]\s*=\s*0;", other) for other in others), others
    body = text[text.index("static const char *port_kind(void)"):]
    body = body[:body.index("\n}")]
    returns = re.findall(r"\breturn\b([^;]*);", body)
    assert returns and all(re.fullmatch(r'\s*host_report_display_kind\("[^"]+"\)', value) for value in returns), returns


def test_the_report_checks_the_kind_again():
    text = code("host_benchmark.m")
    assert "output.name" in text
    outside = re.sub(r"host_report_display_kind\([^()]*\)", "", text)
    assert "output.name" not in outside


def test_only_listed_kinds_pass(tmp_path):
    if not cc.available():
        pytest.skip("no C compiler")
    (tmp_path / "driver.c").write_text(
        '#include "host_report_text.h"\n#include <stdio.h>\n'
        'int main(int count, char **words) { for (int i = 1; i < count; i++) puts(host_report_display_kind(words[i]));'
        ' puts(host_report_display_kind(NULL)); return 0; }\n')
    cc.build([tmp_path / "driver.c"], output=tmp_path / "driver", std="c99", includes=[HOST])
    words = ["built-in", "HDMI", "AirPlay", "other", "", "hdmi", "Someone's Living Room TV", "HDMI 2"]
    result = subprocess.run([str(tmp_path / "driver"), *words], check=True, capture_output=True, text=True).stdout.split("\n")
    assert result[:9] == ["built-in", "HDMI", "AirPlay", "other", "other", "other", "other", "other", "other"]


# (setting, a value it takes); the second list is text only a person or the system writes
GOOD = [("display.renderer", "metal"), ("display.frame_rate", "60"), ("display.graphics", "enhanced"),
        ("display.resolution", "1920x1080"), ("debug.external_mode", "preferred"), ("debug.external_mode", "3840x2160"),
        ("display.scoreboard_background_color", "16, 16, 16, 150"), ("display.render_scale", "0.75"), ("debug.x", "-1")]
PRIVATE = ["Living Room", "Sam's iPad", "/private/var/mobile/x", "enhanced\nSam", "1920x1080 Sam", "sam@example.com", "10.0.0.7:2302"]


@pytest.mark.skipif(sys.platform != "darwin" or not cc.available(apple=True), reason="needs Foundation")
def test_only_a_settings_own_words_and_numbers_pass(tmp_path):
    def text(value):
        return '@"' + value.replace("\n", "\\n") + '"'
    checks = [f"assert([host_report_setting_text(@\"{name}\", {text(value)}) isEqual:{text(value)}]);" for name, value in GOOD]
    checks += [f"assert([host_report_setting_text(@\"{name}\", {text(value)}) isEqual:@\"other\"]);"
               for value in PRIVATE for name in ("display.renderer", "display.graphics", "debug.external_mode")]
    (tmp_path / "driver.m").write_text(
        '#include "host_report_text.h"\n#include <assert.h>\nint main(void) { @autoreleasepool {\n' + "\n".join(checks) +
        '\nassert([host_report_setting_text(@"display.graphics", @"") isEqual:@""]);'
        '\nNSDictionary *sent = host_report_graphics(@{@"scene": @"menu", @"values": @{@"display.graphics": @"Living Room",'
        ' @"display.renderer": @"metal", @"display.render_height": @720}});'
        '\nassert([sent isEqual:(@{@"scene": @"menu", @"values": @{@"display.graphics": @"other",'
        ' @"display.renderer": @"metal", @"display.render_height": @720}})]);\n} return 0; }\n')
    binary = tmp_path / "driver"
    cc.build([tmp_path / "driver.m"], output=binary, includes=[HOST],
             options=["-fobjc-arc", "-framework", "Foundation"])
    subprocess.run([str(binary)], check=True)


def test_the_report_checks_every_setting_it_quotes():
    text = code("host_benchmark.m")
    body = text[text.index("static NSString *configured_text("):]
    assert "return host_report_setting_text(" in body[:body.index("\n}")]
    body = text[text.index("void host_benchmark_graphics("):]
    body = body[:body.index("\n}")]
    assert body.index("snapshot = host_report_graphics(snapshot)") < body.index("graphics_first = snapshot")
    # the display mode asked for enters a report through requested_mode() alone
    assert not re.findall(r"(?:json_string\(|output_mode\": )external_modes", text)
    assert text.count("requested_mode()") == 2


def test_the_reports_notes_are_our_own_sentences():
    text = code("host_benchmark.m")
    # a sentence the sent copy does not know would be replaced, so every note is one of the header's
    notes = re.findall(r"\bcatalog_note = ([^;]*);", text)
    known = probe_source.function(HOST / "host_report_text.h", "host_report_catalog_note")
    listed = set(re.findall(r"HOST_REPORT_CATALOG_\w+", known))
    assert set(re.findall(r"HOST_REPORT_CATALOG_\w+", " ".join(notes))) == listed
    assert [note for note in notes if '"' in note] == ['@""']
    for name in ("catalog_note", "catalog_status"):
        for value in re.findall(rf"\b{name} = ([^;]*);", text):
            assert "localizedDescription" not in value and ".reason" not in value, value
    calls = []
    for path in ("source/cseries/cseries.c", "source/main/main.c"):
        calls += re.findall(r"(?<!void )benchmark_suite_multiplayer_fault\(([^;]*)\);", probe_source.text(path))
    assert calls and all(re.fullmatch(r'"[^"]*"', call) for call in calls), calls
