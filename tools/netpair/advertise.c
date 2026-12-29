/* One build's end of LAN discovery: `write VERSION IN_PROGRESS SIDE_PORT` fills the reserved bytes of a host's
advertisement with the build's own statements and prints them; `read HEX` gives those bytes to the build's own
add_advertised_game and asks its join gate. listing.py builds one of these from each source tree. */
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "halo_network_version.h"
#include "halo_network_content.h"
#include "halo_network_join_wire.h"
#include "halo_delta.h"
typedef unsigned char byte;
typedef unsigned short word;
typedef int boolean;
#define wchar_t uint16_t
#define TRUE 1
#define FALSE 0
#define NONE -1
#define MAXIMUM_NETWORK_ADVERTISED_GAMES 2
#define MAXIMUM_NETWORK_MACHINE_COUNT 128
#define TRANSPORT_NONCE_LENGTH 8
#define NETWORK_GAME_NAME_LENGTH 16
#define _game_advertisement_open_bit 1
#define _game_advertisement_has_teams_bit 2
#define _game_advertisement_oddball_variant_bit 3
#define game_engine_oddball 3
#define _network_game_platform_xbox 0
#define _network_game_platform_pc 1
#define _error_silent 0
#define TEST_FLAG(flags, bit) ((flags) & (1u << (bit)))
#define csmemset memset
#define csmemcpy memcpy
#define csprintf sprintf
#define NUMBEROF(a) (sizeof(a) / sizeof((a)[0]))
#define match_assert(file, line, condition) assert(condition)
struct network_game_map { int32_t version; char name[128]; };
#include "declarations.inc"
struct network_game_client { struct network_advertised_game available_games[MAXIMUM_NETWORK_ADVERTISED_GAMES]; };
enum { _network_game_server_state_pregame, _network_game_server_state_ingame };

/* fakes: the host's state, and the platform, lifetime and name-copy boundaries */
static unsigned host_version;
static int host_state, side_port;
static char refusal[400];
unsigned network_game_host_version(void) { return host_version; }
static int delta_peer_host_open(void) { return side_port; }
static int network_game_server_get_state(void *server, void *unused) { (void)server; (void)unused; return host_state; }
static int network_game_server_game_is_loading(void *server) { (void)server; return 0; }
static int network_game_client_advertised_game_is_valid(struct network_advertised_game *game) { return game->valid; }
static int transport_nonce_is_equal(byte const *a, byte const *b) { return !memcmp(a, b, TRANSPORT_NONCE_LENGTH); }
static unsigned long system_milliseconds(void) { return 1000; }
static void ustrncpy(void *a, void const *b, size_t count) { memcpy(a, b, count * 2); }
static void network_event(char const *format, ...) { (void)format; }
static void error(int level, char const *message) { (void)level; (void)message; }
static void platform_show_message(char const *title, char const *message)
{
	(void)title;
	snprintf(refusal, sizeof(refusal), "%s", message);
}
#include "receiver.inc"

static void advertise(byte *reserved_bytes, size_t size)
{
	struct { byte reserved[sizeof(((struct message_server_game_advertise *)0)->__unknown5A)]; } advertisement = { 0 };
	void *server = NULL;

	assert(size == sizeof(advertisement.reserved));
#include "sender.inc"
	memcpy(reserved_bytes, advertisement.reserved, size);
}

int main(int argc, char **argv)
{
	struct message_server_game_advertise advertisement = { 0 };
	struct network_game_client client = { 0 };
	size_t size = sizeof(advertisement.__unknown5A), index;

	if (argc == 5 && !strcmp(argv[1], "write"))
	{
		host_version = (unsigned)atoi(argv[2]);
		host_state = atoi(argv[3]) ? _network_game_server_state_ingame : _network_game_server_state_pregame;
		side_port = atoi(argv[4]);
		delta_legacy_set_hosted_version(host_version);
		advertise((byte *)advertisement.__unknown5A, size);
		for (index = 0; index < size; index++)
			printf("%02x", ((byte *)advertisement.__unknown5A)[index]);
		printf("\n");
		return 0;
	}
	if (argc != 3 || strcmp(argv[1], "read") || strlen(argv[2]) != 2 * size)
		return 2;
	for (index = 0; index < size; index++)
	{
		unsigned value;

		if (sscanf(argv[2] + 2 * index, "%2x", &value) != 1)
			return 2;
		((byte *)advertisement.__unknown5A)[index] = (byte)value;
	}
	advertisement.nonce[0] = 1;
	advertisement.game_name[0] = 'T';
	advertisement.maximum_player_count = 16;
	advertisement.engine_type = 2;
	index = add_advertised_game(client.available_games, &advertisement) != 0;
	printf("listed=%d join=%d version=%u kind=%u flags=%u %s\n", (int)index,
		network_game_client_advertised_game_compatible(&client, client.available_games, TRUE) != 0,
		(unsigned)network_game_client_advertised_versions[0].version,
		(unsigned)network_game_client_advertised_versions[0].kind,
		(unsigned)network_game_client_advertised_versions[0].flags, refusal);
	return 0;
}
