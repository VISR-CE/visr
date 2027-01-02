"""Numbers in settings, capture headers and recordings' routes are written with a period and read that way in every
region (port/linux/src/config_number_text.h), also when something in the process has called setlocale."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402

PROBE = r"""
#include <locale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "capture_settings.h"
#include "benchmark_plan.h"

#define CHECK(condition) do { if (!(condition)) { printf("line %d: %s\n", __LINE__, #condition); return 1; } } while (0)

int main(void) {
    static struct benchmark_route route;
    char text[64];
    int region;

    for (region = 0; region < 2; region++) {
        if (region) {
            if (!setlocale(LC_NUMERIC, "fr_FR.UTF-8") && !setlocale(LC_NUMERIC, "de_DE.UTF-8")) return 77;
            CHECK(strtod("7,5", NULL) == 7.5);   /* the decimal comma is in force */
        }
        capture_setting_effective(capture_setting_named("debug.hdr_ceiling"), "2.5", text, sizeof(text));
        CHECK(!strcmp(text, "2.5"));
        CHECK(benchmark_scene_from_route("map = a10\ndifficulty = normal\nlead = 1.5\nwindow = 20.25\n", "walk", &route));
        CHECK(route.scene.lead == 1.5 && route.scene.seconds == 20.25);
    }
    return 0;
}
"""


@pytest.mark.skipif(sys.platform != "darwin", reason="the native readers are compiled for Apple's C library")
def test_a_decimal_comma_changes_no_number(tmp_path):
    source, binary = tmp_path / "probe.c", tmp_path / "probe"
    source.write_text(PROBE)
    cc.build([source, ROOT / "port/runtime/benchmark_plan.c"], output=binary, apple=True, sanitize=True, options=["-O1"],
             includes=[ROOT / "port/ios/host", ROOT / "port/linux/src", ROOT / "port/runtime"])
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    if result.returncode == 77:
        pytest.skip("no locale with a decimal comma is installed")
    assert result.returncode == 0, result.stdout + result.stderr
