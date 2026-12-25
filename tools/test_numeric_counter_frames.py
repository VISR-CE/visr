"""A numeric shader's digit is picked without dividing by a bitmap count of zero.

Bug class: a count read from a map's tag (here the bitmaps of a numeric
shader's first map) is used as a divisor unchecked. With no bitmaps the
division faults on x86 and, on arm64, where it yields the dividend, picks a
frame the bitmap does not have. Both numeric shaders (generic and chicago)
pick their digit through `numeric_counter_digit`.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "source/rasterizer/xbox/rasterizer_xbox_transparent_geometry.c"

PROBE = r"""
#include <stdio.h>
PRODUCTION
int main(void)
{
	/* 472 on a ten-frame counter: digits 2, 7 and 4 */
	if (numeric_counter_digit(472, 10, 0) != 2 || numeric_counter_digit(472, 10, 1) != 7 ||
		numeric_counter_digit(472, 10, 2) != 4 || numeric_counter_digit(472, 10, 3) != 0)
	{
		puts("wrong digit");
		return 1;
	}
	/* a map with no bitmaps has only the first frame to ask for */
	if (numeric_counter_digit(472, 0, 0) != 0 || numeric_counter_digit(472, 0, 2) != 0 || numeric_counter_digit(472, -1, 1) != 0)
	{
		puts("frame picked from a bitmap with none");
		return 1;
	}
	puts("ok");
	return 0;
}
"""


def test_digit_of_a_counter():
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(PROBE.replace("PRODUCTION", probe_source.function(SOURCE, "numeric_counter_digit")))
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
        assert out.returncode == 0 and "ok" in out.stdout, out.stdout

