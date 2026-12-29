"""A tick another machine names is a signed number off the wire: its range is checked before its age is taken."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source  # noqa: E402

PROBE = """
#include <limits.h>
#include <stdio.h>
#define long int
typedef unsigned char boolean;
#define FALSE 0
#define TRUE 1
#define NONE -1
enum { REPORT_MAXIMUM_AGE_TICKS = 90 };
%s
int main(void)
{
	static struct { long host_time, now; boolean valid; } const cases[] = {
		{ 5000, 5000, TRUE }, { 4910, 5000, TRUE }, { 0, 90, TRUE }, { INT_MAX, INT_MAX, TRUE },
		{ 4909, 5000, FALSE }, { 5001, 5000, FALSE }, { INT_MAX, 5000, FALSE },
		{ NONE, 5000, FALSE }, { NONE, 10, FALSE }, { -2, 10, FALSE },
		{ INT_MIN, 0, FALSE }, { INT_MIN, 5000, FALSE }, { INT_MIN + 5000, 5000, FALSE },
	};
	int failures = 0;
	unsigned index;
	for (index = 0; index < sizeof(cases) / sizeof(cases[0]); index++)
		if (distributed_report_time_valid(cases[index].host_time, cases[index].now) != cases[index].valid)
			failures += printf("tick %%d at %%d\\n", cases[index].host_time, cases[index].now) > 0;
	return failures != 0;
}
"""


def run(tmp_path, body):
    path = tmp_path / "probe.c"
    path.write_text(PROBE % body)
    binary = cc.build([path], output=tmp_path / "probe", options=["-fwrapv"])
    return subprocess.run([str(binary)], capture_output=True, text=True)


def test_hit_report_tick(tmp_path):
    body = source.function("port/linux/game/network_damage.c", "distributed_report_time_valid")
    result = run(tmp_path, body)
    assert result.returncode == 0, result.stdout + result.stderr
    # an age taken before the range is checked wraps, and passes
    unchecked = body.replace("host_time >= 0 &&", "host_time != NONE &&")
    assert unchecked != body
    assert "tick -2147483648 at 5000" in run(tmp_path, unchecked).stdout


def test_hit_report_uses_the_check():
    body = source.function("port/linux/game/network_damage.c", "distributed_report_valid")
    assert source.calls_in_order(body, "distributed_report_time_valid(report->host_time, now)",
                                 "now - report->host_time")
