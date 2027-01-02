"""A camera the game says is another shot is not blended from the shot before.

Bug class: a discontinuity inferred where the game could have said so. The blended camera told a cut from motion by
the step between its two kept samples alone (3 units or 60 degrees a tick), so a script's cut to a shot close by, or a
cut on a frame that ran several ticks (the limits grow with the ticks), was blended: the view slid or swung from one
shot to the next. The callers that mean "another shot" now note it (`motion_camera_note`), and a noted pair is a cut
whatever its step.

Four checks. The camera's harness (`test_camera_carrier.py`'s, the real object record and camera functions) plays
noted and unnoted cuts and checks what the frames draw. Every function of `camera_scripting.c` that starts a shot
reaches the note or is listed with the reason it must not, so a new one cannot be added without a decision. Every
caller of a noting function that is not a script's binding is listed with what it is, because one that runs every
tick would cut the camera every tick (a co-op client following the host's camera did, through the camera point given
by value). And the real setters note what they should: a script's cut while the camera is the script's, and the
director's change to another camera with no glide.
"""
from pathlib import Path
import re
import subprocess

from probekit import cc, source as probe_source
from test_camera_carrier import run_camera

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [ROOT / "source", ROOT / "port/linux", ROOT / "port/ios"]
SCRIPTING = ROOT / "source/camera/camera_scripting.c"
OBSERVER = ROOT / "source/camera/observer.h"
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
	/* a camera moved every tick with nothing said (a co-op client's, set to the host's camera each tick through the
	camera point given by value, which notes nothing): one camera moving, every pair a blend */
	begin();
	for (tick = 0; tick < 12; tick++)
	{
		ticks_run(1);
		drawn = frame(0, 0.5f, 10.0f + 0.4f * (real)tick);
		check(tick < 1 || camera->step.draw == _motion_camera_draw_blend, "followed", "a camera moved every tick with nothing noted is cut at tick", tick);
		check(tick < 1 || fabsf(drawn->position.x - (10.0f + 0.4f * ((real)tick - 0.5f))) < 2e-4f, "followed", "it is not drawn between its two, at tick", tick);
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


# the functions of `camera_scripting.c` that start a shot and must NOT note it, each with why
UNNOTED_STARTERS = {
    "scripted_camera_set_camera_point_relative":
        "no script calls it; the editor and a co-op client following the host's camera call it every tick with no "
        "transition time, to move one camera",
}
# the functions whose call can note a camera event: the script camera's setters, their wrapper, and camera_control
NOTING = ["scripted_camera_set", "scripted_camera_set_absolute", "scripted_camera_set_animation",
          "scripted_camera_set_first_person", "scripted_camera_set_dead", "director_script_camera"]
# every caller of one of those outside a script's binding (`hs.c`): (file, function called) -> what it is and why the
# event is right there. One that runs every tick or every frame does not belong here: it would cut the camera each time
CALLERS = {
    ("source/camera/camera_scripting.c", "scripted_camera_set"): "scripted_camera_set_absolute, a script's binding's wrapper",
    ("source/camera/director.c", "director_script_camera"):
        "director_initialize_for_saved_game: once, when a saved game loads; it notes the load itself, for every player",
    ("source/main/main.c", "director_script_camera"): "the main menu's map loading: once",
    ("source/main/main.c", "scripted_camera_set"): "the main menu's map loading: once, its first shot",
    ("port/linux/game/network_coop.c", "director_script_camera"):
        "client_host_camera_set: a co-op client takes or gives back the host's camera, only when that changes",
}


def shot_starters() -> list[str]:
    """The functions of `camera_scripting.c` that start a shot: the ones that set the script camera's mode."""
    text = probe_source.read(SCRIPTING)
    names = [name for name, *_ in probe_source.definitions(text, str(SCRIPTING))
             if "camera_script_globals.mode = _camera_script_mode" in probe_source.mask(probe_source.body_in(text, name))]
    return sorted(set(names))


def test_every_function_that_starts_a_shot_notes_it_or_says_why_not():
    starters = shot_starters()
    # (the five of today: a new one is found by what it does)
    assert {"scripted_camera_set", "scripted_camera_set_camera_point_relative", "scripted_camera_set_animation",
            "scripted_camera_set_first_person", "scripted_camera_set_dead"} <= set(starters), starters
    assert set(UNNOTED_STARTERS) <= set(starters), "a listed function no longer starts a shot"
    for name in starters:
        if name in UNNOTED_STARTERS:
            assert not probe_source.reach_contains(SCRIPTING, name, "camera_script_shot(", depth=1), name
            assert not probe_source.reach_contains(SCRIPTING, name, "motion_camera_note(", depth=1), name
        else:
            probe_source.assert_reaches(SCRIPTING, name, "motion_camera_note(", depth=2)


def callers_found() -> set:
    """(file, function called) for every call of a noting function outside `hs.c`, from the game's and the port's C."""
    found = set()
    call = re.compile(r"\b(" + "|".join(NOTING) + r")\s*\(")
    for folder in SOURCES:
        for path in sorted(list(folder.rglob("*.c")) + list(folder.rglob("*.m"))):
            if path.name == "hs.c" or "third_party" in path.relative_to(ROOT).parts:
                continue
            raw = path.read_text(errors="replace")
            if not any(name in raw for name in NOTING):
                continue
            text = probe_source.mask(raw)
            for name, _, opening, end in probe_source.definitions(text, str(path)):
                for match in call.finditer(text, opening, end):
                    if match.group(1) != name:
                        found.add((str(path.relative_to(ROOT)), match.group(1)))
    return found


def test_every_caller_of_a_noting_function_outside_scripts_is_listed():
    found = callers_found()
    unlisted = found - set(CALLERS)
    assert not unlisted, (f"a caller of a function that notes a camera event is not in CALLERS: {sorted(unlisted)}. "
                          "Say what it is; if it runs every tick or frame, it must not reach the note")
    stale = set(CALLERS) - found
    assert not stale, f"CALLERS lists calls that are gone: {sorted(stale)}"


def test_the_caller_check_sees_an_unlisted_caller(tmp_path, monkeypatch):
    """Negative control: a new file that calls a noting function is found."""
    folder = tmp_path / "port/linux/game"
    folder.mkdir(parents=True)
    (folder / "new_caller.c").write_text("void every_tick(void)\n{\n\tscripted_camera_set(0, 0, -1);\n}\n")
    monkeypatch.setattr("test_camera_events.SOURCES", [tmp_path / "port/linux"])
    monkeypatch.setattr("test_camera_events.ROOT", tmp_path)
    assert callers_found() == {("port/linux/game/new_caller.c", "scripted_camera_set")}


SETTERS_PROGRAM = r"""
#include <stdio.h>
#include <string.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define TICKS_PER_SECOND 30
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define __inline static inline
#define _pi 3.14159265358979323846f
#define DEGREES_TO_RADIANS(angle) ((angle) * _pi / 180.f)
#define PIN(n, floor, ceiling) ((n) < (floor) ? (floor) : (n) > (ceiling) ? (ceiling) : (n))
typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real yaw, pitch, roll; } real_euler_angles3d;
/* @EVENTS */
static int noted_event, noted_player = -2, notes;
/* fake: records what the setters note */
void motion_camera_note(short local_player_index, int event) { noted_player = local_player_index; noted_event = event; notes++; }
/* fake: the director's and the observer's updates, which the setters run for the new shot */
static void director_update(real seconds) { (void)seconds; }
/* fake: as above */
static void observer_update(real seconds) { (void)seconds; }
/* fake: the scenario's one camera point */
struct scenario_cutscene_camera_point { real_point3d position; real_euler_angles3d orientation; real field_of_view; };
static struct scenario_cutscene_camera_point camera_point;
static struct { struct { long count; struct scenario_cutscene_camera_point *address; } cutscene_camera_points; } scenario = { { 1, &camera_point } };
/* fake: as above */
#define global_scenario_get() (&scenario)
/* fake: the one element */
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
/* fake: a camera point's facing; the probe reads none of it */
static void vectors3d_from_euler_angles3d(real_vector3d *forward, real_vector3d *up, real_euler_angles3d const *angles)
{
	(void)angles;
	memset(forward, 0, sizeof(*forward)); memset(up, 0, sizeof(*up));
	forward->i = 1.0f; up->k = 1.0f;
}
enum { _camera_script_mode_point, _camera_script_mode_animation, _camera_script_mode_first_person, _camera_script_mode_dead };
/* fake: the script error a missing unit raises; the probe names units */
#define error(...) ((void)0)
/* @GLOBALS */
static struct scripted_camera_globals camera_script_globals;
static long camera_script_ticks;
typedef void (*director_camera_update_proc)(void *camera, void *command, void *result);
/* fake: as much of the director's state as setting a camera writes */
struct director { director_camera_update_proc camera_proc; real debug_input_scale; boolean debug_controls; real camera_change_pause; };
static struct director state;
/* fake: one local player's director */
static struct director *director_get(short local_player_index) { (void)local_player_index; return &state; }
/* fake: stand for two cameras' updates, which are never called */
static void one_camera(void *camera, void *command, void *result) { (void)camera; (void)command; (void)result; }
/* fake: as above */
static void another_camera(void *camera, void *command, void *result) { (void)camera; (void)command; (void)result; }
static boolean scripted_now, *director_camera_scripted = &scripted_now;
static int cameras_initialized;
/* fake: the director's cameras made anew for the loaded game, which the probe counts */
static void director_initialize_for_new_map(void) { cameras_initialized++; }
/* fake: the script's hold on the camera put back as the save has it */
static void director_script_camera(boolean scripted) { (void)scripted; }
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
	int ticks, enabled;

	for (enabled = 0; enabled <= 1; enabled++)
	{
		scripted_camera_enable(enabled);
		/* a script's camera_set: no time to get there is a cut, and under a second's worth of ticks is no time (the
		game counts the transition in whole seconds); a second or more is a glide, and not noted. And none of it is
		noted while the camera is not the script's (no camera_control) */
		for (ticks = 0; ticks <= 90; ticks++)
		{
			notes = 0;
			scripted_camera_set(0, (word)ticks, NONE);
			check(!enabled || (notes == 1) == (camera_script_globals.timer == 0.0f), "a script's camera is noted when, and only when, it has no time to get there, at ticks", ticks);
			check(!enabled || notes == (ticks < TICKS_PER_SECOND), "under a second of ticks is a cut, at ticks", ticks);
			check(enabled || notes == 0, "a script's camera_set is noted while the camera is not the script's, at ticks", ticks);
			check(!notes || (noted_event == _motion_camera_event_script_set && noted_player == NONE), "a script's cut is every player's, as a script set", noted_event);
		}
		notes = 0;
		scripted_camera_set_first_person(7);
		check(notes == enabled && (!notes || noted_event == _motion_camera_event_script_first_person), "camera_set_first_person is noted only while the camera is the script's", notes);
		notes = 0;
		scripted_camera_set_dead(7);
		check(notes == enabled && (!notes || noted_event == _motion_camera_event_script_dead), "camera_set_dead is noted only while the camera is the script's", notes);
		/* the camera point given by value notes nothing, with the camera the script's or not: its callers move one
		camera with it every tick, with no transition time */
		notes = 0;
		for (ticks = 0; ticks < 100; ticks++)
			scripted_camera_set_camera_point_relative(&position, &forward, &up, 0.0f, 0, NONE);
		check(notes == 0 && camera_script_globals.timer == 0.0f, "the camera point given by value is noted, times", notes);
	}
	/* the director: another camera with no glide to it is that player's event; one it glides to is not, and neither
	is the same camera set again (camera_control 0 while the player has the camera) */
	notes = 0;
	state.camera_proc = one_camera;
	director_set_camera(2, another_camera, TRUE);
	check(notes == 0 && state.camera_change_pause == 1.0f && state.camera_proc == another_camera, "a camera the director glides to is noted", notes);
	director_set_camera(2, one_camera, FALSE);
	check(notes == 1 && noted_event == _motion_camera_event_director && noted_player == 2, "another camera with no glide is not noted as its player's", noted_player);
	director_set_camera(2, one_camera, FALSE);
	check(notes == 1 && state.camera_proc == one_camera, "the same camera set again is noted", notes);
	/* a saved game loaded (a checkpoint reverted to): every player's camera is the save's, though the director runs
	the same camera as before and its own setter says nothing */
	notes = 0;
	director_initialize_for_saved_game();
	check(cameras_initialized == 1 && notes == 1 && noted_event == _motion_camera_event_loaded && noted_player == NONE,
		"a loaded game is not noted as every player's event", notes);
	puts(failures ? "FAILED" : "ok");
	return failures != 0;
}
"""
SETTERS = ["camera_transition_seconds", "camera_script_coordinate", "camera_script_shot", "scripted_camera_enable", "scripted_camera_set_first_person",
           "scripted_camera_set_dead", "scripted_camera_set", "scripted_camera_set_camera_point_relative"]


def run_setters(tmp_path, mutate=None):
    scripting, director = probe_source.read(SCRIPTING), probe_source.read(DIRECTOR)
    functions = (probe_source.function(OBSERVER, "camera_map_field_of_view") + "\n" +
                 "\n".join(probe_source.function_in(scripting, name) for name in SETTERS) + "\n" +
                 probe_source.function_in(director, "director_set_camera") + "\n" +
                 probe_source.function_in(director, "director_initialize_for_saved_game"))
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
        "\tif (camera_time == 0)\n", "", "under a second of ticks is a cut"),
    "a script's shot is noted only while the camera is the script's": (
        "\tif (camera_script_globals.enabled)\n", "", "a script's camera_set is noted while the camera is not the script's"),
    "a camera the director glides to is not noted": (
        "\tif (!interpolate && director->camera_proc != camera_proc)\n", "\tif (director->camera_proc != camera_proc)\n",
        "a camera the director glides to is noted"),
    "the same camera set again is not noted": (
        "\tif (!interpolate && director->camera_proc != camera_proc)\n", "\tif (!interpolate)\n", "the same camera set again is noted"),
    "a loaded game is every camera's event": (
        "\tmotion_camera_note(NONE, _motion_camera_event_loaded);\n", "", "a loaded game is not noted as every player's event"),
    "the camera point given by value notes nothing": (
        "\tcamera_script_globals.relative_object_index = relative_object_index;\n\t/* port: no camera event here",
        "\tcamera_script_globals.relative_object_index = relative_object_index;\n\tcamera_script_shot(_motion_camera_event_script_set);\n\t/* port: no camera event here",
        "the camera point given by value is noted"),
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
