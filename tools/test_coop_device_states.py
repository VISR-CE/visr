"""A cooperative client's devices come to rest where the host's are, even one that has not moved since the host first
looked at it.

Bug class: host state sent only when it changes. A device that came to rest somewhere else on the client before the
host's first look was never sent, so the two stayed apart for the whole map. The probe runs the game's own send and
apply functions as two machines.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from probekit import cc
from probekit import source as probe_source

COOP = "port/linux/game/network_coop.c"
DEVICES = "source/devices/devices.c"

PROBE = r"""
#include <stdio.h>
#include <string.h>
typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define long int
#define FLAG(bit) (1 << (bit))
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((short)((index) & 0xffff))
#define _object_mask_device 1
#define _device_position_changed_bit 2
#define _distributed_message_coop_device_states 1
#define distributed_real_valid(value) ((value) == (value))
enum { MAXIMUM_OBJECTS_PER_MAP = 2048, MAXIMUM_DEVICE_STATES_PER_MESSAGE = 64, DEVICES = 101, SALT = 0x10000 };
#define DEVICE_POSITION_TOLERANCE 0.03f
struct distributed_message_header { int unused; };
struct device_datum
{
	struct { short name_index; } object;
	struct { real position, position_velocity, power; long flags; } device;
	long definition_index;
};
static struct device_datum machines[2][DEVICES];
static boolean client;
static boolean coop_client(void) { return client; }
static struct { boolean refresh; } host_resend;
static struct { short state_refresh_next; } host_devices;
struct object_iterator { int next; long index; };
static void object_iterator_new(struct object_iterator *iterator, int mask, int flags)
{
	(void)mask; (void)flags;
	iterator->next = 0;
}
static struct device_datum *object_iterator_next(struct object_iterator *iterator)
{
	if (iterator->next == DEVICES) return NULL;
	iterator->index = SALT + iterator->next;
	return &machines[0][iterator->next++];
}
static long object_find(short name, long index, long definition, int mask)
{
	(void)name; (void)definition; (void)mask;
	return index;
}
#define device_get(index) (&machines[1][(index) - SALT])
#define object_get_and_verify_type(index, mask) device_get(index)
static int states_sent, most_in_a_tick;
void network_coop_handle_device_states(void const *entries, short count);
static void send_to_clients(void *message, int type, short count, size_t size);

PRODUCTION

static void send_to_clients(void *message, int type, short count, size_t size)
{
	(void)type; (void)size;
	states_sent += count;
	client = TRUE;
	network_coop_handle_device_states(((struct distributed_coop_device_states_message *)message)->states, count);
	client = FALSE;
}
static void tick(void)
{
	int before = states_sent;
	host_send_device_states();
	if (states_sent - before > most_in_a_tick) most_in_a_tick = states_sent - before;
}
static int apart(void)
{
	int index, count = 0;
	for (index = 0; index < DEVICES; index++)
	{
		real difference = machines[0][index].device.position - machines[1][index].device.position;
		count += difference > 0.001f || difference < -0.001f ||
			machines[0][index].device.power != machines[1][index].device.power;
	}
	return count;
}
#define EXPECT(condition) do { if (!(condition)) { printf("line %d: %s\n", __LINE__, #condition); return 1; } } while (0)
int main(void)
{
	int index;

	for (index = 0; index < DEVICES; index++)
	{
		machines[0][index].device.position = machines[1][index].device.position = 0.5f;
		machines[0][index].device.power = machines[1][index].device.power = 1.0f;
	}
	/* first, last and between, each at rest since before the host looked */
	machines[0][0].device.position = machines[0][37].device.position = machines[0][DEVICES - 1].device.position = 0.988f;
	machines[1][0].device.position = machines[1][37].device.position = machines[1][DEVICES - 1].device.position = 0.007f;
	tick();
	for (index = 0; index < DEVICES; index++) tick();
	EXPECT(!apart());
	/* a few at a time, and a refresh does not count as a move */
	EXPECT(most_in_a_tick <= 4);
	for (index = 0; index < DEVICES; index++) EXPECT(!host_sent_devices[index].moved);
	/* a client that drifts later is put back as well */
	machines[1][DEVICES - 1].device.position = 0.2f;
	for (index = 0; index < DEVICES; index++) tick();
	EXPECT(!apart());
	/* a move still goes out in its own tick */
	machines[0][60].device.position = 0.9f;
	tick();
	EXPECT(!apart() && host_sent_devices[60].moved);
	/* an index left past the end of a map with fewer devices starts over */
	host_devices.state_refresh_next = 2000;
	machines[1][0].device.position = 0.1f;
	for (index = 0; index < DEVICES; index++) tick();
	EXPECT(!apart());
	puts("ok");
	return 0;
}
"""


def between(text: str, first: str, last: str) -> str:
    start = text.index(first)
    return text[start:text.index(last, start) + len(last)] + "\n"


def program() -> str:
    coop = probe_source.read(COOP)
    refreshes = between(coop, "DEVICE_REFRESHES_PER_TICK = ", ",").strip().rstrip(",")
    production = f"enum {{ {refreshes} }};\n"
    production += between(coop, "struct distributed_coop_device_state\n", "};")
    production += between(coop, "struct distributed_coop_device_states_message\n", "};")
    end = coop.index("} host_sent_devices[")
    production += coop[coop.rindex("static struct\n", 0, end):end] + "} host_sent_devices[MAXIMUM_OBJECTS_PER_MAP];\n"
    production += probe_source.function(DEVICES, "device_port_set_state") + "\n"
    production += "".join(probe_source.function(COOP, name) + "\n" for name in (
        "host_send_device_states", "network_coop_handle_device_states"))
    return PROBE.replace("\nPRODUCTION\n", f"\n{production}\n")


def run(text: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        source, binary = Path(tmp) / "probe.c", Path(tmp) / "probe"
        source.write_text(text)
        cc.build([source], output=binary, port_stubs=True, relaxed=["unused-function", "keyword-macro"])
        return subprocess.run([str(binary)], capture_output=True, text=True)


def test_a_clients_devices_rest_where_the_hosts_do():
    result = run(program())
    assert result.returncode == 0 and result.stdout.strip() == "ok", result.stdout + result.stderr


def test_the_rotation_is_needed():
    text = program()
    assert text.count("!changed && !refresh && ") == 1
    result = run(text.replace("!changed && !refresh && ", "!changed && !(refresh && FALSE) && "))
    assert result.returncode == 1 and "!apart()" in result.stdout, result.stdout + result.stderr
