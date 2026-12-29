"""The headset's refresh period comes from one helper (`port/ios/host/host_stereo_cadence.h`): a rate written into a
frame's duration is wrong on a display that runs at another one."""
import pathlib
import re
import subprocess

import pytest

from probekit import cc

HOST = pathlib.Path(__file__).resolve().parents[1] / 'port/ios/host'
# 90 is no other display's rate, so a division by 90.0 is a period of the headset's (an integer 90
# counts frames)
NINETY = re.compile(r'/\s*90\.0*f?\b')
ALLOWED = ('#define STEREO_CADENCE_UNMEASURED_PERIOD ', '#define HOST_STEREO_CUT_SECONDS ')

PROBE = r'''
#include <assert.h>
#include <math.h>
#include "host_stereo_cadence.h"
#include "host_stereo_hud.h"
int main(void)
{
	static const double rates[] = { 90.0, 96.0, 100.0, 120.0 };
	/* a presentation time is read to about a microsecond, so an exact 120 Hz also measures under its period */
	static const double errors[] = { -1e-6, 0.0, 1e-6 };
	for (int rate = 0; rate < 4; rate++)
		for (int repeat = 0; repeat <= 2; repeat++)
			for (int error = 0; error < 3; error++) {
				struct host_stereo_cut cut = HOST_STEREO_CUT_INITIAL;
				double shortest = (repeat + 1) / rates[rate] + errors[error];
				double period = stereo_cadence_measured_period(shortest, repeat), shown = 0.0;
				float frame = (float)((repeat + 1) * stereo_cadence_period(period));

				assert(fabs(period - 1.0 / rates[rate]) < 2e-6);
				host_stereo_cut_brightness(&cut, HOST_STEREO_VIEW_UI, 0, 0, frame, 0);
				host_stereo_cut_brightness(&cut, HOST_STEREO_VIEW_FULL, 0, 0, frame, 0);
				do
					shown += (repeat + 1) / rates[rate];
				while (host_stereo_cut_brightness(&cut, HOST_STEREO_VIEW_FULL, 0, 0, frame, 0) < 1.0f);
				/* over within a frame of its length, in real time */
				assert(shown > HOST_STEREO_CUT_SECONDS - 1e-3);
				assert(shown < HOST_STEREO_CUT_SECONDS + (repeat + 1) / rates[rate] + 1e-3);
			}
	/* a load, a missed refresh or nothing measured is no display's period */
	assert(stereo_cadence_measured_period(0.25, 0) == 0.0 && stereo_cadence_measured_period(0.0, 0) == 0.0);
	assert(stereo_cadence_measured_period(1.0 / 240.0, 0) == 0.0);
	assert(stereo_cadence_period(0.0) == STEREO_CADENCE_UNMEASURED_PERIOD);
	return 0;
}
'''


def rates_written_out(text):
    return [line.strip() for line in text.splitlines()
            if NINETY.search(line) and not line.lstrip().startswith(ALLOWED)]


@pytest.mark.parametrize('path', sorted(p for p in HOST.iterdir() if p.suffix in ('.c', '.h', '.m', '.inc')),
                         ids=lambda path: path.name)
def test_no_duration_is_divided_by_90(path):
    assert rates_written_out(path.read_text()) == []


def test_the_old_lines_are_found():
    assert rates_written_out('float frame_seconds = (float)(repeat + 1) / 90.0f;')
    assert rates_written_out('x = period > 0.0 ? period : 1.0 / 90.0;')


def test_a_cut_lasts_as_long_at_every_rate(tmp_path):
    probe = tmp_path / 'refresh_period.c'
    probe.write_text(PROBE)
    program = cc.build([probe, HOST / 'host_stereo_hud.c'], output=tmp_path / 'refresh_period',
                       includes=[HOST, HOST.parents[1] / 'linux/src'])
    subprocess.run([str(program)], check=True)
