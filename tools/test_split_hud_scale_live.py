"""Split screen's HUD size follows its setting while a game runs (the bug class: a size the knob chord steps but the HUD
read once per launch, so comparing sizes needed a relaunch each)."""
import subprocess

import pytest

from probekit import cc, source

PROGRAM = r'''
#include <math.h>
#include <stdio.h>
typedef float real;
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
static double tested_scale = 0.75;
static int players = 3;
static unsigned long changes = 1;
/* fake: the settings' change count, which a case steps */
static unsigned long config_changes(void) { return changes; }
/* fake: both sizes read the one tested value */
static double config_real(const char *name) { (void)name; return tested_scale; }
static short halo_viewed_player_count(void) { return (short)players; }
/* SOURCE */
#define CHECK(condition) do { if (!(condition)) { printf("failed: %s\n", #condition); return 1; } } while (0)
int main(void)
{
	tested_scale = 0.5; CHECK(fabs(hud_split_hud_scale() - 0.5) < 1e-6);
	/* an unchanged setting is not read again */
	tested_scale = 0.65; CHECK(fabs(hud_split_hud_scale() - 0.5) < 1e-6);
	/* a changed one is the next frame's */
	changes++; CHECK(fabs(hud_split_hud_scale() - 0.65) < 1e-6);
	CHECK(fabs(hud_split_tracker_scale() - 0.65) < 1e-6);
	/* two players' views keep a one-player HUD's size */
	players = 2; CHECK(hud_split_hud_scale() == 1.0f);
	return 0;
}
'''
NAMES = ('hud_split_small_views', 'hud_split_scale_setting', 'hud_split_hud_scale', 'hud_split_tracker_scale')


def test_the_split_hud_size_is_read_again_when_a_setting_changes(tmp_path):
    if not cc.available():
        pytest.skip('A C compiler is required for the HUD size probe')
    path = 'source/interface/hud_draw.c'
    body = '\n'.join(source.function(path, name) for name in NAMES)
    (tmp_path / 'probe.c').write_text(PROGRAM.replace('/* SOURCE */', body))
    cc.build([tmp_path / 'probe.c'], output=tmp_path / 'probe')
    result = subprocess.run([tmp_path / 'probe'], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout


def test_the_knob_chord_steps_the_split_hud_size():
    assert '"debug.split_hud_scale"' in source.region('port/linux/src/knob_cycle.h', 'knob-table')

