"""The determinism check says "identical", or names the first tick and system that differ.

The digest probe compiles port/linux/game/sim_digest.c itself with the game's own array, pool, cache, object header and
script thread structs, writes sim-digest.txt for a small game state changed in one place, and reads it back with the
tool's parser: a change the simulation could see must be named, and one it could not must not be.
"""
import re
import struct
import subprocess
from pathlib import Path

import pytest

import sim_determinism_check as check
from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc
from probekit import source

ROOT = Path(__file__).resolve().parents[1]
DIGEST_SOURCE = ROOT / "port/linux/game/sim_digest.c"
DIGEST_HEADER = ROOT / "port/linux/game/sim_digest.h"
PLAIN = "auto-init=off layout-pad=off"


# ---------- the comparison

def digest_text(ticks, systems=("random_seed", "object", "prop"), build=PLAIN, prefix="replay"):
    lines = [f"sim-digest 1 halo-guest-build {build}", "systems " + " ".join(systems)]
    return "\n".join(lines + [f"{prefix} {tick} " + " ".join(hashes) for tick, hashes in ticks]) + "\n"


def steady(count, change=None):
    """count ticks of three systems; change is (tick, {system index: hash}) from which on those differ"""
    ticks = []
    for tick in range(count):
        hashes = [f"{tick * 3 + system:016x}" for system in range(3)]
        if change and tick >= change[0]:
            for system, value in change[1].items():
                hashes[system] = value
        ticks.append((tick, hashes))
    return ticks


def judged(a, b):
    return check.compare(check.parse_digest(a), check.parse_digest(b))


def test_equal_digests_are_identical():
    status, said = judged(digest_text(steady(400)), digest_text(steady(400)))
    assert (status, said) == (check.IDENTICAL, "identical: 400 ticks of 3 systems")


def test_the_first_tick_and_every_system_that_differs_there_are_named():
    status, said = judged(digest_text(steady(400)), digest_text(steady(400, (137, {0: "f" * 16, 2: "e" * 16}))))
    assert status == check.DIFFERENT
    assert "tick 137 (after 137 identical ticks): random_seed, prop" in said


def test_a_difference_after_a_revert_is_found_in_the_second_pass():
    ticks = steady(200) + steady(200)
    other = steady(200) + steady(200, (50, {1: "f" * 16}))
    status, said = judged(digest_text(ticks), digest_text(other))
    assert status == check.DIFFERENT and "tick 50 (after 250 identical ticks): object" in said


def test_game_times_that_part_are_a_difference():
    status, said = judged(digest_text(steady(400)), digest_text(steady(200) + steady(200)))
    assert status == check.DIFFERENT and "after 200 ticks: tick 200 against 0" in said


def test_a_run_that_stopped_early_is_not_identical():
    status, said = judged(digest_text(steady(400)), digest_text(steady(350)))
    assert status == check.DIFFERENT and "one run stopped: 400 ticks against 350" in said
    assert judged(digest_text(steady(400)), digest_text(steady(398)))[0] == check.IDENTICAL


def test_too_few_ticks_give_no_answer():
    assert judged(digest_text(steady(20)), digest_text(steady(20)))[0] == check.FAILED
    assert judged(digest_text([]), digest_text([]))[0] == check.FAILED


def test_ticks_before_the_recording_are_not_compared():
    before = digest_text([(5, ["1" * 16] * 3)], prefix="play")
    replayed = digest_text(steady(400)).split("\n", 2)[2]
    other = digest_text([(9, ["2" * 16] * 3), (10, ["3" * 16] * 3)], prefix="play")
    assert judged(before + replayed, other + replayed)[0] == check.IDENTICAL


def test_a_line_cut_off_by_a_halt_is_dropped_and_a_broken_one_refused():
    whole = digest_text(steady(400))
    assert len(check.parse_digest(whole[:-9]).ticks) == 399
    with pytest.raises(check.DigestError, match="line 3 "):
        check.parse_digest(whole.replace("replay 0 ", "replay 0 extra ", 1))
    with pytest.raises(check.DigestError, match="format 1"):
        check.parse_digest("something else\n")


def test_different_systems_are_not_called_a_simulation_difference():
    assert judged(digest_text(steady(400)), digest_text(steady(400), systems=("random_seed", "object", "actor")))[0] == check.FAILED


# ---------- the pairs

def digest_of(guest, ticks=None):
    return check.parse_digest(digest_text(ticks or steady(400), build=check.GUESTS[guest][1]))


def test_a_pair_of_the_wrong_builds_is_refused():
    good = [(digest_of("zero"), None, False), (digest_of("pattern"), None, False)]
    assert check.check_pair("fill", "case", good)[0] == check.IDENTICAL
    status, said = check.check_pair("fill", "case", [good[0], (digest_of("zero"), None, False)])
    assert status == check.FAILED and "the pattern guest says it is auto-init=zero" in said


def test_a_halt_is_a_finding_and_a_missing_run_is_not():
    zero = (digest_of("zero"), None, False)
    status, said = check.check_pair("fill", "case", [zero, (digest_of("pattern", steady(90)), "ended with exit 3", True)])
    assert status == check.DIFFERENT and "exit 3" in said
    assert check.check_pair("fill", "case", [zero, (None, "no sim-digest.txt", False)])[0] == check.FAILED


def fake_runs(monkeypatch, tmp_path, digests):
    """fake: app folders with no app in them, and replays that return the digests by the run's folder name"""
    made = []
    monkeypatch.setattr(check, "app_folder", lambda guest: tmp_path / guest)
    for guest in check.GUESTS:
        (tmp_path / guest / "VISR.app/Contents").mkdir(parents=True)
        (tmp_path / guest / "VISR.app/Contents/Info.plist").write_text("")

    def replay(app, _case, out, _maps):
        made.append((app.parent.name, out.name))
        return digests.get(out.name, digest_of(app.parent.name)), None, False
    monkeypatch.setattr(check, "replay", replay)
    return made


def case_files():
    return {"b30-beach": ROOT / "tools/route_checks/b30-beach.checks"}


def test_each_guest_warms_up_once_and_a_run_serves_every_pair(monkeypatch, tmp_path, capsys):
    made = fake_runs(monkeypatch, tmp_path, {})
    assert check.run(["repeat", "fill"], case_files(), tmp_path / "out") == 0
    assert made == [("plain", "plain-warm-up"), ("plain", "plain"), ("zero", "zero-warm-up"), ("zero", "zero"),
                    ("pattern", "pattern-warm-up"), ("pattern", "pattern"), ("plain", "plain-again")]
    assert capsys.readouterr().out.count(": ok: b30-beach: identical") == 2


def test_the_worst_pair_is_the_exit_status(monkeypatch, tmp_path, capsys):
    fake_runs(monkeypatch, tmp_path, {"pattern": digest_of("pattern", steady(400, (12, {1: "f" * 16})))})
    assert check.run(["repeat", "fill"], case_files(), tmp_path / "out") == 1
    assert "fill: DIFFERENT: b30-beach: first difference at tick 12 (after 12 identical ticks): object" in capsys.readouterr().out


def test_the_run_replays_the_case_with_the_digest_on(tmp_path):
    case = check.route_check.parse_checks(case_files()["b30-beach"].read_text())
    command = " ".join(check.run_command(Path("A.app"), case, tmp_path))
    for part in ("--app A.app", "--init map_name b30", "--init game_difficulty_set hard", "--exit-after 100",
                 "--set debug.sim_digest=true", "--set debug.fixed_timestep=true", "b30-beach.input"):
        assert part in command
    # (the runner's settings file outlives a run, so a later run must not inherit the digest)
    assert check.mac_run.reset_settings(tmp_path, 0, False, False)["debug.sim_digest"] == "false"


# ---------- the layout proof

def words(*codes):
    return b"".join(struct.pack("<I", code) for code in codes)


def test_frame_sizes_are_read_from_the_prologue():
    # stp x29, x30, [sp, #-32]!; mov x29, sp; sub sp, sp, #0x120; sub sp, sp, #1, lsl #12; str x19, [sp, #-16]!
    assert check.frame_size(words(0xA9BE7BFD, 0x910003FD, 0xD10483FF, 0xD14007FF, 0xF81F0FF3)) == 32 + 0x120 + 4096 + 16
    assert check.frame_size(words(0xD65F03C0)) == 0


def test_two_guests_must_differ_in_addresses_and_in_frames():
    plain = {"a": (0x1000, 32), "b": (0x2000, 64), "only_here": (0x3000, 0)}
    assert check.layout_problem(plain, dict(plain))[0]
    assert check.layout_problem(plain, {"a": (0x1010, 32), "b": (0x2010, 64)})[0]
    assert check.layout_problem(plain, {"a": (0x1010, 32), "b": (0x2010, 96)})[0] is None


# ---------- the digest the game writes

PROBE = r"""
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char byte;
typedef unsigned char boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define TAG_STRING_LENGTH 31
#define HS_THREAD_STACK_SIZE 0x200
#define FLAG(bit) (1u << (bit))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define NUMBEROF(array) ((long)(sizeof(array) / sizeof((array)[0])))
#define csmemcpy memcpy
enum { _object_type_biped = 0, _object_type_vehicle = 1, _object_type_weapon = 2 };
struct object_datum;
typedef void (*lruv_delete_block_proc)(long);
typedef boolean (*lruv_locked_block_proc)(long);
@STRUCTS@
/* the unit's fields the table names, among others */
struct unit_datum
{
	long definition_index;
	struct { unsigned long flags; long magic_number; real position[3]; } object;
	struct { long actor_index; real mouth_aperture; long last_entrance_attempt; } unit;
};
short game_state_port_allocation(long index, void **address, char const **name);
long game_time_get(void);
@HEADER@
@THREAD_ROWS@
@DIGEST@

/* ---------- a small game state */

static struct { struct data_array array; struct { short identifier, type; long value; } data[4]; } props;
static struct { struct data_array array; struct object_header_datum data[3]; } objects;
static struct { struct memory_pool pool; struct { struct memory_pool_block block; struct unit_datum unit; } blocks[2]; } pool;
static struct { struct lruv_cache cache; struct data_array array; struct lruv_cache_block data[2]; } cache;
static struct { struct data_array array; struct hs_thread_datum data[1]; } threads;
static struct hs_stack_frame frame;
static unsigned long random_seeds[2] = { 11, 22 };
static int digest_on = 1;

/* fake: the one setting the digest reads, off or on by the scenario */
int config_boolean(const char *name) { return !strcmp(name, "debug.sim_digest") && digest_on; }
/* fake: nothing here checks the log */
void platform_log(const char *format, ...) { (void)format; }
const char *guest_build_description(void) { return "halo-guest-build auto-init=off layout-pad=off"; }
void input_replay_random_seeds(unsigned long seeds[2], unsigned char set) { (void)set; memcpy(seeds, random_seeds, sizeof(random_seeds)); }
unsigned char input_replay_playing(void) { return 1; }
static long now;
long game_time_get(void) { return now; }
static void delete_block(long index) { (void)index; }

short game_state_port_allocation(long index, void **address, char const **name)
{
	switch (index)
	{
	case 0: *address = &props; *name = "prop"; return _game_state_allocation_data;
	case 1: *address = &objects; *name = "object"; return _game_state_allocation_data;
	case 2: *address = &pool; *name = "objects"; return _game_state_allocation_memory_pool;
	case 3: *address = &cache; *name = "decal vertex cache"; return _game_state_allocation_lruv_cache;
	case 4: *address = &threads; *name = "hs thread"; return _game_state_allocation_data;
	}
	return NONE;
}

#define MAKE(store, datum_count) \
	((store).array.data = (store).data, (store).array.size = sizeof((store).data[0]), \
	(store).array.count = (datum_count), (store).array.valid = TRUE, (store).array.next_identifier = 7)

int main(int argc, char **argv)
{
	const char *scenario = argc > 1 ? argv[1] : "";
	long index;
#define SCENARIO(name) (!strcmp(scenario, name))

	MAKE(props, 3);
	MAKE(objects, 2);
	MAKE(cache, 1);
	MAKE(threads, 1);
	props.data[0].identifier = 5;
	props.data[2].identifier = 6; /* (1 is free) */
	threads.data[0].identifier = 9;
	threads.data[0].stack = &frame;
	cache.cache.blocks = &cache.array;
	cache.cache.page_count = 64;
	cache.data[0].identifier = 3;
	pool.pool.first_block = &pool.blocks[0].block;
	for (index = 0; index < 2; index++)
	{
		objects.data[index].identifier = 1;
		objects.data[index].type = index ? _object_type_weapon : _object_type_biped;
		objects.data[index].datum = (struct object_datum *)&pool.blocks[index].unit;
		pool.blocks[index].block.size = sizeof(pool.blocks[index]);
		pool.blocks[index].block.reference = (void **)&objects.data[index].datum;
		pool.blocks[index].block.next_block = index ? NULL : &pool.blocks[1].block;
	}
	if (SCENARIO("off")) digest_on = 0;
	for (now = 0; now < 3; now++)
	{
		if (now == 1)
		{
			if (SCENARIO("prop")) props.data[2].value ^= 0x80000000l;
			if (SCENARIO("free prop")) props.data[1].value = 99;
			if (SCENARIO("prop count")) props.array.actual_count++;
			if (SCENARIO("object")) pool.blocks[1].unit.object.position[1] = 1.0f;
			if (SCENARIO("last field")) pool.blocks[0].unit.unit.last_entrance_attempt = 4;
			if (SCENARIO("object header")) objects.data[1].cluster_index = 4;
			if (SCENARIO("object address")) objects.data[1].datum = NULL;
			if (SCENARIO("visit mark")) pool.blocks[0].unit.object.magic_number = 4;
			if (SCENARIO("mouth")) pool.blocks[0].unit.unit.mouth_aperture = 0.5f;
			if (SCENARIO("not a mouth")) pool.blocks[1].unit.unit.mouth_aperture = 0.5f;
			if (SCENARIO("cache procedure")) cache.cache.delete_block_proc = delete_block;
			if (SCENARIO("cache block")) cache.data[0].last_used_tick = 8;
			if (SCENARIO("cache tick")) cache.cache.tick = 8;
			if (SCENARIO("thread stack")) { threads.data[0].stack = NULL; threads.data[0].stack_data[40] = 1; }
			if (SCENARIO("thread result")) threads.data[0].result = 1;
			if (SCENARIO("seed")) random_seeds[0]++;
			if (SCENARIO("local seed")) random_seeds[1]++;
		}
		sim_digest_tick();
	}
	return 0;
}
"""


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if not cc.available():
        pytest.skip("needs a C compiler")
    folder = tmp_path_factory.mktemp("sim-digest")
    structs = [source.structure(ROOT / path, name) for path, name in (
        ("source/memory/data.h", "data_array"), ("source/memory/data.h", "datum_header"),
        ("source/memory/memory_pool.h", "memory_pool_block"), ("source/memory/memory_pool.h", "memory_pool"),
        ("source/memory/lruv_cache.h", "lruv_cache"), ("source/memory/lruv_cache.h", "lruv_cache_block"),
        ("source/objects/objects.h", "object_header_datum"), ("source/hs/hs_runtime.c", "hs_stack_frame"),
        ("source/hs/hs_runtime.c", "hs_thread_datum"))]
    structs.append(source.enumeration(ROOT / "source/saved games/game_state.h", "_game_state_allocation_lruv_cache"))

    def without_includes(path):
        return re.sub(r"(?m)^#include .*$", "", path.read_text())
    text = (PROBE.replace("@STRUCTS@", "\n".join(structs)).replace("@HEADER@", without_includes(DIGEST_HEADER))
            .replace("@THREAD_ROWS@", source.block(ROOT / "source/hs/hs_runtime.c",
                                                   "const struct sim_digest_exclusion hs_thread_sim_digest_exclusions[]") + ";")
            .replace("@DIGEST@", without_includes(DIGEST_SOURCE)))
    (folder / "probe.c").write_text(text)
    cc.build([folder / "probe.c"], output=folder / "probe", options=["-O1"], relaxed=["unused-function"])

    def write(scenario):
        out = folder / (scenario.replace(" ", "-") or "none")
        out.mkdir(exist_ok=True)
        subprocess.run([str(folder / "probe"), scenario], cwd=out, check=True, timeout=PROBE_RUN_SECONDS)
        return out / check.DIGEST
    return write


def difference(probe, scenario):
    a, b = (check.parse_digest(probe(name).read_text()) for name in ("", scenario))
    return check.compare(a, b, minimum=3)


@pytest.mark.parametrize("scenario, system", [
    ("prop", "prop"), ("prop count", "prop"), ("object", "objects"), ("last field", "objects"),
    ("object header", "object"), ("not a mouth", "objects"), ("cache block", "decal_vertex_cache"),
    ("cache tick", "decal_vertex_cache"), ("thread result", "hs_thread"), ("seed", "random_seed"),
    ("local seed", "random_seed_local"),
])
def test_a_change_the_simulation_sees_names_its_tick_and_system(probe, scenario, system):
    status, said = difference(probe, scenario)
    assert status == check.DIFFERENT
    assert said == f"first difference at tick 1 (after 1 identical ticks): {system}"


@pytest.mark.parametrize("scenario", ["", "free prop", "object address", "visit mark", "mouth", "cache procedure",
                                      "thread stack"])
def test_a_change_it_does_not_see_is_identical(probe, scenario):
    assert difference(probe, scenario)[0] == check.IDENTICAL


def test_off_writes_nothing(probe):
    assert not probe("off").exists()


def test_every_exclusion_has_a_kind_and_a_reason():
    rows = []
    for path in (DIGEST_SOURCE, ROOT / "source/hs/hs_runtime.c"):
        rows += re.findall(r"SIM_DIGEST_FIELD\(struct (\w+), ([\w.]+)\), (_sim_digest_\w+),\s*\"([^\"]+)\" \}",
                           path.read_text(encoding="latin-1"))
    # (a new row is a decision: a field two runs may differ in. Add it here once its reason was checked.)
    assert [(struct_name, field, kind) for struct_name, field, kind, _ in rows] == [
        ("object_header_datum", "datum", "_sim_digest_address"),
        ("unit_datum", "object.magic_number", "_sim_digest_scratch"),
        ("unit_datum", "unit.mouth_aperture", "_sim_digest_timing"),
        ("hs_thread_datum", "stack", "_sim_digest_address"),
        ("hs_thread_datum", "stack_data", "_sim_digest_address"),
    ]
    assert all(len(reason) > 20 for *_, reason in rows)


def test_the_digest_is_taken_before_a_replay_sets_the_next_seeds():
    assert source.calls_in_order(source.function(ROOT / "source/game/game.c", "game_tick"),
                                 "game_state_check_data_arrays", "sim_digest_tick", "input_replay_tick_end")
