"""A cooperative client's broken glass follows the host's through a revert, a checkpoint and a join.

Bug class: host state only ever sent one way. The host said which panes broke and never that they were whole again, so
after a revert a client kept panes broken that the host had back. The probe runs the game's own break, restore and
resend functions as two machines, each with its own surfaces, joined by the ordered event stream.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from probekit import cc
from probekit import source as probe_source

SURFACES = "source/physics/breakable_surfaces.c"
COOP = "port/linux/game/network_coop.c"
DISTRIBUTED = "port/linux/game/network_distributed.c"

PROBE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define LONG_BITS 32
#define LONG_BITS_BITS 5
#define TEST_FLAG(flags, bit) (((flags) & (1u << (bit))) != 0)
#define SET_FLAG(flags, bit, on) ((on) ? ((flags) |= (1u << (bit))) : ((flags) &= ~(1u << (bit))))
#define BIT_VECTOR_TEST_FLAG(v, bit) (TEST_FLAG((v)[(bit) >> LONG_BITS_BITS], ((bit) & (LONG_BITS - 1))))
#define BIT_VECTOR_SET_FLAG(v, bit, on) (SET_FLAG((v)[(bit) >> LONG_BITS_BITS], ((bit) & (LONG_BITS - 1)), on))
#define long int
#define csmemset memset
#define csmemcmp memcmp
#define match_assert(file, line, condition) \
	do { if (!(condition)) { printf("halted: %s\n", #condition); exit(3); } } while (0)
#define error(...) ((void)0)
#define MAXIMUM_STRUCTURE_BSPS_PER_SCENARIO 16
#define MAXIMUM_BREAKABLE_SURFACES_PER_MAP 256
struct tag_block { long count; void *address; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&((type *)(block)->address)[index])
typedef struct { real x, y, z; } real_point3d;
struct damage_data { real_point3d epicenter; int location; };
#define scenario_location_from_point(location, point) ((void)(location), (void)(point))
struct structure_breakable_surface { real_point3d centroid; short collision_surface_index; };
struct structure_bsp { struct tag_block breakable_surfaces; };
struct breakable_surface_datum { real vitality; };

GLOBALS

enum { PANES = 40 };
static struct structure_breakable_surface panes[PANES];
static struct structure_bsp structure = { { PANES, panes } };
static struct structure_bsp *global_structure_bsp_get(void) { return &structure; }
static short global_structure_bsp_index;
static struct breakable_surface_globals machines[2], *globals;
static struct breakable_surface_datum breakable_surface_scratch;
static byte breakable_surface_flags_scratch[32];
static boolean warned_about_breakable_surfaces;
static int shatters;
static void breakable_surface_effect(short index, struct damage_data const *damage, long surface)
{
	(void)index; (void)damage; (void)surface;
	shatters++;
}
static boolean breakable_surface_indices_valid(short breakable_surface_index);
static byte *breakable_surface_flags_get(void);

enum { _coop_event_reverted = 1, _coop_event_surface_broken };
struct distributed_coop_event { byte kind; short value; short frame; real reals[3]; };
static struct distributed_coop_event events[256];
static int event_count, applied;
static struct distributed_coop_event *event_new(byte kind)
{
	if (event_count == 256) exit(4);
	events[event_count].kind = kind;
	return &events[event_count++];
}
static struct { boolean joined; boolean refresh; } host_resend;
static boolean client;
static boolean coop_client(void) { return client; }

PRODUCTION

/* what network_coop_reverted sends and asks for */
static void host_reverted(void)
{
	REVERTED
}

static void client_apply_event(struct distributed_coop_event const *event)
{
	switch (event->kind)
	{
	APPLIED
	}
}
static void client_stop_script_sounds(void);

static void be_host(void) { client = FALSE; globals = &machines[0]; }
static void deliver(void)
{
	client = TRUE; globals = &machines[1];
	while (applied < event_count) client_apply_event(&events[applied++]);
	be_host();
}
static void tick(boolean refresh)
{
	host_resend.refresh = refresh;
	host_send_broken_surfaces();
	host_resend.joined = FALSE;
	host_resend.refresh = FALSE;
}
static void host_breaks(short index)
{
	real_point3d hit = panes[index].centroid;
	hit.x += 0.25f;
	breakable_surface_port_break(index, &hit);
	network_coop_note_surface_broken(index, &hit);
}
static int broken(int machine)
{
	int index, count = 0;
	globals = &machines[machine];
	for (index = 0; index < PANES; index++) count += !breakable_surface_extant((short)index);
	be_host();
	return count;
}
static boolean same(void)
{
	return !memcmp(machines[0].breakable_surface_flags, machines[1].breakable_surface_flags,
		sizeof(machines[0].breakable_surface_flags));
}
#define EXPECT(condition) do { if (!(condition)) { printf("line %d: %s\n", __LINE__, #condition); return 1; } } while (0)
int main(void)
{
	static struct breakable_surface_globals checkpoint;
	int index, before;

	for (index = 0; index < PANES; index++) panes[index].centroid.x = (real)index;
	globals = &machines[1]; breakable_surfaces_initialize_for_new_map();
	be_host(); breakable_surfaces_initialize_for_new_map();

	/* a break is heard on both machines, once each; the host's repeat of it is not */
	host_breaks(3);
	deliver();
	EXPECT(same() && broken(1) == 1 && shatters == 2);
	tick(TRUE);
	deliver();
	EXPECT(same() && shatters == 2);

	/* a checkpoint with twenty panes broken, then ten more, then the revert */
	for (index = 10; index < 30; index++) host_breaks((short)index);
	checkpoint = machines[0];
	for (index = 30; index < 40; index++) host_breaks((short)index);
	deliver();
	EXPECT(same() && broken(1) == 31);
	shatters = 0;
	machines[0] = checkpoint;
	host_reverted();
	/* the host's panes, silently, and all of them without waiting for a refresh, eight a tick */
	for (index = 0; index < 5; index++)
	{
		before = event_count;
		tick(FALSE);
		EXPECT(event_count - before <= 8);
	}
	deliver();
	EXPECT(same() && broken(1) == 21 && shatters == 0);
	/* and then only on a refresh again */
	before = event_count;
	tick(FALSE);
	EXPECT(event_count == before);
	tick(TRUE);
	EXPECT(event_count - before == 8);
	deliver();

	/* a machine that joins gets them the same way */
	globals = &machines[1]; breakable_surfaces_initialize_for_new_map(); be_host();
	host_resend.joined = TRUE;
	for (index = 0; index < 5; index++) tick(FALSE);
	deliver();
	EXPECT(same() && shatters == 0);

	/* another structure bsp's are sent when the host is there */
	global_structure_bsp_index = 1;
	host_breaks(5);
	applied = event_count;	/* the client was elsewhere, and ignored it */
	for (index = 0; index < 5; index++) tick(FALSE);
	deliver();
	EXPECT(same());

	/* the scripts' switch for damage stays as it was through a restore */
	client = TRUE; globals = &machines[1];
	breakable_surfaces_enable(FALSE);
	network_coop_client_checkpoint();
	EXPECT(!globals->enabled);
	be_host();
	EXPECT(broken(1) == 0);
	/* the host's own panes are its checkpoint's */
	network_coop_client_checkpoint();
	EXPECT(broken(0) == 1);
	puts("ok");
	return 0;
}
static void client_stop_script_sounds(void) {}
"""


def between(text: str, start: str, end: str) -> str:
    first = text.index(start)
    return text[first:text.index(end, first)]


def program(change=lambda text: text) -> str:
    surfaces, coop = probe_source.read(SURFACES), probe_source.read(COOP)
    glass = between(surfaces, "struct breakable_surface_globals\n", "};") + "};\n"
    production = "".join(probe_source.function(SURFACES, name) + "\n" for name in (
        "breakable_surfaces_initialize_for_new_map", "breakable_surfaces_enable", "breakable_surface_extant",
        "breakable_surface_get", "breakable_surface_port_break", "breakable_surfaces_port_restore",
        "breakable_surface_indices_valid", "breakable_surface_flags_get"))
    state = coop[coop.rindex("static struct\n", 0, coop.index("} host_broken_surfaces;")):]
    production += state[:state.index("} host_broken_surfaces;")] + "} host_broken_surfaces;\n"
    production += "".join(probe_source.function(COOP, name) + "\n" for name in (
        "network_coop_note_surface_broken", "host_send_broken_surfaces", "network_coop_client_checkpoint"))
    production = production.replace("if (!coop_host())\n\t\treturn;", "")
    reverted = probe_source.function(COOP, "network_coop_reverted")
    reverted = reverted[reverted.index("event_new(_coop_event_reverted);"):reverted.rindex("}")]
    events = probe_source.function(COOP, "client_apply_event")
    applied = "".join(between(events, f"case {kind}:", "break;") + "break;\n"
                      for kind in ("_coop_event_reverted", "_coop_event_surface_broken"))
    text = PROBE.replace("GLOBALS", glass).replace("PRODUCTION", "static void client_stop_script_sounds(void);\nPRODUCTION")
    for name, body in (("PRODUCTION", production), ("REVERTED", reverted), ("APPLIED", applied)):
        text = text.replace(f"\n{name}\n", f"\n{body}\n").replace(f"\t{name}\n", f"\t{body}\n")
    return change(text)


def run(text: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        source, binary = Path(tmp) / "probe.c", Path(tmp) / "probe"
        source.write_text(text)
        cc.build([source], output=binary, port_stubs=True,
                 relaxed=["unused-function", "unused-variable", "unused-but-set-variable", "keyword-macro"])
        return subprocess.run([str(binary)], capture_output=True, text=True)


def without(line: str):
    def change(text: str) -> str:
        assert text.count(line) == 1, (text.count(line), line)
        return text.replace(line, "")
    return change


def test_a_clients_glass_follows_the_hosts():
    result = run(program())
    assert result.returncode == 0 and result.stdout.strip() == "ok", result.stdout + result.stderr


def test_each_part_of_the_fix_is_needed():
    for line in ("breakable_surfaces_port_restore();\n\t\tbreak;",
                 "host_broken_surfaces.all = TRUE;",
                 "host_resend.joined || ",
                 " ||\n\t\thost_broken_surfaces.structure_bsp_index != global_structure_bsp_index",
                 "if (csmemcmp(epicenter, &breakable_surface->centroid, sizeof(*epicenter)))",
                 "breakable_surfaces_enable(enabled);"):
        change = without(line)
        if line.endswith("break;"):
            def change(text, line=line):
                assert text.count(line) == 1
                return text.replace(line, "break;")
        result = run(program(change))
        assert result.returncode == 1, (line, result.stdout, result.stderr)


def test_a_new_checkpoint_epoch_restores_the_glass_after_the_checkpoint():
    body = probe_source.function(DISTRIBUTED, "distributed_message_epoch_valid")
    assert body.index("distributed_restore_checkpoint();") < body.index("network_coop_client_checkpoint();")
