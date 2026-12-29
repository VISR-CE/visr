/* One build's end of the Internet directory: `write VERSION IN_PROGRESS` hosts a game with the build's own
p2p_lobby.c and prints the listing it would publish; `read HEX` hears a listing and says whether the build's server
browser lets a player choose it. listing.py builds one of these from each source tree. Nothing is sent: the lobby's
platform calls are the fakes of tools/p2p_lobby_check.c. */
#define main p2p_lobby_check_main
#include "p2p_lobby_check.c"
#undef main
#include <stdlib.h>
#include "halo_network_content.h"
#include "halo_network_join.h"
#include "halo_delta.h"

typedef int boolean;
/* fake: Internet play is on */
static int browser_config_boolean(char const *name) { (void)name; return 1; }
#define config_boolean browser_config_boolean
/* the build's own rule, as `static boolean listing_can_join(struct p2p_listing const *game)` */
#include "browser.inc"

static int write_listing(unsigned version, int in_progress)
{
	static const unsigned char token[P2P_TOKEN_SIZE] = { 7, 7, 7 };
	int index;

	delta_legacy_set_hosted_version(version);
	hosting_token = token;
	p2p_set_hosting_public(1);
	p2p_set_game_listing("Test game", "synthetic", "Slayer", 2, 1, in_progress, 1);
	lobby_update(token, 3, 16);
	if (publish_count == 0 || published_size <= 0)
		return 1;
	for (index = 0; index < published_size; index++)
		printf("%02x", published[index]);
	printf("\n");
	return 0;
}

static int read_listing(char const *text)
{
	static unsigned char bytes[sizeof(published)];
	struct p2p_listing listing = { 0 };
	int size = (int)(strlen(text) / 2), index, count;

	if (size > (int)sizeof(bytes))
		return 1;
	for (index = 0; index < size; index++)
	{
		unsigned value;

		if (sscanf(text + 2 * index, "%2x", &value) != 1)
			return 1;
		bytes[index] = (unsigned char)value;
	}
	p2p_lobby_browse(1);
	hear(bytes, size, 0, NULL);
	count = games(&listing);
	printf("listed=%d join=%d version=%d kind=%d open=%d in_progress=%d players=%d/%d\n", count,
		count == 1 && listing_can_join(&listing), (int)listing.network_version, (int)listing.kind, listing.open != 0,
		listing.in_progress != 0, (int)listing.player_count, (int)listing.maximum_player_count);
	return 0;
}

int main(int argc, char **argv)
{
	/* the host's keys: a listing is heard under the hash of the key it is signed with */
	p2p_ed25519_public(seed, signing_key, x25519_secret);
	p2p_x25519(x25519_public, x25519_secret, NULL);
	if (argc == 4 && !strcmp(argv[1], "write"))
		return write_listing((unsigned)atoi(argv[2]), atoi(argv[3]));
	if (argc == 3 && !strcmp(argv[1], "read"))
		return read_listing(argv[2]);
	return 2;
}
