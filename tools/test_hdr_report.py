"""HDR light sources in a performance report's graphics set (port/ios/host/hdr_report.h).

The class: a live display value in the set hashed into profileHash, so the hash, which groups reports, changes with
the screen's brightness or another app's extended-range content. While HDR is active the headroom and the limit stay
out of the set; without HDR both are 1.0.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source as probe_source  # noqa: E402


def test_the_hashed_set_holds_no_live_hdr_value():
    with tempfile.TemporaryDirectory() as directory:
        c_file, binary = Path(directory) / "report.c", Path(directory) / "report"
        c_file.write_text(r'''
#include <assert.h>
#include "hdr_report.h"
int main(void) {
    for (int active = 0; active <= 1; active++)
        for (float live = 1.0f; live <= 3.0f; live += 0.25f) {
            float headroom = live, limit = live;
            int carried = hdr_report_hashed(active, &headroom, &limit);
            /* active: not carried; not active: carried, and the same whatever the screen gives */
            assert(carried == !active);
            if (carried)
                assert(headroom == 1.0f && limit == 1.0f);
        }
    return 0;
}
''')
        cc.build([c_file], output=binary, apple=True, sanitize=True, options=["-O1"], includes=[ROOT / "port/ios/host"])
        subprocess.run([str(binary)], check=True)
    probe_source.assert_reaches(ROOT / "port/ios/host/host_perf_reports.m", "host_perf_reports_graphics", "hdr_report_hashed",
                                depth=1)
