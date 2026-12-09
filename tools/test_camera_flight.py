"""A camera flying fast and steadily is motion, not a cut on every tick.

Bug class: a jump inferred from how far something went, instead of from whether its step broke (the class the object
record fixed for roots: `test_motion_verdict.py`). The camera's step fallback called any step past 3 units a tick a
cut. A script's camera flies faster than that for seconds on end (the ends of a10, c20 and d40: 3 to 27 units a tick,
in unbroken runs of up to 78 ticks), so each of those ticks drew the observer as it stood, a tick ahead of the blended
world, and the view leapt a tick's flight forward and back wherever the speed crossed the limit.

The harness (`test_camera_carrier.py`'s: the real object record and camera functions) flies cameras and checks every
pair's verdict and where the frames draw the camera. `test_motion_verdict.py` holds the rule's table.
"""
from test_camera_carrier import run_camera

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
	camera_step_alone_setting = 0;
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

/* (the observer's height, for a scene that moves it) */
static real frame_z;

/* a frame FRACTION of the way from the last tick to the next, the observer standing at X, Y */
static struct observer_result const *frame(real fraction, real x, real y)
{
	interpolation_rendering = TRUE;
	interpolation_frame++;
	interpolation_fraction = fraction;
	interpolation_tick_fraction = fraction;
	memset(&observer, 0, sizeof(observer));
	observer.position.x = x;
	observer.position.y = y;
	observer.position.z = frame_z;
	observer.forward.i = 1.0f;
	observer.up.k = 1.0f;
	observer.field_of_view = 1.2f;
	return render_interpolation_blended_camera(0, &observer);
}

/* the speed of a script's flight at TICK: from rest up to PEAK units a tick and down again, over 60 ticks, with the
sampling's unevenness (a share UNEVEN of the step, early and late by turns) */
static real flight_speed(int tick, real peak, real uneven)
{
	real speed = peak * (tick < 30 ? (real)tick : (real)(60 - tick)) / 30.0f;

	return speed * (1.0f + (tick & 1 ? uneven : -uneven));
}

/* A script's camera flies along x as flight_speed says, one frame a tick, or every third frame two ticks when
MISSED. Returns how many pairs were cut; *rough: the most the camera drawn halfway through a tick was from halfway
between its two kept places */
static int fly(real peak, real uneven, int missed, double *rough)
{
	struct interpolated_camera const *camera = &interpolated_cameras[0];
	real x = 0.0f, before = 0.0f;
	int tick, cuts = 0;

	begin();
	*rough = 0.0;
	ticks_run(1);
	frame(0.5f, 0.0f, 0.0f);
	for (tick = 1; tick <= 60; tick++)
	{
		struct observer_result const *drawn;
		int ran = missed && tick % 3 == 0 && tick < 60 ? 2 : 1;
		real from = x;

		before = flight_speed(tick, peak, uneven);
		x += before;
		if (ran == 2)
		{
			tick++;
			from = x;
			x += flight_speed(tick, peak, uneven);
		}
		ticks_run(ran);
		drawn = frame(0.5f, x, 0.0f);
		if (camera->step.draw != _motion_camera_draw_blend)
			cuts++;
		else if (fabs(drawn->position.x - (from + x) / 2.0f) > *rough)
			*rough = fabs(drawn->position.x - (from + x) / 2.0f);
	}
	return cuts;
}

/* where a camera that flies from rest up to PEAK units a tick and down again over 60 ticks is at game time TIME (in
ticks): it moves every frame, as a script's camera does */
static real flight_place(real time, real peak)
{
	if (time <= 30.0f)
		return peak * time * time / 60.0f;
	return peak * 15.0f + peak * ((60.0f * time - time * time / 2.0f) - 1350.0f) / 30.0f;
}

/* That camera kept by frames that come LATE of a tick after every other tick and at once after the rest (at 60
frames a second with a 30 Hz tick a frame comes up to half a tick late). Returns how many pairs were cut */
static int by_time_seen;

static int fly_kept_late(real peak, real late)
{
	struct interpolated_camera const *camera = &interpolated_cameras[0];
	int tick, cuts = 0;

	by_time_seen = 0;

	begin();
	for (tick = 0; tick <= 60; tick++)
	{
		real fraction = tick & 1 ? late : 0.0f;

		ticks_run(1);
		frame(fraction, flight_place((real)tick + fraction, peak), 0.0f);
		if (tick > 0 && camera->step.draw != _motion_camera_draw_blend)
			cuts++;
		if (camera->step.flight == _motion_camera_flight_by_time)
			by_time_seen++;
	}
	return cuts;
}

int main(void)
{
	struct interpolated_camera const *camera = &interpolated_cameras[0];
	struct observer_result const *drawn;
	double rough;
	real peak;
	int tick, missed;

	/* the class: a flight from rest up to any speed a script's camera flies at and down again is one motion, every
	pair a blend drawn between its two kept places: steady, with the sampling's unevenness, and over frames that ran
	two ticks */
	for (missed = 0; missed <= 1; missed++)
	for (peak = 2.0f; peak < 31.0f; peak += 3.5f)
	{
		check(fly(peak, 0.0f, missed, &rough) == 0, "flight", "a steady flight was cut, at peak speed", peak);
		/* (exactly so on frames a tick apart; after a frame that ran two ticks the earlier place is where the
		camera was reckoned to be a tick back, off by half the speed it gained) */
		check(rough < (missed ? peak / 50.0f : 2e-3f), "flight", "a flight is not drawn between its kept places, at peak speed", peak);
		check(fly(peak, 0.2f, missed, &rough) == 0, "uneven flight", "a flight sampled unevenly was cut, at peak speed", peak);
		/* at 60 frames a second a frame comes up to half a tick after its tick: a camera that moves every frame,
		kept half a tick late after every other tick, makes steps of a half and one and a half of its speed by
		turns. They differ by two thirds of the longer, and are still one flight, because each is the same step by
		the game time between the two frames that kept it; a quarter and three quarters of a tick late the same */
		check(fly_kept_late(peak, 0.5f) == 0, "60 fps flight", "a flight kept half a tick late on every other tick was cut, at peak speed", peak);
		check(fly_kept_late(peak, 0.25f) == 0 && fly_kept_late(peak, 0.75f) == 0, "60 fps flight", "a flight kept a quarter or three quarters of a tick late was cut, at peak speed", peak);
	}
	/* a camera that moves once a tick (posed from what the tick left, not every frame) makes the same step a tick
	however late its frames keep it and however many ticks a frame runs: one flight by the ticks, though by the time
	between the keeping frames its steps look uneven */
	begin();
	{
		int place = 0;

		for (tick = 0; tick < 40; tick++)
		{
			int ran = tick % 3 == 2 ? 2 : 1;

			place += ran;
			ticks_run(ran);
			frame(tick & 1 ? 0.5f : 0.0f, 6.0f * (real)place, 0.0f);
			check(tick < 2 || camera->step.draw == _motion_camera_draw_blend, "per tick", "a camera that moves once a tick, kept at uneven times, is cut at frame", tick);
		}
	}
	/* ... and the record says which comparison held (the frame trace prints it): at 20 units a tick, kept half a
	tick late by turns, some steps are a flight by the time alone */
	check(fly_kept_late(20.0f, 0.5f) == 0 && by_time_seen > 10, "60 fps flight", "no step was a flight by the time between the frames alone, steps", by_time_seen);

	/* a camera that moves once a tick whose step triples is no flight going on, however far apart in game time the two
	frames that kept it were: kept 1.9 ticks apart, its tripled step is 1.6 times the step before by the time, within the
	sampling's unevenness, and still three times by the tick */
	begin();
	for (tick = 0; tick < 14; tick++)
	{
		real x = tick < 9 ? 6.0f * (real)tick : 6.0f * 8.0f + 18.0f * (real)(tick - 8);

		ticks_run(1);
		frame(tick == 9 ? 0.9f : 0.0f, x, 0.0f);
		if (tick == 9)
			check(camera->step.draw == _motion_camera_draw_cut_distance, "tripled step", "a step three times the step before is cut", camera->step.draw);
	}

	/* two frames with no game time between them (one at the very end of a tick, the next at the start of the
	following one) keep a step that cannot be divided by that time: it is not kept as a timed step, and the pair
	after it, a leap of 40 units, is a cut. (Divided by nothing it would be a speed without end, and any step
	after it would compare as going on) */
	begin();
	for (tick = 0; tick < 12; tick++)
	{
		real fraction = tick == 7 ? 1.0f : 0.0f;
		real time = (real)tick + fraction;

		ticks_run(1);
		/* (moving a little every way, so that no part of the step is nothing divided by nothing) */
		frame_z = 0.3f * time + (tick == 8 ? 0.01f : 0.0f);
		frame(fraction, 6.0f * time + (tick == 8 ? 0.01f : 0.0f) + (tick >= 9 ? 40.0f : 0.0f), 0.4f * time + (tick == 8 ? 0.01f : 0.0f));
		if (tick == 8)
			check(camera->step.draw == _motion_camera_draw_blend && !camera->step_timed_known, "no time apart", "a step kept over no game time is kept as a timed step", camera->step_timed_known);
		if (tick == 9)
			check(camera->step.draw == _motion_camera_draw_cut_distance, "no time apart", "a leap of 46 units after a step kept over no game time is a flight", camera->step.draw);
	}
	frame_z = 0.0f;

	/* (steps that uneven with nothing in the keeping frames' times to explain them are a camera changing speed by
	two thirds every tick: cuts once the speed is past the limit) */
	check(fly(20.0f, 0.5f, 0, &rough) > 0, "60 fps flight", "steps differing by two thirds of the longer, every frame kept at the same point of its tick, are a flight", 0);
	/* (how fast: the fastest seen was 27 units a tick; nothing flies 60) */
	check(fly(120.0f, 0.0f, 0, &rough) > 0, "flight", "a camera past the flight limit is never cut", 0);

	/* a camera at rest that leaps is a cut, as it always was, and so is the leap out of a flight; the flight is
	motion again two ticks later (the tick after the leap has the leap for its step before) */
	begin();
	for (tick = 0; tick < 16; tick++)
	{
		real x = tick < 6 ? 10.0f : tick < 10 ? 15.0f : 15.0f + 6.0f * (real)(tick - 9) + (tick >= 13 ? 80.0f : 0.0f);

		ticks_run(1);
		drawn = frame(0.5f, x, 0.0f);
		if (tick == 6)
			check(camera->step.draw == _motion_camera_draw_cut_distance && drawn == &observer, "leap", "a camera at rest that leaps 5 units is no cut", camera->step.draw);
		if (tick == 7)
			check(camera->step.draw == _motion_camera_draw_blend, "leap", "at rest after its leap the camera is cut", camera->step.draw);
		if (tick == 10)
			check(camera->step.draw == _motion_camera_draw_cut_distance, "leap", "a camera at rest that sets off at 6 units a tick with nothing said is no cut", camera->step.draw);
		if (tick == 11 || tick == 12)
			check(camera->step.draw == _motion_camera_draw_blend, "leap", "a flight going on from its first step is cut at tick", tick);
		if (tick == 13)
			check(camera->step.draw == _motion_camera_draw_cut_distance, "leap", "a leap of 80 units out of a flight is no cut", camera->step.draw);
		if (tick == 15)
			check(camera->step.draw == _motion_camera_draw_blend, "leap", "the flight is no motion again two ticks after the leap", camera->step.draw);
	}

	/* debug.camera_step_alone: the old judging, for comparing in the field: every step of a flight past 3 units a
	tick is a cut again, and the test sees the bug it is for */
	begin();
	camera_step_alone_setting = 1;
	config_revision++;
	{
		int cuts = 0;

		for (tick = 0; tick < 20; tick++)
		{
			ticks_run(1);
			frame(0.5f, 0.5f * (real)(tick * tick), 0.0f);
			if (camera->step.draw == _motion_camera_draw_cut_distance)
				cuts++;
		}
		check(cuts == 16, "step alone", "with the setting a flight gathering speed is not cut on each tick past 3 units, cuts", cuts);
	}
	begin();
	for (tick = 0; tick < 20; tick++)
	{
		ticks_run(1);
		frame(0.5f, 0.5f * (real)(tick * tick), 0.0f);
		check(tick < 1 || camera->step.draw == _motion_camera_draw_blend, "step alone", "without the setting the same flight is cut at tick", tick);
	}

	/* stated behavior, accepted: a cut by the step keeps its step as the step before, so a second leap much like the
	first (the same way, within half its length) goes on from it and is blended; one another way is a cut */
	begin();
	for (tick = 0; tick < 10; tick++)
	{
		real x = tick < 5 ? 10.0f : tick == 5 ? 50.0f : 90.0f;
		real y = tick >= 8 ? 40.0f : 0.0f;

		ticks_run(1);
		frame(0.5f, x, y);
		if (tick == 5)
			check(camera->step.draw == _motion_camera_draw_cut_distance, "two leaps", "a leap of 40 units from rest is no cut", camera->step.draw);
		if (tick == 6)
			check(camera->step.draw == _motion_camera_draw_blend, "two leaps", "a second leap of 40 units the same way is not gone on with", camera->step.draw);
		if (tick == 7)
			check(camera->step.draw == _motion_camera_draw_blend, "two leaps", "at rest after them the camera is cut", camera->step.draw);
		if (tick == 8)
			check(camera->step.draw == _motion_camera_draw_cut_distance, "two leaps", "a leap of 40 units another way is no cut", camera->step.draw);
	}

	/* a flight that turns back on itself breaks its step: a cut */
	begin();
	for (tick = 0; tick < 12; tick++)
	{
		ticks_run(1);
		if (tick == 0)
			motion_camera_note(NONE, _motion_camera_event_script_set);
		frame(0.5f, tick < 8 ? 6.0f * (real)tick : 6.0f * (real)(14 - tick), 0.0f);
		if (tick == 8)
			check(camera->step.draw == _motion_camera_draw_cut_distance, "turned back", "a flight that turns back is no cut", camera->step.draw);
	}

	/* a shot the game said was new may set off at once: its first step has nothing before it to break from */
	begin();
	for (tick = 0; tick < 10; tick++)
	{
		ticks_run(1);
		if (tick == 5)
			motion_camera_note(NONE, _motion_camera_event_script_set);
		drawn = frame(0.5f, tick < 5 ? 10.0f : 110.0f + 6.0f * (real)(tick - 5), 0.0f);
		if (tick == 5)
			check(camera->step.draw == _motion_camera_draw_cut_event, "new shot", "the noted cut is no cut", camera->step.draw);
		if (tick > 5)
		{
			check(camera->step.draw == _motion_camera_draw_blend, "new shot", "a new shot flying from its first tick is cut at tick", tick);
			check(fabsf(drawn->position.x - (110.0f + 6.0f * ((real)(tick - 5) - 0.5f))) < 2e-3f, "new shot", "it is not drawn between its kept places at tick", tick);
		}
	}

	/* the tick after a noted cut is trusted for a flight's first step and nothing else: a change of posing 20 units
	away is two cameras and a cut, and so is a step past anything that flies */
	for (missed = 0; missed <= 1; missed++)
	{
		begin();
		for (tick = 0; tick < 8; tick++)
		{
			ticks_run(1);
			if (tick == 5)
				motion_camera_note(NONE, _motion_camera_event_script_set);
			if (tick == 6 && !missed)
				facing_posed = TRUE;
			frame(0.5f, tick < 5 ? 10.0f : tick == 5 ? 110.0f : missed ? 110.0f + 60.0f : 130.0f, 0.0f);
			if (tick == 5)
				check(camera->step.draw == _motion_camera_draw_cut_event, "after a cut", "the noted cut is no cut", camera->step.draw);
			if (tick == 6 && !missed)
				check(camera->step.draw == _motion_camera_draw_cut_distance, "after a cut", "a change of posing 20 units away is blended as a new shot's first step", camera->step.draw);
			if (tick == 6 && missed)
				check(camera->step.draw == _motion_camera_draw_cut_distance, "after a cut", "a step of 60 units is blended as a new shot's first step", camera->step.draw);
		}
	}
	/* ... and after the carrier's jump the same */
	begin();
	script_object = SHIP;
	for (tick = 0; tick < 8; tick++)
	{
		ticks_run(1);
		if (tick == 5)
			motion_verdict_note(SHIP, _motion_verdict_event_reset);
		ship_tick(tick < 5 ? 0.0f : 2.0f);
		if (tick == 6)
			facing_posed = TRUE;
		frame(0.5f, (tick < 5 ? 1.0f : 3.0f) + (tick >= 6 ? 20.0f : 0.0f), 0.0f);
		if (tick == 5)
			check(camera->step.draw == _motion_camera_draw_cut_carrier, "after a jump", "the carrier's jump is no cut", camera->step.draw);
		if (tick == 6)
			check(camera->step.draw == _motion_camera_draw_cut_distance, "after a jump", "a change of posing 20 units from the carrier is blended as a new shot's first step", camera->step.draw);
	}
	/* a camera with nothing kept, or kept too long ago, is missing data and no noted cut: a fast step after it is
	judged as any fast step with nothing before it */
	begin();
	ticks_run(1);
	frame(0.5f, 0.0f, 0.0f);
	ticks_run(1);
	frame(0.5f, 6.0f, 0.0f);
	check(camera->step.draw == _motion_camera_draw_cut_distance, "missing data", "a fast step after a first camera is trusted", camera->step.draw);
	ticks_run(1);
	frame(0.5f, 12.0f, 0.0f);
	check(camera->step.draw == _motion_camera_draw_blend, "missing data", "the flight is no motion from its second step", camera->step.draw);
	ticks_run(MOTION_CAMERA_MAXIMUM_TICKS + 1);
	frame(0.5f, 12.0f, 0.0f);
	check(camera->step.draw == _motion_camera_draw_no_history, "missing data", "the scene has no gap", camera->step.draw);
	ticks_run(1);
	frame(0.5f, 18.0f, 0.0f);
	check(camera->step.draw == _motion_camera_draw_cut_distance, "missing data", "a fast step after a camera kept long ago is trusted", camera->step.draw);

	/* a step is gone on from only in the frame it was made in: a camera flying in the world that a script then sets
	beside an object has made no step from that object yet */
	begin();
	for (tick = 0; tick < 12; tick++)
	{
		ticks_run(1);
		ship_tick(0.0f);
		if (tick == 0)
			motion_camera_note(NONE, _motion_camera_event_script_set);
		if (tick == 6)
			script_object = SHIP;
		frame(0.5f, 6.0f * (real)tick, 0.0f);
		if (tick == 5 || tick == 6)
			check(camera->step.draw == _motion_camera_draw_blend && !camera->carried, "frames", "the flight in the world is cut at tick", tick);
		if (tick == 7)
			check(camera->carried && camera->step.draw == _motion_camera_draw_cut_distance, "frames", "a first fast step from a carrier goes on from a step in the world", camera->step.draw);
		if (tick == 8)
			check(camera->carried && camera->step.draw == _motion_camera_draw_blend, "frames", "a flight from its carrier is cut on its second step", camera->step.draw);
	}

	puts(failures ? "FAILED" : "ok");
	return failures != 0;
}
"""


def test_a_steady_flight_is_motion(tmp_path):
    result = run_camera(tmp_path, DRIVER)
    assert result.returncode == 0 and result.stdout.endswith("ok\n"), result.stdout + result.stderr


# each rule's line broken, and the case that must then fail
MUTATIONS = {
    "the step before is told to the verdict": (
        "source", "pair.has_step_before = camera->has_previous && camera->step_known && camera->step_carrier == made_in;",
        "pair.has_step_before = 0;", "flight: a steady flight was cut"),
    "a step is per tick": (
        "source", "\tmade.i *= per_tick;\n\tmade.j *= per_tick;\n\tmade.k *= per_tick;\n", "",
        "per tick: a camera that moves once a tick"),
    "a step is gone on from only in its own frame": (
        "source", "camera->step_known && camera->step_carrier == made_in;", "camera->step_known;",
        "frames: a first fast step from a carrier goes on from a step in the world"),
    "a noted cut's step is not a step to go on from": (
        "source", "camera->step_known = camera->has_previous && motion_camera_draw_made_step(camera->step.draw);",
        "camera->step_known = camera->has_previous;",
        "new shot: a new shot flying from its first tick is cut"),
    "the setting restores the step judged alone": (
        "source", "\tif (camera_step_alone())\n", "\tif (0)\n", "step alone: with the setting a flight gathering speed is not cut"),
    "a step is also compared by the time between the frames that kept it": (
        "source", "\tpair.has_timed_steps = pair.has_step_before && timed && camera->step_timed_known;\n", "\tpair.has_timed_steps = 0;\n",
        "60 fps flight: a flight kept half a tick late on every other tick was cut"),
    "a timed step passes only a small change": (
        "header", "#define MOTION_CAMERA_TIMED_STEP_CONTINUES 0.3f", "#define MOTION_CAMERA_TIMED_STEP_CONTINUES 0.5f",
        "tripled step: a step three times the step before is cut"),
    "a step kept over too little game time is not divided by it": (
        "source", "kept_apart >= MOTION_CAMERA_KEPT_APART_MINIMUM;", "kept_apart >= -1.0f;",
        "no time apart: a leap of 46 units after a step kept over no game time is a flight"),
    "the earlier keeping frame's place in its tick is kept": (
        "source", "\t\tcamera->previous_fraction = camera->latest_fraction;\n", "",
        "60 fps flight: a flight kept half a tick late on every other tick was cut"),
    "the keeping frame's place in its tick is kept": (
        "source", "\t\tcamera->latest_fraction = interpolation_tick_fraction;\n", "\t\tcamera->latest_fraction = 0.0f;\n",
        "60 fps flight: a flight kept half a tick late on every other tick was cut"),
    "a new shot's first step has nothing to break from": (
        "source", "\tpair.new_shot = camera->has_previous && motion_camera_draw_is_noted_cut(draw_before);\n",
        "\tpair.new_shot = 0;\n", "new shot: a new shot flying from its first tick is cut"),
    "only a noted cut starts a shot": (
        "header", "\treturn draw == _motion_camera_draw_cut_event || draw == _motion_camera_draw_cut_carrier;\n",
        "\treturn draw == _motion_camera_draw_cut_event || draw == _motion_camera_draw_cut_carrier || draw == _motion_camera_draw_first ||\n"
        "\t\tdraw == _motion_camera_draw_no_history;\n", "missing data: a fast step after a"),
    "a new shot's first step is not trusted across a change of posing": (
        "header", "\t\tflying = !pair->posing_changed &&\n", "\t\tflying =\n", "after a cut: a change of posing 20 units away"),
    "a new shot's first step is not trusted past the flight limit": (
        "header", "\t\t\tspeed_squared <= MOTION_CAMERA_FLIGHT_LIMIT * MOTION_CAMERA_FLIGHT_LIMIT &&\n",
        "\t\t\t(speed_squared <= MOTION_CAMERA_FLIGHT_LIMIT * MOTION_CAMERA_FLIGHT_LIMIT || 1) &&\n",
        "after a cut: a step of 60 units"),
    "the change is between two steps as vectors": (
        "source", "\tchange.i = made.i - camera->step_made.i;\n", "\tchange.i = fabsf(made.i) - fabsf(camera->step_made.i);\n",
        "turned back: a flight that turns back is no cut"),
}


def test_each_flight_rule_has_a_case_that_fails_without_it(tmp_path, subtests):
    for name, (*mutation, expected) in MUTATIONS.items():
        with subtests.test(name):
            folder = tmp_path / str(abs(hash(name)))
            folder.mkdir()
            result = run_camera(folder, DRIVER, tuple(mutation))
            assert result.returncode != 0 and expected in result.stdout, result.stdout[:3000]
