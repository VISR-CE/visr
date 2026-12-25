"""A host tells its client machines apart by more than their address.

The class: a table keyed by a machine's address alone. Players behind one router share an address, so the second to
join dropped the first, and the datagrams of both were the first's. The probe compiles the host's own admission,
datagram lookup and datagram addressing; each negative control puts one piece of the old rule back.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source as probe_source  # noqa: E402

SERVER = "source/networking/network_server_manager.c"
HANDLER = "source/networking/network_server_message_handler.c"
DISTRIBUTED = "port/linux/game/network_distributed.c"
CASES = ["two-behind-a-router", "one-each", "joins-again", "one-sided-hardware-id", "one-name", "back-at-once",
         "unknown-port", "port-changes", "inputs-not-taken", "foreign-first-claim", "limit", "kept-out", "input-player"]
FUNCTIONS = [
    (DISTRIBUTED, "distributed_strip_epoch"),
    (DISTRIBUTED, "distributed_batch_next"),
    (DISTRIBUTED, "distributed_message_input_player"),
    (DISTRIBUTED, "network_distributed_input_player"),
    (DISTRIBUTED, "network_distributed_machine_takes_stamp"),
    (SERVER, "network_game_server_set_machine_identity"),
    (SERVER, "network_game_server_client_machine_is_loaded"),
    (SERVER, "network_game_server_machines_have_one_name"),
    (SERVER, "network_game_server_machine_was_replaced"),
    (SERVER, "network_game_server_machine_joins_again"),
    (SERVER, "network_game_server_client_machine_joined_from"),
    (SERVER, "network_game_server_address_is_full"),
    (SERVER, "network_game_server_accept_client_machine_into_game"),
    (SERVER, "network_game_server_client_machine_datagram_port"),
    (SERVER, "network_game_server_get_client_machine_at_address"),
    (SERVER, "network_game_server_client_machine_datagram_address"),
    (SERVER, "network_game_server_note_datagram_player"),
    (SERVER, "network_game_server_get_datagram_machine"),
    (SERVER, "network_game_server_unmatched_update_heard"),
]
# (the line, what it is without the fix, a case that then fails)
CONTROLS = [
    ("ports[other_index].namesake_joined = TRUE;", "ports[other_index].namesake_joined = FALSE;", "back-at-once"),
    ("last_heard_time - joined_time) <", "last_heard_time - joined_time) + 9999 >", "back-at-once"),
    ("			!network_game_server_client_machine_ports[index].port)", "			index < 0)", "unknown-port"),
    ("if (server->state == _network_game_server_state_ingame &&", "if (server->state == NONE &&", "one-name"),
    ("last_heard_time <\n", "last_heard_time >=\n", "one-name"),
    ("		!ustrcmp(", "		99999 != ustrcmp(", "two-behind-a-router"),
    ("return !csstrcmp(hardware_id, joining_hardware_id);", "return FALSE;", "joins-again"),
    ("return count == 1 ? only_machine : NULL;", "return count >= 1 ? only_machine : NULL;", "two-behind-a-router"),
    ("ports[machine_index].port;\n}", "ports[machine_index].port * 0;\n}", "two-behind-a-router"),
    ("count >= MAXIMUM_MACHINES_PER_ADDRESS;", "count < 0;", "limit"),
    ("ports[port_machine_index].port = 0;", "ports[port_machine_index].port += 0;", "port-changes"),
    # (a port that is still in use moves, or is taken)
    ("if ((network_game_server_client_machine_ports[player_machine_index].port &&", "if ((0 &&", "port-changes"),
    ("(port_machine_index != NONE &&", "(0 &&", "port-changes"),
    # (a machine alone at its address is sent to the port it was heard from)
    ("if (!network_game_server_client_machine_ports[machine_index].shared_address ||", "if (", "one-each"),
    # (a port is learned from an input the host would not take)
    ("!network_distributed_machine_takes_stamp(player_machine_index, game_time, FALSE)", "game_time < 0",
     "inputs-not-taken"),
    ("!distributed_message_epoch_valid(NONE, &header, epoch, size)",
     "!distributed_message_epoch_valid(NONE, &header, epoch, size) && !epoch", "inputs-not-taken"),
    ("!network_game_server_client_machine_is_loaded(server, &server->client_machines[player_machine_index]) ||", "",
     "inputs-not-taken"),
    ("!network_game_server_hardware_ids[machine_index][0] && !network_game_server_hardware_ids[other_index][0] &&",
     "", "back-at-once"),
]


def build(directory, fault=None):
    body = "\n".join(probe_source.function(path, name) for path, name in FUNCTIONS)
    if fault:
        body = probe_source.mutated(body, *fault)
    template = (ROOT / "port/ios/tests/host_admission_probe.c").read_text()
    template = template.replace("/* NETWORK_GAME_CLIENT_PORT */", probe_source.constant(
        "source/networking/network_game_protocol.h", "NETWORK_GAME_CLIENT_PORT"))
    template = template.replace("/* PRODUCTION_LIMITS */", probe_source.enumeration(SERVER, "MAXIMUM_MACHINES_PER_ADDRESS"))
    source = Path(directory) / "probe.c"
    source.write_text(template.replace("/* PRODUCTION_FUNCTIONS */", body))
    executable = Path(directory) / "probe"
    cc.build([source], output=executable, sanitize=True,
             options=["-fms-extensions", "-idirafter", str(ROOT / "port/linux/include")])
    return executable


@pytest.fixture(scope="module")
def probe():
    with tempfile.TemporaryDirectory() as directory:
        yield build(directory)


@pytest.mark.parametrize("case", CASES)
def test_case(probe, case):
    result = subprocess.run([str(probe), case], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("before,after,case", CONTROLS)
def test_negative_control(before, after, case):
    with tempfile.TemporaryDirectory() as directory:
        result = subprocess.run([str(build(directory, (before, after))), case], capture_output=True, text=True)
    assert result.returncode != 0, f"negative control escaped: {case} without {before!r}"


CONNECTION = "source/networking/network_connection.c"
QUEUE = "source/memory/circular_queue.c"
QUEUE_FUNCTIONS = ["circular_queue_reset", "circular_queue_size", "circular_queue_free_space",
                   "circular_queue_queue_data", "circular_queue_dequeue_data"]
QUEUE_PROBE = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
typedef unsigned char byte;
typedef uint16_t word;
typedef word message_header;
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define csmemcpy memcpy
#define csmemset memset
#define FLAG(b) (1u << (b))
#define TEST_FLAG(f, b) (((f) & FLAG(b)) != 0)
#define SET_FLAG(f, b, v) ((f) = ((f) & ~FLAG(b)) | ((v) ? FLAG(b) : 0))
#define GET_MESSAGE_SIZE(h) ((h) >> 4)
#define MILLISECONDS_PER_SECOND 1000
#define match_assert(f, l, c) assert(c)
#define match_vassert(f, l, c, ...) assert(c)
#define error(...) assert(!"an error")
#define byte_swap_message_header(h, o) ((void)(h))
#define network_connection_log_traffic_event(...) ((void)0)
#define circular_queue_verify(q) assert(q)
enum { IPV4_ADDRESS_LENGTH = 4, DATAGRAM_MAXIMUM_SIZE = 1200, MAXIMUM_SKIPPED_DATAGRAMS_PER_IDLE = 64,
	NETWORK_CONNECTION_MAXIMUM_CLIENTS = 1, _transport_error_endpoint_io = -2, _error_silent = 0,
	_connection_create_server_bit = 0, _connection_create_clientside_client_bit, _connection_create_serverside_client_bit,
	_connection_closed_bit = 4, _connection_going_stale_bit };
struct transport_address { struct { unsigned long long_words[4]; } address; word address_length; word port; };
struct circular_queue { long buffer_size, write_offset, read_offset; byte *buffer; };
struct network_connection { unsigned flags; unsigned long last_keep_alive_time; void *unreliable_endpoint;
	struct circular_queue *unreliable_incoming_queue; };
struct network_server_connection { struct network_connection connection; struct network_connection *client_list[1]; };
static boolean global_connection_dont_timeout;
static unsigned long system_milliseconds(void) { return 1; }
static int network_connection_flush_reliable(struct network_connection *c) { return c != 0; }
static int network_connection_idle_server_reliable_endpoint(struct network_server_connection *s,
	struct network_connection **c) { return s && !c; }
static int network_connection_idle_client_reliable_endpoint(struct network_connection *c) { return c != 0; }
static int endpoint_connected(void *e) { return !e; }
static long read_endpoint(void *e, void *b, long n) { assert(!e && b && n); return 0; }
static void network_connection_get_address(struct network_connection *c, void *a, void *b) { assert(!c && a && b); }
static long network_connection_datagram_size(byte const *d) { word h; memcpy(&h, d, 2); return GET_MESSAGE_SIZE(h); }
/* the datagrams that wait at the socket: one address, a port each */
static const word ports[] = { 5151, 40001, 65535 };
static int sent;
static long read_from_endpoint(void *e, void *buffer, long n, struct transport_address *from)
{
	word header = (word)((5 + sent) << 4);
	assert(e && n == DATAGRAM_MAXIMUM_SIZE);
	if (sent == 3)
		return -1;
	memset(buffer, 0x40 + sent, 5 + sent);
	memcpy(buffer, &header, 2);
	from->address.long_words[0] = 0xC0A80102;
	from->port = ports[sent];
	return 5 + sent++;
}
/* PRODUCTION */
int main(void)
{
	/* (small: the entries wrap its end) */
	static byte bytes[1300];
	struct circular_queue queue = { sizeof(bytes), 0, 0, bytes };
	struct network_server_connection server = { { FLAG(_connection_create_server_bit), 1, &queue, &queue }, { 0 } };
	int round, index;

	for (round = 0; round < 60; round++)
	{
		sent = 0;
		for (index = 0; index < 3; index++)
		{
			word message[600], size = sizeof(message);
			struct transport_address from;

			assert(network_connection_idle(&server.connection, 0, 0));
			memset(&from, 0xFF, sizeof(from));
			assert(network_client_unreliable_connection_read(&server.connection, message, &size, &from));
			assert(size == 5 + index && ((byte *)message)[4] == 0x40 + index);
			assert(from.address.long_words[0] == 0xC0A80102 && from.address_length == 4);
			if (from.port != ports[index])
				return 2;
		}
		assert(!circular_queue_size(&queue));
	}
	return 0;
}
"""


def run_queue_probe(tmp_path, fault=None):
    """The host's own datagram queue, from the socket's read to the message handler's."""
    body = "\n".join([probe_source.structure(CONNECTION, "network_connection_datagram_source") + ";",
                      *(probe_source.function(QUEUE, name) for name in QUEUE_FUNCTIONS),
                      probe_source.function(CONNECTION, "network_client_unreliable_connection_read"),
                      probe_source.function(CONNECTION, "network_connection_idle")])
    if fault:
        body = probe_source.mutated(body, *fault)
    probe = tmp_path / "queue.c"
    probe.write_text(QUEUE_PROBE.replace("/* PRODUCTION */", body))
    cc.build([probe], output=tmp_path / "queue", sanitize=True, options=["-fms-extensions"])
    return subprocess.run([str(tmp_path / "queue")], capture_output=True, text=True)


def test_a_datagram_keeps_its_port_to_the_handler(tmp_path):
    """The class: a rule about a value that never arrives. The host's admission reads the port a datagram came from;
    the queue between the socket and the handler kept the address alone, so every port was 0 and none was learned."""
    result = run_queue_probe(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("fault", [("source_address->port = source.port;", "source_address->port = 0;"),
                                   ("source.port = source_address.port;", "source.port = 0;")])
def test_a_lost_port_is_found(tmp_path, fault):
    assert run_queue_probe(tmp_path, fault).returncode == 2


def test_no_datagram_goes_by_address_alone():
    """The host sends a joined machine's datagrams where the table says, and looks a datagram up by its whole address."""
    send = "network_distributed_server_send_to_machine"
    assert probe_source.reach_contains(HANDLER, send, "network_game_server_client_machine_datagram_address(")
    assert not probe_source.reach_contains(HANDLER, send, "NETWORK_GAME_CLIENT_PORT")
    assert probe_source.reach_contains(SERVER, "network_game_server_client_machine_timed_out",
                                       "network_game_server_machine_was_replaced(")
    assert probe_source.reach_contains(HANDLER, "network_game_server_handle_datagram",
                                       "network_game_server_unmatched_update_heard(")
    handler = probe_source.mask(probe_source.read(HANDLER))
    lookups = re.findall(r"get_client_machine_at_address\(([^;]*?)\);", handler)
    assert lookups and all(re.sub(r"\s", "", arguments) == "server,source_address" for arguments in lookups)
