"""A report that leaves the device carries text from a fixed list, never a name the system hands over.

Bug class: a system-supplied string passed straight into an uploaded report. The benchmark report's display
block held the audio port's own name, which for an AirPlay receiver is the name its owner gave it.
`host_report_text.h` holds the lists; the snapshot is written from the port's type, the report checks the
word again, and the sender checks a report an earlier build saved (`benchmark_summary_probe.m`).
"""
import re
import subprocess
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
