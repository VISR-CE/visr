"""A camera the game says is another shot is not blended from the shot before.

Bug class: a discontinuity inferred where the game could have said so. The blended camera told a cut from motion by
the step between its two kept samples alone (3 units or 60 degrees a tick), so a script's cut to a shot close by, or a
cut on a frame that ran several ticks (the limits grow with the ticks), was blended: the view slid or swung from one
shot to the next. The callers that mean "another shot" now note it (`motion_camera_note`), and a noted pair is a cut
whatever its step.

Three checks. The camera's harness (`test_camera_carrier.py`'s, the real object record and camera functions) plays
noted and unnoted cuts and checks what the frames draw. Every function of `camera_scripting.c` that starts a shot
reaches the note, so a new one cannot be added without it. And the real setters note what they should: a script's
camera with no transition time, and a director's camera with no glide.
"""
from pathlib import Path
import subprocess

from probekit import cc, source as probe_source
from test_camera_carrier import run_camera

ROOT = Path(__file__).resolve().parents[1]
SCRIPTING = ROOT / "source/camera/camera_scripting.c"
DIRECTOR = ROOT / "source/camera/director.c"
EVENTS = ROOT / "port/linux/include/motion_verdict_event.h"

DRIVER = r"""
#define SHIP 1
static int failures;
static long previous_tick;
static struct observer_result observer;

static void check(int ok, const char *test, const char *what, double value)
{
	if (!ok)
	{
		printf("FAIL %s: %s (%g)\n", test, what, value);
		failures++;
	}
}

static void begin(void)
{
	long index;

	world_detach_all();
	if (!interpolated_objects)
		interpolated_objects = calloc(MAXIMUM_INTERPOLATED_OBJECTS, sizeof(*interpolated_objects));
	for (index = 0; index < MAXIMUM_INTERPOLATED_OBJECTS; index++)
		interpolated_objects[index].object_index = NONE;
	memset(interpolated_cameras, 0, sizeof(interpolated_cameras));
	camera_kind = _director_camera_kind_scripted;
	player_unit = dead_unit = script_object = deleted_object = NONE;
	facing_posed = FALSE;
	config_revision++;
}

static void ticks_run(int count)
{
	while (count-- > 0)
		previous_tick = interpolation_tick++;
}

static void ship_tick(real x)
{
	real_matrix4x3 m;

	memset(&m, 0, sizeof(m));
	m.scale = 1.0f;
	m.forward.i = 1.0f; m.left.j = 1.0f; m.up.k = 1.0f;
	m.position.x = x;
	object_snapshot(&interpolated_objects[SHIP], SHIP, NONE, &m, 1, previous_tick, NULL, NONE, NULL);
}

/* a frame of local player PLAYER, FRACTION of the way from the last tick to the next, the observer standing at X */
static struct observer_result const *frame(short player, real fraction, real x)
{
	interpolation_rendering = TRUE;
	interpolation_frame++;
	interpolation_fraction = fraction;
	memset(&observer, 0, sizeof(observer));
	observer.position.x = x;
	observer.forward.i = 1.0f;
	observer.up.k = 1.0f;
	observer.field_of_view = 1.2f;
	return render_interpolation_blended_camera(player, &observer);
}

/* A script's camera stands at 10, and on tick 5 the script cuts to a shot STEP away (close by: under the 3 units a
tick that the step alone calls a cut), noted with EVENT or not, on a frame that ran TICKS ticks. Returns how the pair
was drawn; *drawn_at: where the frame halfway through that tick drew the camera; *after: how the next tick's pair was
drawn */
static int cut_to(real step, int event, int ticks, real *drawn_at, int *after)
{
	struct interpolated_camera const *camera = &interpolated_cameras[0];
	int tick, how;

	begin();
	for (tick = 0; tick < 5; tick++)
	{
		ticks_run(1);
		frame(0, 0.5f, 10.0f);
	}
	ticks_run(ticks);
	if (event)
		motion_camera_note(NONE, event);
	*drawn_at = frame(0, 0.5f, 10.0f + step)->position.x;
	how = camera->step.draw;
	check(!event || (noted && !strcmp(noted, "cut")), "noted cut", "the frame is not noted as a cut", 0);
	check(frame(0, 0.9f, 10.0f + step)->position.x == *drawn_at || how == _motion_camera_draw_blend, "cut", "the tick's later frames draw another camera", how);
	ticks_run(1);
	frame(0, 0.5f, 10.0f + step);
	*after = camera->step.draw;
	return how;
}

int main(void)
{
	struct interpolated_camera const *camera = &interpolated_cameras[0];
	struct observer_result const *drawn;
	real at;
	int event, ticks, after, tick;

	/* the class: a shot the game says is another one is a cut, however close and over however many ticks of one
	frame; unsaid, the same pair is a blend (which is the bug when it was a cut) */
	for (event = 1; event < NUMBER_OF_MOTION_CAMERA_EVENTS; event++)
	for (ticks = 1; ticks <= MOTION_CAMERA_MAXIMUM_TICKS; ticks++)
	{
		check(cut_to(1.0f, event, ticks, &at, &after) == _motion_camera_draw_cut_event, "noted cut", "a noted shot a unit away is not a cut, at event and ticks", (double)event * 10 + ticks);
		check(at == 11.0f, "noted cut", "a noted shot is not drawn where the observer stands, at", at);
		check(after == _motion_camera_draw_blend, "noted cut", "the note was not taken once: the tick after is no blend", after);
	}
	for (ticks = 1; ticks <= MOTION_CAMERA_MAXIMUM_TICKS; ticks++)
	{
		check(cut_to(1.0f, 0, ticks, &at, &after) == _motion_camera_draw_blend, "unnoted", "the scene shows nothing: an unsaid step of a unit is a cut, at ticks", ticks);
		check(at > 10.0f && at < 11.0f, "unnoted", "an unsaid step is not drawn between, at", at);
	}
	/* a shot far away is a cut either way, by its event when it has one */
	check(cut_to(50.0f, 0, 1, &at, &after) == _motion_camera_draw_cut_distance, "far", "an unsaid cut far away", 0);
	check(cut_to(50.0f, _motion_camera_event_script_set, 1, &at, &after) == _motion_camera_draw_cut_event, "far", "a noted cut far away", 0);

	/* an event is one local player's, or with no player named every one's */
	begin();
	for (tick = 0; tick < 4; tick++)
	{
		ticks_run(1);
		frame(0, 0.5f, 10.0f);
		frame(1, 0.5f, 20.0f);
	}
	ticks_run(1);
	motion_camera_note(1, _motion_camera_event_director);
	frame(0, 0.5f, 10.5f);
	frame(1, 0.5f, 20.5f);
	check(interpolated_cameras[0].step.draw == _motion_camera_draw_blend, "players", "one player's event cut another's camera", interpolated_cameras[0].step.draw);
	check(interpolated_cameras[1].step.draw == _motion_camera_draw_cut_event, "players", "a player's event did not cut that player's camera", interpolated_cameras[1].step.draw);
	ticks_run(1);
	motion_camera_note(NONE, _motion_camera_event_script_set);
	frame(0, 0.5f, 11.0f);
	frame(1, 0.5f, 21.0f);
	check(interpolated_cameras[0].step.draw == _motion_camera_draw_cut_event && interpolated_cameras[1].step.draw == _motion_camera_draw_cut_event,
		"players", "an event with no player named did not cut every camera", interpolated_cameras[0].step.draw);

	/* a script's next shot of the object its camera rides (camera_set_relative, a unit along it): a cut, drawn on
	the carrier as the frame draws it; and a carrier that jumped on the same tick is the carrier's cut */
	begin();
	script_object = SHIP;
	for (tick = 0; tick < 8; tick++)
	{
		real from = tick >= 5 ? 2.0f : 1.0f;
		real_matrix4x3 const *nodes;

		ticks_run(1);
		if (tick == 7)
			motion_verdict_note(SHIP, _motion_verdict_event_reset);
		ship_tick(0.4f * (real)tick + (tick == 7 ? 2.0f : 0.0f));
		if (tick == 5 || tick == 7)
			motion_camera_note(NONE, _motion_camera_event_script_set);
		drawn = frame(0, 0.5f, 0.4f * (real)tick + (tick == 7 ? 2.0f : 0.0f) + from);
		nodes = render_interpolation_object_node_matrices(SHIP);
		if (tick == 5)
		{
			check(camera->step.draw == _motion_camera_draw_cut_event, "relative", "a noted shot beside a steady carrier is not a cut", camera->step.draw);
			check(nodes && fabsf(drawn->position.x - (nodes[0].position.x + from)) < 2e-4f, "relative", "the cut camera is not on its carrier as drawn, at", drawn->position.x);
		}
		if (tick == 6)
			check(camera->step.draw == _motion_camera_draw_blend, "relative", "the tick after is no blend", camera->step.draw);
		if (tick == 7)
			check(camera->step.draw == _motion_camera_draw_cut_carrier, "relative", "a carrier's jump does not come before the camera's event", camera->step.draw);
	}

	puts(failures ? "FAILED" : "ok");
	return failures != 0;
}
"""


def test_a_noted_shot_is_a_cut(tmp_path):
    result = run_camera(tmp_path, DRIVER)
    assert result.returncode == 0 and result.stdout.endswith("ok\n"), result.stdout + result.stderr


# each rule's line broken, and the case that must then fail
MUTATIONS = {
    "the verdict is told of the event": (
        "source", "\tpair.event = event;\n", "\tpair.event = 0;\n", "noted cut: a noted shot a unit away is not a cut"),
    "the note is taken once": (
        "source", "\tcamera->note = _motion_camera_event_none;\n", "", "noted cut: the note was not taken once"),
    "an event is its player's": (
        "source", "\t\tif (local_player_index == NONE || local_player_index == index)\n", "\t\tif (local_player_index != index)\n",
        "players: one player's event cut another's camera"),
    "an event with no player named is every player's": (
        "source", "\t\tif (local_player_index == NONE || local_player_index == index)\n", "\t\tif (local_player_index == index)\n",
        "noted cut: a noted shot a unit away is not a cut"),
    "the carrier's jump comes before the camera's event": (
        "header", "\tif (pair->carrier_jumped)\n", "\tif (pair->carrier_jumped && !pair->event)\n",
        "relative: a carrier's jump does not come before the camera's event"),
}


def test_each_event_rule_has_a_case_that_fails_without_it(tmp_path, subtests):
    for name, (*mutation, expected) in MUTATIONS.items():
        with subtests.test(name):
            folder = tmp_path / str(abs(hash(name)))
            folder.mkdir()
            result = run_camera(folder, DRIVER, tuple(mutation))
            assert result.returncode != 0 and expected in result.stdout, result.stdout[:2000]


def shot_starters() -> list[str]:
    """The functions of `camera_scripting.c` that start a shot: the ones that set the script camera's mode, and the
    one that places a camera point given by value."""
    text = probe_source.read(SCRIPTING)
    names = [name for name, *_ in probe_source.definitions(text, str(SCRIPTING))
             if "camera_script_globals.mode = _camera_script_mode" in probe_source.mask(probe_source.body_in(text, name))]
    return sorted(set(names))


def test_every_function_that_starts_a_shot_notes_it():
    starters = shot_starters()
    # (the five of today: a new one is found by what it does, and must reach the note too)
    assert {"scripted_camera_set", "scripted_camera_set_camera_point_relative", "scripted_camera_set_animation",
            "scripted_camera_set_first_person", "scripted_camera_set_dead"} <= set(starters), starters
    for name in starters:
        probe_source.assert_reaches(SCRIPTING, name, "motion_camera_note(", depth=1)


SETTERS_PROGRAM = r"""
#include <stdio.h>
#include <string.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define TICKS_PER_SECOND 30
typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
/* @EVENTS */
static int noted_event, noted_player = -2, notes;
/* fake: records what the setters note */
void motion_camera_note(short local_player_index, int event) { noted_player = local_player_index; noted_event = event; notes++; }
/* fake: the director's and the observer's updates, which the setters run for the new shot */
static void director_update(real seconds) { (void)seconds; }
/* fake: as above */
static void observer_update(real seconds) { (void)seconds; }
enum { _camera_script_mode_point };
/* @GLOBALS */
static struct scripted_camera_globals camera_script_globals;
static long camera_script_ticks;
typedef void (*director_camera_update_proc)(void *camera, void *command, void *result);
/* fake: as much of the director's state as setting a camera writes */
struct director { director_camera_update_proc camera_proc; real debug_input_scale; boolean debug_controls; real camera_change_pause; };
static struct director state;
/* fake: one local player's director */
static struct director *director_get(short local_player_index) { (void)local_player_index; return &state; }
/* @FUNCTIONS */
static int failures;
static void check(int ok, const char *what, double value)
{
	if (!ok) { printf("FAIL %s (%g)\n", what, value); failures++; }
}
int main(void)
{
	real_point3d position = { 1, 2, 3 };
	real_vector3d forward = { 1, 0, 0 }, up = { 0, 0, 1 };
	int ticks;

	/* a script's camera: no time to get there is a cut, and under a second's worth of ticks is no time (the game
	counts the transition in whole seconds); a second or more is a glide, and not noted */
	for (ticks = 0; ticks <= 90; ticks++)
	{
		notes = 0;
		scripted_camera_set_camera_point_relative(&position, &forward, &up, 0.0f, (word)ticks, NONE);
		check((notes == 1) == (camera_script_globals.timer == 0.0f), "a script's camera is noted when, and only when, it has no time to get there, at ticks", ticks);
		check(notes == (ticks < TICKS_PER_SECOND), "under a second of ticks is a cut, at ticks", ticks);
		check(!notes || (noted_event == _motion_camera_event_script_set && noted_player == NONE), "a script's cut is every player's, as a script set", noted_event);
	}
	/* the director: a camera with no glide to it is that player's event; one it glides to is not */
	notes = 0;
	director_set_camera(2, NULL, TRUE);
	check(notes == 0 && state.camera_change_pause == 1.0f, "a camera the director glides to is noted", notes);
	director_set_camera(2, NULL, FALSE);
	check(notes == 1 && noted_event == _motion_camera_event_director && noted_player == 2, "a camera with no glide is not noted as its player's", noted_player);
	puts(failures ? "FAILED" : "ok");
	return failures != 0;
}
"""


def run_setters(tmp_path, mutate=None):
    scripting, director = probe_source.read(SCRIPTING), probe_source.read(DIRECTOR)
    functions = (probe_source.function_in(scripting, "scripted_camera_set_camera_point_relative") + "\n" +
                 probe_source.function_in(director, "director_set_camera"))
    if mutate:
        old, new = mutate
        assert functions.count(old) == 1, old
        functions = functions.replace(old, new)
    program = (SETTERS_PROGRAM
               .replace("/* @EVENTS */", probe_source.enumeration(EVENTS, "_motion_camera_event_none"))
               .replace("/* @GLOBALS */", probe_source.structure_in(scripting, "scripted_camera_globals"))
               .replace("/* @FUNCTIONS */", functions))
    c = tmp_path / "setters.c"
    c.write_text(program)
    binary = tmp_path / "setters"
    cc.build([c], output=binary, std="c99", extra_warnings=True)
    return subprocess.run([str(binary)], capture_output=True, text=True)


SETTER_MUTATIONS = {
    "a script's camera with time to get there is not noted": (
        "\tif ((short)transition_time / TICKS_PER_SECOND == 0)\n", "", "under a second of ticks is a cut"),
    "a camera the director glides to is not noted": ("\telse\n\t\tmotion_camera_note(", "\tmotion_camera_note(", "a camera the director glides to is noted"),
}


def test_the_setters_note_a_cut_and_not_a_glide(tmp_path, subtests):
    result = run_setters(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    for name, (old, new, expected) in SETTER_MUTATIONS.items():
        with subtests.test(name):
            folder = tmp_path / str(abs(hash(name)))
            folder.mkdir()
            result = run_setters(folder, (old, new))
            assert result.returncode != 0 and expected in result.stdout, result.stdout[:2000]
