"""A camera goes where what it rides is drawn.

Bug class: split verdicts (as `test_motion_verdict.py`): a camera and the object the game poses it from each decided
"did it jump?" alone. The camera was judged by its step in the world, so a carrier faster than the camera's limit cut
the camera on every tick while the carrier was blended, a carrier the game relocated by less than that limit was drawn
at the latest tick under a camera still blended, and four places each worked out what the camera rides.

`camera_carrier` in `render_interpolation.c` is the one place that says what a camera rides, with a case for each
camera the director runs. The harness compiles the object section and the camera's functions with `motion_verdict.h`,
plays ticks into the real object record, and checks where the frames draw the camera against where they draw its
carrier. Two more checks fail when a camera of the director's has no case: every update procedure `director.c` hands
`director_set_camera` has a kind, and every kind has a case in `camera_carrier`.
"""
from pathlib import Path
import re
import subprocess

from probekit import cc, source as probe_source
from test_motion_verdict import PREAMBLE, object_section

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "port/linux/game"
SOURCE = GAME / "render_interpolation.c"
DIRECTOR = ROOT / "source/camera/director.c"
DIRECTOR_HEADER = ROOT / "source/camera/director.h"
CAMERA_FUNCTIONS = ["render_interpolation_fraction", "trace_yaw", "trace_camera", "camera_carrier", "camera_carrier_roots",
                    "vector_turn_about_up", "camera_facing_at", "motion_camera_note", "camera_step_alone", "camera_judge", "camera_blends",
                    "camera_previous_one_tick_back", "render_interpolation_blended_camera"]

# the game around the camera, which each driver sets
GAME_AROUND = r"""
#define _pi 3.14159265358979f
static short camera_kind;
static long player_unit = NONE, dead_unit = NONE, script_object = NONE;
static long deleted_object = NONE;
/* fake: the driver says which camera the director runs */
static short director_camera_kind(short local_player_index) { (void)local_player_index; return camera_kind; }
/* fake: the driver names the player's unit */
static long player_control_get_unit_index(short local_player_index) { (void)local_player_index; return player_unit; }
/* fake: the driver names the body the dead camera watches */
static long director_dead_camera_unit(short local_player_index) { (void)local_player_index; return dead_unit; }
/* fake: the driver names the object a script set the camera beside */
static long scripted_camera_object_relative_to(void) { return script_object; }
/* fake: the harness's objects, one of which the driver may delete */
static struct object_datum *object_try_and_get(long object_index)
{
	return object_index < 0 || object_index >= WORLD_OBJECTS || object_index == deleted_object ? NULL : &world_objects[object_index];
}
static real head_yaw;
static boolean facing_posed = TRUE;
static char const *noted;
/* fake: the head's yaw as the look has taken it, which the driver turns */
static real halo_stereo_head_yaw_taken(void) { return head_yaw; }
/* fake: whether the camera is posed from the facing, which the driver says */
static boolean camera_facing_posed(short local_player_index) { (void)local_player_index; return facing_posed; }
/* fake: records how the frame's camera was made */
static void camera_noted(real yaw, char const *source, boolean holds) { (void)yaw; (void)holds; noted = source; }
/* fake: the frames section's own, which the probe leaves out */
static double frame_lead_milliseconds, frame_lead_average_milliseconds;
/* fake: the trace is off */
static double halo_frame_trace_milliseconds(void) { return 0; }
"""

DRIVER = r"""
#define SHIP 1
#define RIDER 2
#define CRATE 3
#define FRAMES 4
static int failures;
static long previous_tick;
static struct observer_result observer;
static const real_vector3d seat = { 0.2f, 0.1f, 0.6f };

static void check(int ok, const char *test, const char *what, double value)
{
	if (!ok)
	{
		printf("FAIL %s: %s (%g)\n", test, what, value);
		failures++;
	}
}

static real_matrix4x3 placed(real x, real y, real z)
{
	real_matrix4x3 m;

	memset(&m, 0, sizeof(m));
	m.scale = 1.0f;
	m.forward.i = 1.0f; m.left.j = 1.0f; m.up.k = 1.0f;
	m.position.x = x; m.position.y = y; m.position.z = z;
	return m;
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
	camera_kind = _director_camera_kind_first_person;
	player_unit = SHIP;
	dead_unit = script_object = deleted_object = NONE;
	facing_posed = TRUE;
	config_revision++;
}

static void tick_begin(void) { previous_tick = interpolation_tick++; }

static real_matrix4x3 ship_at;

static void ship_tick(real x, real y)
{
	ship_at = placed(x, y, 5.0f);
	object_snapshot(&interpolated_objects[SHIP], SHIP, NONE, &ship_at, 1, previous_tick, NULL, NONE, NULL);
}

/* a rider in the ship's seat, half a unit along it */
static void rider_tick(void)
{
	real_matrix4x3 node = placed(ship_at.position.x + 0.5f, ship_at.position.y, ship_at.position.z + 0.3f);

	object_snapshot(&interpolated_objects[RIDER], RIDER, SHIP, &node, 1, previous_tick, &ship_at, 0, NULL);
}

/* the ship with two parts, the first ARM along it: a pose, which a tick may change */
static void ship_parts_tick(real x, real arm)
{
	real_matrix4x3 nodes[3];

	ship_at = nodes[0] = placed(x, 0.0f, 5.0f);
	nodes[1] = placed(x + arm, 0.0f, 5.2f);
	nodes[2] = placed(x + 0.3f, 0.0f, 5.1f);
	object_snapshot(&interpolated_objects[SHIP], SHIP, NONE, nodes, 3, previous_tick, NULL, NONE, NULL);
}

/* a frame FRACTION of the way from the last tick to the next, the observer standing AT: the camera it draws */
static struct observer_result const *frame(real fraction, real_point3d const *at)
{
	interpolation_rendering = TRUE;
	interpolation_frame++;
	interpolation_fraction = fraction;
	memset(&observer, 0, sizeof(observer));
	observer.position = *at;
	observer.forward.i = 1.0f;
	observer.up.k = 1.0f;
	observer.field_of_view = 1.2f;
	return render_interpolation_blended_camera(0, &observer);
}

/* where the latest tick has a camera FROM the object's root */
static real_point3d beside(long object, real_vector3d const *from)
{
	struct interpolated_object const *record = &interpolated_objects[object];
	real_point3d at = record->nodes[record->latest * record->node_capacity].position;

	at.x += from->i; at.y += from->j; at.z += from->k;
	return at;
}

/* how far the camera a frame drew is from its place FROM the object's root as that frame drew the object */
static double off_carrier(struct observer_result const *drawn, long object, real_vector3d const *from)
{
	real_matrix4x3 const *nodes = render_interpolation_object_node_matrices(object);
	real_point3d at;

	if (!nodes)
		return 1e9;
	at = nodes[0].position;
	at.x += from->i; at.y += from->j; at.z += from->k;
	return sqrt(distance_squared(&drawn->position, &at));
}

/* The ship flies SPEED a tick, gaining GAIN a tick, with the camera kept in its seat, or moving DRIFT a tick along it
(a script's camera tracking past the object); FRAMES frames a tick, except that every third frame runs two ticks when
MISSED. Returns the furthest any frame drew the camera from its place on the ship as drawn, which is the place it had a
tick before the latest and the latest's, blended; *blended: whether every pair was drawn between its two */
static real drift;

static double fly(real speed, real gain, int missed, long carrier, int *blended)
{
	struct interpolated_camera const *camera = &interpolated_cameras[0];
	double split = 0.0;
	int tick, frames = 0;

	begin();
	player_unit = carrier;
	*blended = 1;
	for (tick = 0; tick < 12; tick++)
	{
		int index;

		tick_begin();
		ship_tick(speed * (real)tick + gain * (real)(tick * tick), 0.3f * speed * (real)tick);
		if (carrier == RIDER)
		{
			if (tick == 0)
				world_attach(RIDER, SHIP);
			rider_tick();
		}
		if (missed && tick % 3 == 1)
			continue; /* (no frame between this tick and the next) */
		for (index = 0; index < FRAMES; index++)
		{
			real fraction = (real)index / (real)FRAMES;
			real_vector3d from = seat, between = seat;
			real_point3d at;
			struct observer_result const *drawn;
			double off;

			from.i += drift * (real)tick;
			between.i += drift * ((real)(tick - 1) + fraction);
			at = beside(carrier, &from);
			drawn = frame(fraction, &at);
			if (tick < 4)
				continue; /* (the first ticks have no step before them) */
			off = off_carrier(drawn, carrier, &between);
			if (off > split)
				split = off;
			if (camera->step.draw != _motion_camera_draw_blend)
				*blended = 0;
			frames++;
		}
	}
	check(frames > 0, "fly", "no frame was checked", 0);
	return split;
}

int main(void)
{
	struct interpolated_camera const *camera = &interpolated_cameras[0];
	struct observer_result const *drawn;
	real_point3d at, before;
	real speed;
	int blended, tick, kind;

	/* every camera the director runs has a case, and rides what the game poses it from */
	begin();
	player_unit = SHIP; dead_unit = RIDER; script_object = CRATE;
	for (kind = 0; kind < NUMBER_OF_DIRECTOR_CAMERA_KINDS; kind++)
	{
		struct camera_carrier carrier;

		camera_kind = (short)kind;
		carrier = camera_carrier(0);
		check(carrier.classified, "kinds", "a camera of the director's has no case in camera_carrier, kind", kind);
		check(carrier.kind == kind, "kinds", "the carrier does not name its camera, kind", kind);
		switch (kind)
		{
		case _director_camera_kind_first_person:
		case _director_camera_kind_following:
		case _director_camera_kind_orbiting:
			check(carrier.object_index == SHIP, "kinds", "a camera posed from the player's unit does not ride it, kind", kind);
			break;
		case _director_camera_kind_dead:
			check(carrier.object_index == RIDER, "kinds", "the dead camera does not ride the body it watches", carrier.object_index);
			break;
		case _director_camera_kind_scripted:
			check(carrier.object_index == CRATE, "kinds", "a script's camera does not ride the object it was set beside", carrier.object_index);
			break;
		case _director_camera_kind_flying:
		case _director_camera_kind_editor:
			check(carrier.object_index == NONE, "kinds", "a camera flown by hand rides something", carrier.object_index);
			break;
		default:
			break; /* (a new kind: classified is all this can ask of it) */
		}
	}
	for (kind = NONE; kind <= NUMBER_OF_DIRECTOR_CAMERA_KINDS; kind += NUMBER_OF_DIRECTOR_CAMERA_KINDS + 1)
	{
		camera_kind = (short)kind;
		check(!camera_carrier(0).classified && camera_carrier(0).object_index == NONE, "kinds", "a camera nobody named is classified, or rides something", kind);
	}
	camera_kind = _director_camera_kind_scripted;
	script_object = NONE;
	check(camera_carrier(0).classified && camera_carrier(0).object_index == NONE, "kinds", "a script's camera at a camera point rides something", 0);
	script_object = deleted_object = CRATE;
	check(camera_carrier(0).object_index == NONE, "kinds", "a camera rides an object that is gone", 0);
	deleted_object = NONE;
	camera_kind = _director_camera_kind_first_person;
	world_attach(SHIP, CRATE);
	check(camera_carrier(0).seated, "kinds", "a unit in a seat is not seated", 0);
	world_detach_all();
	check(!camera_carrier(0).seated, "kinds", "a unit on foot is seated", 0);

	/* the class: a camera on a carrier is drawn where the carrier is drawn, at any speed short of the carrier's own
	jump, steady or gathering speed, and over frames that ran two ticks. Above the camera's own limit of 3 units a
	tick the pair is no cut: the camera did not move from its seat */
	for (speed = 0.0f; speed < 9.1f; speed += 0.7f)
	{
		check(fly(speed, 0.0f, 0, SHIP, &blended) < 2e-4, "ride", "the camera is drawn out of its seat at speed", speed);
		check(blended, "ride", "a carrier's speed cut the camera at speed", speed);
		check(fly(speed, 0.0f, 1, SHIP, &blended) < 2e-4 && blended, "missed tick", "the camera is drawn out of its seat, or cut, at speed", speed);
	}
	check(fly(0.2f, 0.03f, 1, SHIP, &blended) < 2e-4 && blended, "missed tick", "on a carrier gathering speed the camera is drawn out of its seat", 0);
	/* ... and on a unit that rides something itself */
	check(fly(0.8f, 0.01f, 1, RIDER, &blended) < 2e-4 && blended, "seat", "the camera is drawn off the rider's head", 0);
	/* a camera that moves along its carrier, over frames that ran two ticks: its place from the carrier a tick before
	the latest is what the frames blend from, as the carrier's own snapshot is */
	drift = 0.3f;
	check(fly(0.8f, 0.01f, 1, SHIP, &blended) < 2e-4 && blended, "tracking", "a camera moving along its carrier is drawn off its place by", fly(0.8f, 0.01f, 1, SHIP, &blended));
	drift = 0.0f;

	/* the carrier is put 2 units on and the game says so: under the camera's limit, but the carrier is drawn at the
	latest tick, so the camera cuts with it and is the observer as it stands; the next ticks blend again */
	begin();
	for (tick = 0; tick < 9; tick++)
	{
		tick_begin();
		if (tick == 5)
			motion_verdict_note(SHIP, _motion_verdict_event_reset);
		ship_tick(0.4f * (real)tick + (tick >= 5 ? 2.0f : 0.0f), 0.0f);
		at = beside(SHIP, &seat);
		drawn = frame(0.5f, &at);
		if (tick == 5)
		{
			check(camera->step.draw == _motion_camera_draw_cut_carrier, "carrier jump", "a carrier put elsewhere does not cut its camera", camera->step.draw);
			check(drawn == &observer, "carrier jump", "the camera on a carrier drawn at the latest tick is not the observer as it stands", drawn->position.x);
			check(noted && !strcmp(noted, "cut"), "carrier jump", "the frame is not noted as a cut", 0);
		}
		if (tick == 4 || tick == 8)
			check(camera->step.draw == _motion_camera_draw_blend && off_carrier(drawn, SHIP, &seat) < 2e-4, "carrier jump", "the camera is not blended on its carrier at tick", tick);
	}

	/* a carrier whose pose changed on a root the guard will not carry it on (its step broke by half a unit: an
	impulse, no jump) is drawn whole at the latest tick with nothing said to have jumped. The camera's pair is still a
	blend, and the camera goes where its carrier is drawn: at the latest tick with it, a tick ahead of what is blended
	around them, never left between the ticks beside a carrier that is not there */
	begin();
	for (tick = 0; tick < 8; tick++)
	{
		struct interpolated_object *ship = &interpolated_objects[SHIP];

		tick_begin();
		ship_parts_tick(0.4f * (real)tick + (tick >= 6 ? 0.5f : 0.0f), tick >= 6 ? 3.0f : 1.5f);
		at = beside(SHIP, &seat);
		drawn = frame(0.5f, &at);
		if (tick == 5)
			check(ship->verdict.draw == _motion_verdict_draw_blend && off_carrier(drawn, SHIP, &seat) < 2e-4, "guarded pose", "the tick before is not blended, camera on carrier", ship->verdict.draw);
		if (tick == 6)
		{
			check(ship->verdict.draw == _motion_verdict_draw_latest && ship->verdict.motion == _motion_verdict_continuous,
				"guarded pose", "the scene is not a carrier drawn whole for its pose with no jump, draw", ship->verdict.draw);
			check(camera->step.draw == _motion_camera_draw_blend, "guarded pose", "a carrier drawn whole without a jump cut its camera", camera->step.draw);
			check(off_carrier(drawn, SHIP, &seat) < 2e-4, "guarded pose", "the camera is drawn off a carrier drawn whole at the latest tick by", off_carrier(drawn, SHIP, &seat));
			check(sqrt(distance_squared(&drawn->position, &at)) < 2e-4, "guarded pose", "the camera is not where the latest tick has it, by", sqrt(distance_squared(&drawn->position, &at)));
		}
	}

	/* a carrier whose record breaks (no tick snapshotted it, then one did) has nothing before it: it is not drawn
	between ticks, and the camera cuts with it though its place on the carrier never changed. The carrier stands
	still, so the snapshot left over from before the break looks like its last tick: only the broken record says
	there is nothing to draw between */
	begin();
	for (tick = 0; tick < 9; tick++)
	{
		tick_begin();
		if (tick == 5)
			continue; /* (no snapshot, and no frame) */
		ship_tick(2.0f, 0.0f);
		at = beside(SHIP, &seat);
		drawn = frame(0.5f, &at);
		if (tick == 6)
		{
			check(!interpolated_objects[SHIP].has_previous, "lost record", "the scene's carrier has a snapshot before", 0);
			check(camera->step.draw == _motion_camera_draw_cut_carrier, "lost record", "a carrier with nothing before it does not cut its camera", camera->step.draw);
			check(drawn == &observer, "lost record", "the camera is not the observer as it stands", drawn->position.x);
		}
		if (tick == 8)
			check(camera->step.draw == _motion_camera_draw_blend && off_carrier(drawn, SHIP, &seat) < 2e-4, "lost record", "two ticks on the camera is not blended on its carrier", camera->step.draw);
	}

	/* a cut made beside a steady carrier (a script's next shot of the same object) is a cut all the same, and the
	camera is drawn at its new place from the carrier as drawn: not where the latest tick has it in the world, with
	the carrier half a tick behind */
	begin();
	camera_kind = _director_camera_kind_scripted;
	script_object = SHIP;
	for (tick = 0; tick < 8; tick++)
	{
		real_vector3d shot = seat;

		if (tick >= 5)
			shot.i += 5.0f;
		tick_begin();
		ship_tick(0.4f * (real)tick, 0.0f);
		at = beside(SHIP, &shot);
		drawn = frame(0.5f, &at);
		if (tick == 5)
		{
			check(camera->step.draw == _motion_camera_draw_cut_distance, "own cut", "a steady carrier hid a cut made beside it", camera->step.draw);
			check(off_carrier(drawn, SHIP, &shot) < 2e-4, "own cut", "a cut camera is drawn off its carrier by", off_carrier(drawn, SHIP, &shot));
		}
		if (tick == 6)
			check(camera->step.draw == _motion_camera_draw_blend && off_carrier(drawn, SHIP, &shot) < 2e-4, "own cut", "the tick after is not blended on the carrier", 0);
	}

	/* the netcode moves the carrier between two frames of one tick: the carrier glides from where it was drawn, and
	the camera with it, by its place on the carrier alone */
	begin();
	for (tick = 0; tick < 9; tick++)
	{
		real corrected = tick >= 6 ? 0.5f : 0.0f;

		tick_begin();
		ship_tick(0.4f * (real)tick + corrected, 0.0f);
		at = beside(SHIP, &seat);
		drawn = frame(0.25f, &at);
		check(tick < 3 || off_carrier(drawn, SHIP, &seat) < 2e-4, "correction", "the camera is drawn out of its seat at tick", tick);
		if (tick == 5)
		{
			real_vector3d by = { 0.5f, 0.0f, 0.0f };

			before = drawn->position;
			render_interpolation_correct_object(SHIP, &by);
			at.x += 0.5f;
			drawn = frame(0.25f, &at);
			check(sqrt(distance_squared(&drawn->position, &before)) < 2e-4, "correction", "the camera stepped when its carrier was corrected, by", sqrt(distance_squared(&drawn->position, &before)));
			check(off_carrier(drawn, SHIP, &seat) < 2e-4, "correction", "the camera left its corrected carrier by", off_carrier(drawn, SHIP, &seat));
			check(camera->step.draw == _motion_camera_draw_blend, "correction", "a correction cut the camera", camera->step.draw);
		}
	}

	/* the camera leaves its carrier (a script takes it, 0.4 units on in the world): two places in the world,
	blended there */
	begin();
	for (tick = 0; tick < 7; tick++)
	{
		tick_begin();
		ship_tick(0.4f * (real)tick, 0.0f);
		at = beside(SHIP, &seat);
		if (tick == 6)
		{
			before = interpolated_cameras[0].latest.position;
			camera_kind = _director_camera_kind_flying;
		}
		drawn = frame(0.5f, &at);
	}
	check(camera->step.draw == _motion_camera_draw_blend && !camera->carried, "carrier change", "a camera that left its carrier is not blended in the world", camera->step.draw);
	check(fabs(drawn->position.x - (before.x + at.x) / 2) < 2e-4, "carrier change", "blended in the world, the camera is not halfway at", drawn->position.x);

	/* a camera with nothing kept (the first frame of a level, or the first after a menu) on a carrier that has been
	flying: the observer as it stands, on the carrier as drawn; and each is noted for what it is, not as a cut */
	begin();
	for (tick = 0; tick < 6; tick++)
	{
		tick_begin();
		ship_tick(0.4f * (real)tick, 0.0f);
	}
	at = beside(SHIP, &seat);
	drawn = frame(0.5f, &at);
	check(camera->step.draw == _motion_camera_draw_first && off_carrier(drawn, SHIP, &seat) < 2e-4, "first", "a first camera is drawn off its carrier by", off_carrier(drawn, SHIP, &seat));
	check(noted && !strcmp(noted, "first"), "first", "a first camera is not noted as one", 0);
	for (tick = 0; tick < MOTION_CAMERA_MAXIMUM_TICKS + 1; tick++)
	{
		tick_begin();
		ship_tick(0.4f * (real)(6 + tick), 0.0f);
	}
	at = beside(SHIP, &seat);
	drawn = frame(0.5f, &at);
	check(camera->step.draw == _motion_camera_draw_no_history && off_carrier(drawn, SHIP, &seat) < 2e-4, "old", "a camera kept long ago is drawn off its carrier by", off_carrier(drawn, SHIP, &seat));
	check(noted && !strcmp(noted, "no-history"), "old", "a camera kept long ago is not noted as one", 0);

	puts(failures ? "FAILED" : "ok");
	return failures != 0;
}
"""


def camera_program(driver: str, source=None) -> str:
    """A harness's text: the game's fakes, the object section and the camera's functions of `render_interpolation.c`
    (or of SOURCE, that file's text changed), then DRIVER."""
    if source is None:
        source = SOURCE.read_text()
    kinds = probe_source.enumeration(DIRECTOR_HEADER, "_director_camera_kind_first_person")
    functions = "\n".join(
        probe_source.function_in(source, name, which=-1 if name == "render_interpolation_blended_camera" else None)
        for name in CAMERA_FUNCTIONS)
    return "\n".join([PREAMBLE, kinds, GAME_AROUND,
                      object_section(source), probe_source.structure_in(source, "camera_carrier"), functions, driver])


def run_camera(tmp_path, driver: str, mutate=None):
    """Builds a camera harness around DRIVER and runs it. MUTATE: (which, old, new), or a list of them, which being
    `header` (`motion_verdict.h`) or `source` (`render_interpolation.c`): the text to break, which must occur exactly
    once."""
    header = (GAME / "motion_verdict.h").read_text().replace(
        '#include "../include/motion_verdict_event.h"', f'#include "{ROOT / "port/linux/include/motion_verdict_event.h"}"')
    source = SOURCE.read_text()
    for which, old, new in ([mutate] if isinstance(mutate, tuple) else mutate or []):
        text = header if which == "header" else source
        assert text.count(old) == 1, old
        text = text.replace(old, new)
        header, source = (text, source) if which == "header" else (header, text)
    (tmp_path / "motion_verdict.h").write_text(header)
    harness = tmp_path / "camera_harness.c"
    harness.write_text(camera_program(driver, source))
    executable = tmp_path / "camera"
    cc.build([harness], output=executable, std="c99", extra_warnings=True, includes=[tmp_path], port_stubs=True,
             relaxed=["unused-function", "unused-variable"])
    return subprocess.run([str(executable)], capture_output=True, text=True)


def test_a_camera_is_drawn_where_its_carrier_is(tmp_path):
    result = run_camera(tmp_path, DRIVER)
    assert result.returncode == 0 and result.stdout.endswith("ok\n"), result.stdout + result.stderr


# each rule's line broken, and the case that must then fail
MUTATIONS = {
    "a kind without a case is unclassified": (
        "source", "\tcase _director_camera_kind_flying:\n", "",
        "kinds: a camera of the director's has no case in camera_carrier"),
    "a pair one carrier has is judged by the camera's place from it": (
        "source", "camera->carried = camera->has_previous && carrier && camera->previous_carrier == camera->latest_carrier;",
        "camera->carried = FALSE;", "correction: the camera left its corrected carrier"),
    "a carried pair is drawn from the carrier as the frame draws it": (
        "source", "\tif (camera->carried && carrier)\n", "\tif (0)\n", "missed tick: on a carrier gathering speed"),
    "a carried pair goes with a carrier drawn whole for its pose": (
        # (the carrier's root blended by hand, whatever its verdict, in place of the root as the frame draws it)
        "source", "\t\t*drawn = nodes ? nodes[0].position : *latest;\n",
        "\t\tpoint_lerp(&record->nodes[(record->latest ^ 1) * record->node_capacity].position, latest, interpolation_fraction, drawn);\n",
        "guarded pose: the camera is not where the latest tick has it"),
    # (two places say it: the object's record calls a first tick a jump, and the camera does not read a verdict from a
    # snapshot that is not there)
    "a carrier with nothing before it is the camera's cut": (
        [("source", "pair.carrier_jumped = carrier && (!carrier->has_previous ||", "pair.carrier_jumped = carrier && (0 ||"),
         ("source", "\t\trecord->motion.motion = _motion_verdict_jump;\n\t\trecord->motion.reason = _motion_verdict_reason_no_step_before;\n",
          "\t\trecord->motion.motion = _motion_verdict_continuous;\n")],
        "lost record: a carrier with nothing before it does not cut its camera"),
    "a carrier's jump is the camera's cut": (
        "source", "pair.carrier_jumped = carrier && (!carrier->has_previous ||", "pair.carrier_jumped = 0 && (!carrier->has_previous ||",
        "carrier jump: a carrier put elsewhere does not cut its camera"),
    "a cut camera rides its carrier as drawn": (
        "source", "if (carrier && memcmp(&root_drawn, &root_latest, sizeof(root_drawn)))", "if (0)",
        "own cut: a cut camera is drawn off its carrier"),
    "a camera with nothing kept is noted for what it is": (
        "source", 'motion_camera_draw_is_cut(camera->step.draw) ? "cut" : motion_camera_draw_name(camera->step.draw),',
        '"cut",', "first: a first camera is not noted as one"),
    "the earlier place from the carrier is brought one tick back": (
        "source", "\tpoint_lerp(&camera->previous_offset, &camera->latest_offset, share, &camera->previous_offset);\n", "",
        "tracking: a camera moving along its carrier"),
}


def test_each_carrier_rule_has_a_case_that_fails_without_it(tmp_path, subtests):
    for name, (*mutation, expected) in MUTATIONS.items():
        with subtests.test(name):
            folder = tmp_path / str(abs(hash(name)))
            folder.mkdir()
            result = run_camera(folder, DRIVER, mutation[0] if len(mutation) == 1 else tuple(mutation))
            assert result.returncode != 0 and expected in result.stdout, result.stdout[:2000]


def procedures_set() -> list[str]:
    """The update procedures `director.c` hands `director_set_camera`, from its calls."""
    text = probe_source.mask(probe_source.read(DIRECTOR))
    names = re.findall(r"\bdirector_set_camera\(\s*[^,;]+,\s*(?:\([^()]*\)\s*)?(\w+)\s*,", text)
    return sorted(set(names) - {"camera_proc"})


KIND_PROGRAM = r"""
#include <stdio.h>
#define NONE (-1)
typedef unsigned char byte;
typedef void (*director_camera_update_proc)(void *camera, void *command, void *result);
/* fake: as much of the director's state as its kind reads */
struct director { director_camera_update_proc camera_proc; byte camera_data[0x40]; };
static struct director state;
/* fake: one local player's director, which the probe sets */
static struct director *director_get(short local_player_index) { (void)local_player_index; return &state; }
/* @KINDS */
/* @PROCEDURES */
/* @FUNCTION */
int main(void)
{
	director_camera_update_proc procedures[] = { /* @TABLE */ };
	const char *names[] = { /* @NAMES */ };
	int seen[NUMBER_OF_DIRECTOR_CAMERA_KINDS] = { 0 };
	int index, kind, failures = 0;

	for (index = 0; index < (int)(sizeof(procedures) / sizeof(*procedures)); index++)
	{
		state.camera_proc = procedures[index];
		kind = director_camera_kind(0);
		if (kind < 0 || kind >= NUMBER_OF_DIRECTOR_CAMERA_KINDS)
		{
			printf("FAIL %s is a camera the director sets, with no kind\n", names[index]);
			failures++;
		}
		else if (seen[kind]++)
		{
			printf("FAIL %s has another camera's kind (%d)\n", names[index], kind);
			failures++;
		}
	}
	for (kind = 0; kind < NUMBER_OF_DIRECTOR_CAMERA_KINDS; kind++)
	{
		if (!seen[kind])
		{
			printf("FAIL kind %d is of no camera the director sets\n", kind);
			failures++;
		}
	}
	state.camera_proc = NULL;
	if (director_camera_kind(0) != NONE)
	{
		printf("FAIL no camera has a kind\n");
		failures++;
	}
	puts(failures ? "FAILED" : "ok");
	return failures != 0;
}
"""


def run_kinds(tmp_path, procedures, function=None):
    names = procedures
    program = (KIND_PROGRAM
               .replace("/* @KINDS */", probe_source.enumeration(DIRECTOR_HEADER, "_director_camera_kind_first_person"))
               .replace("/* @PROCEDURES */", "\n".join(
                   f"/* fake: stands for the camera's update, which is never called */\n"
                   f"static void {name}(void *camera, void *command, void *result) {{ (void)camera; (void)command; (void)result; }}"
                   for name in names))
               .replace("/* @FUNCTION */", function or probe_source.function(DIRECTOR, "director_camera_kind"))
               .replace("/* @TABLE */", ", ".join(names))
               .replace("/* @NAMES */", ", ".join(f'"{name}"' for name in names)))
    c = tmp_path / "kinds.c"
    c.write_text(program)
    binary = tmp_path / "kinds"
    cc.build([c], output=binary, std="c99", extra_warnings=True)
    return subprocess.run([str(binary)], capture_output=True, text=True)


# the dead camera's kind taken out of `director_camera_kind`
KIND_TAKEN_OUT = ("\tif (proc == (director_camera_update_proc)dead_camera_update)\n\t\treturn _director_camera_kind_dead;\n", "")


def test_every_camera_the_director_sets_has_a_kind(tmp_path, subtests):
    procedures = procedures_set()
    assert len(procedures) >= 7, procedures
    result = run_kinds(tmp_path, procedures)
    assert result.returncode == 0, result.stdout + result.stderr
    # a camera the director sets that nobody gave a kind, and a kind taken out, are both found
    with subtests.test("a new camera"):
        folder = tmp_path / "new"
        folder.mkdir()
        result = run_kinds(folder, procedures + ["bored_camera_update"])
        assert result.returncode != 0 and "bored_camera_update is a camera the director sets, with no kind" in result.stdout
    with subtests.test("a kind taken out"):
        folder = tmp_path / "removed"
        folder.mkdir()
        function = probe_source.function(DIRECTOR, "director_camera_kind")
        old, new = KIND_TAKEN_OUT
        assert function.count(old) == 1, old
        result = run_kinds(folder, procedures, function.replace(old, new))
        assert result.returncode != 0 and "dead_camera_update is a camera the director sets, with no kind" in result.stdout
