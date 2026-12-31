"""A benchmark's game stays off the network: every path that tells the LAN about a hosted game is
run with a benchmark running and without one. The class: a game this machine hosts for itself is
announced like a player's."""
from pathlib import Path
import re
import subprocess

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source

ROOT = Path(__file__).resolve().parents[1]
XNET = ROOT / "port/linux/src/xnet.c"
SUITE = ROOT / "port/linux/src/benchmark_suite.c"
HANDLER = ROOT / "source/networking/network_server_message_handler.c"


def run(tmp_path, program):
    probe, binary = tmp_path / "probe.c", tmp_path / "probe"
    probe.write_text(program)
    cc.build([probe], output=binary, options=["-pthread"])
    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_listening_benchmark_host_is_not_published(tmp_path):
    run(tmp_path, """
#include <assert.h>
#include <pthread.h>
#define WSAAPI
#define HALO_LAN_FORK_TAG 0
typedef int SOCKET;
static struct { int count; } lan_listeners;
static pthread_mutex_t lan_listeners_lock = PTHREAD_MUTEX_INITIALIZER;
static int benchmark, published;
int benchmark_game_is_private(void) { return benchmark; }
static int posix_socket_listen(int socket, int backlog) { return 0; }
static void note_socket_port(SOCKET socket, int listening) {}
static void halo_lan_listener_add(void *listeners, int socket) { lan_listeners.count++; }
static int delta_legacy_announce_version(void) { return 1; }
static void posix_lan_discovery(int hosting, int active, int version, int tag) { published = hosting; }
static int winsock_result(int result) { return result; }
""" + source.function(XNET, "lan_hosting") + source.function(XNET, "halo_ws_listen") + """
int main(void)
{
    assert(!lan_hosting());
    assert(halo_ws_listen(3, 1) == 0 && published == 1);
    benchmark = 1;
    assert(halo_ws_listen(4, 1) == 0 && published == 0);
    assert(!lan_hosting());
    benchmark = 0;
    assert(lan_hosting());
    return 0;
}
""")


def test_which_runs_keep_their_game_private(tmp_path):
    run(tmp_path, """
#include <assert.h>
#include <string.h>
static int suite, benchmark;
static const char *replay = "", *network_test = "";
static int benchmark_suite_running(void) { return suite; }
static int config_boolean(const char *name) { return !strcmp(name, "debug.benchmark") && benchmark; } /* fake: the run's settings */
static const char *config_string(const char *name) /* fake: the run's settings */
{
    return !strcmp(name, "debug.input_replay") ? replay : !strcmp(name, "debug.network_test") ? network_test : "";
}
""" + source.function(SUITE, "benchmark_game_is_private") + """
int main(void)
{
    /* a player's game, and a network test's, are found */
    assert(!benchmark_game_is_private());
    network_test = "host:chillout";
    assert(!benchmark_game_is_private());
    /* a benchmark or a replay beside a network test still is */
    benchmark = 1; replay = "run";
    assert(!benchmark_game_is_private());
    /* by themselves neither is */
    network_test = "";
    assert(benchmark_game_is_private());
    benchmark = 0;
    assert(benchmark_game_is_private());
    replay = ""; benchmark = 1;
    assert(benchmark_game_is_private());
    /* a suite's game never is */
    benchmark = 0; suite = 1; network_test = "host:chillout";
    assert(benchmark_game_is_private());
    return 0;
}
""")


def test_every_discovery_call_asks_whether_the_host_is_private():
    calls = re.findall(r"posix_lan_discovery\(([^,]+),", XNET.read_text())
    assert calls and set(calls) <= {"lan_hosting()", "0"}, calls


def test_a_benchmark_host_answers_no_search(tmp_path):
    body = source.function(HANDLER, "network_game_server_handle_message_client_broadcast_game_search")
    # the reply itself needs the whole server; the probe only sees whether it is reached
    reached = "if (client_message->version == NETWORK_GAME_MESSAGE_VERSION)"
    body = body[:body.index(reached)] + reached + " answered++;\n\t(void)now, (void)last_advertised_time;\n\treturn result;\n}\n"
    run(tmp_path, """
#include <assert.h>
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NETWORK_GAME_MESSAGE_VERSION 1
#define match_assert(file, line, condition) assert(condition)
struct network_game_server { int x; };
struct transport_address { int x; };
struct message_client_broadcast_game_search { int version; };
static int benchmark, answered;
int benchmark_game_is_private(void) { return benchmark; }
static unsigned long system_milliseconds(void) { return 1000; }
""" + body + """
int main(void)
{
    struct network_game_server server = { 0 };
    struct transport_address address = { 0 };
    struct message_client_broadcast_game_search search = { 1 };

    assert(network_game_server_handle_message_client_broadcast_game_search(&server, &address, &search));
    assert(answered == 1);
    benchmark = 1;
    assert(network_game_server_handle_message_client_broadcast_game_search(&server, &address, &search));
    assert(answered == 1);
    return 0;
}
""")
