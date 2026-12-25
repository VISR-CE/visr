"""A tracked hand does not aim behind a screen that holds the player's input.

Bug class: something of the player's in the game carrying on through a menu that holds their input (see
`test_hud_behind_menu.py`): on Vision Pro the hand kept steering the gun behind the pause menu and the settings under
it, and a network game runs on behind its menu. `hand_sample_aims` asks `ui_widgets_hold_player_input` for the action
and the drawing alike, so behind a screen the hand counts as lost: the aim holds for the grace, eases to the head, and
eases back when the screen closes. No hand was lost, so nothing is said or buzzed (`hand_loss_told`).
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import cc, source  # noqa: E402

GLUE = ROOT / 'port/linux/game/controller_aim_game.c'
TRACK = ROOT / 'port/linux/game/controller_aim.c'
PRELUDE = r'''
#include <stdio.h>
#include "controller_aim.h"
static int screen;
static int ui_widgets_hold_player_input(short local_player_index) { return local_player_index == 0 && screen; }
#define CHECK(condition, what) do { if (!(condition)) { fprintf(stderr, "%s: %s\n", what, #condition); return 1; } } while (0)
'''
MAIN = r'''
static struct controller_track track;
static struct controller_track_out out;
static struct halo_spatial_sample sample;
static int screened, said, buzzed, aimed_frames;

/* seconds of 10 ms frames as action_aim runs them: the hand tracked and held (or gone), a screen up or not */
static void run(float seconds, int hand_tracked)
{
	int frame;

	sample.reason = HALO_SPATIAL_READY;
	sample.aiming_hand = 1;
	sample.hands[1].state = hand_tracked ? HALO_SPATIAL_TRACKED : HALO_SPATIAL_NONE;
	sample.hands[1].held = hand_tracked;
	for (frame = 0; frame < (int)(seconds * 100.0f); frame++)
	{
		const struct halo_spatial_hand *hand = &sample.hands[1];
		int state = hand_sample_aims(&sample) ? hand->state : HALO_SPATIAL_NONE;
		int held = hand_sample_aims(&sample) && hand->held;

		controller_track_update(&track, state, held, 0.01f, &out);
		if (hand_loss_told(&screened, ui_widgets_hold_player_input(0), track.lost))
		{
			said += out.message != 0;
			buzzed += out.buzz != 0;
		}
		aimed_frames += !out.use_held;
	}
}

int main(void)
{
	controller_track_reset(&track);
	track.hold_seconds = CONTROLLER_LOSS_GRACE_DEFAULT;
	run(3.0f, 1);
	CHECK(!track.lost && out.blend == 1.0f && said == 0 && buzzed == 0, "the hand aims");
	/* a screen opens over a hand that goes on being tracked: from its first frame the hand's own aim is not used */
	screen = 1;
	aimed_frames = 0;
	run(0.3f, 1);
	CHECK(aimed_frames == 0 && track.lost, "behind a screen the hand still aims");
	CHECK(out.blend == 1.0f, "the aim holds for the grace");
	run(6.0f, 1);
	CHECK(aimed_frames == 0 && out.blend == 0.0f, "the head has the aim behind a long screen");
	CHECK(said == 0 && buzzed == 0, "told of a loss behind a screen");
	/* the screen closes: the hand takes the aim back, and nothing is said of that either */
	screen = 0;
	run(6.0f, 1);
	CHECK(!track.lost && out.blend == 1.0f, "the hand has the aim back");
	CHECK(said == 0 && buzzed == 0, "told of the recovery from a screen");
	/* a real loss after it is told as ever, and so is its recovery (messages come at most every five seconds) */
	run(6.0f, 0);
	CHECK(track.lost && said == 1 && buzzed == 1, "a real loss is told");
	run(3.0f, 1);
	CHECK(!track.lost && said == 2, "a real recovery is told");
	/* a hand lost before the screen opened and found behind it stays the head's until the screen closes */
	run(3.0f, 0);
	screen = 1;
	aimed_frames = 0;
	run(3.0f, 1);
	CHECK(aimed_frames == 0 && track.lost, "a hand found behind a screen aims");
	return 0;
}
'''


def _run(tmp_path, before=None, after=None):
    glue = source.function(GLUE, 'hand_sample_aims') + source.function(GLUE, 'hand_loss_told')
    if before:
        assert before in glue, before
        glue = glue.replace(before, after)
    path = tmp_path / 'probe.c'
    path.write_text(PRELUDE + glue + MAIN)
    binary = tmp_path / 'probe'
    cc.build([path, TRACK], output=binary, std='gnu99', sanitize=True, relaxed=['unused-function', 'unused-variable'],
             includes=[ROOT / 'port/linux/game'])
    return subprocess.run([str(binary)], capture_output=True, text=True)


@pytest.mark.skipif(not cc.available(), reason='A C compiler is required')
def test_a_hand_behind_a_screen_is_a_lost_hand_that_nobody_is_told_of(tmp_path):
    result = _run(tmp_path)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not cc.available(), reason='A C compiler is required')
@pytest.mark.parametrize('before, after, caught', [
    (' && !ui_widgets_hold_player_input(0)', '', 'behind a screen the hand still aims:'),
    ('*screened = 1;', ';', 'told of a loss behind a screen:'),
    ('if (!behind_screen && !lost)', 'if (!behind_screen)', 'told of the recovery from a screen:'),
])
def test_the_probe_notices_each_part_gone(tmp_path, before, after, caught):
    result = _run(tmp_path, before, after)
    assert result.returncode != 0 and caught in result.stderr, result.stderr


@pytest.mark.parametrize('function', ['action_aim', 'draw_sightline'])
def test_the_action_and_the_drawing_take_the_hand_through_the_one_gate(function):
    """A second reader of the hand that skipped the gate would steer, or draw the gun steering, behind a menu."""
    source.assert_reaches(GLUE, function, 'hand_sample_aims(', depth=0)


def test_the_gate_asks_the_one_question_and_the_telling_follows_it():
    source.assert_reaches(GLUE, 'hand_sample_aims', 'ui_widgets_hold_player_input(', depth=0)
    source.assert_reaches(GLUE, 'action_aim', 'hand_loss_told(', depth=0)
