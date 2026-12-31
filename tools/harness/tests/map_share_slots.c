/*
MAP_SHARE_SLOTS.C (test)

Whom a download (port/linux/game/map_share.c, connection_ask) asks for its
pieces: a few at once of all its connections together, and of those no more
than half of the machines that connected to this one, whoever they are, so
the machines the host named always have some to be asked for.
test_map_share_slots.py takes the constants and structures (config.inc) and
the code (under_test.inc).
*/

#include "harness.h"

typedef unsigned short word;

#include "config.inc"

#define PIECES 64

/* the fake world: a clock, a download of one file with none of its pieces,
and the requests the code under test made */
static unsigned long fake_now = 1000;
static byte fake_have[PIECES / 8];
static byte fake_asked[PIECES];
static int fake_requests;

static struct map_share_globals map_share_globals;

static unsigned long system_milliseconds(void)
{
	return fake_now;
}

static boolean frame_room(struct connection *connection, long size)
{
	(void)connection;
	(void)size;
	return TRUE;
}

static void frame_piece(struct connection *connection, byte type, short file, long piece)
{
	(void)connection;
	(void)file;
	(void)piece;
	CHECK(type == _frame_request, "a frame that is not a request (%d)", type);
	fake_requests++;
}

#include "under_test.inc"

static void fake_download(void)
{
	struct download *download = &map_share_globals.download;

	memset(&map_share_globals, 0, sizeof(map_share_globals));
	memset(fake_have, 0, sizeof(fake_have));
	memset(fake_asked, 0, sizeof(fake_asked));
	fake_requests = 0;
	download->state = _download_transferring;
	download->file_count = 1;
	download->files[0].state = _file_transferring;
	download->files[0].sendable = _sendable_unknown + 1;
	download->files[0].piece_count = PIECES;
	download->files[0].have = fake_have;
	download->files[0].asked = fake_asked;
}

/* a connection that said hello and has every piece of the download's file,
asked for what it may be asked for; the requests it holds after */
static short fake_connection(short index, boolean outgoing)
{
	struct connection *connection = &map_share_globals.connections[index];

	connection->used = TRUE;
	connection->state = _connection_open;
	connection->outgoing = outgoing;
	connection->source = outgoing ? 0 : NONE;
	connection->hello_heard = TRUE;
	connection->file_count = 1;
	connection->download_file[0] = 0;
	connection->remote_has[0] = _have_all;
	connection_ask(connection);
	return connection->request_count;
}

static long fake_held(boolean outgoing)
{
	long held = 0;
	short index;

	for (index = 0; index < MAXIMUM_CONNECTIONS; index++)
	{
		struct connection const *connection = &map_share_globals.connections[index];

		if (connection->used && !connection->outgoing == !outgoing)
			held += connection->request_count;
	}
	return held;
}

int main(int argc, char **argv)
{
	char const *case_name = argc > 1 ? argv[1] : "";
	short index;

	/* as many machines as may connect to this one, all with every piece:
	a machine the host named is still asked for as many as any is */
	CASE("named-kept")
	{
		fake_download();
		for (index = 0; index < MAXIMUM_CONNECTIONS - 1; index++)
			fake_connection(index, FALSE);
		CHECK(fake_held(FALSE) > 0, "the machines that connected were asked for nothing");
		CHECK(fake_held(FALSE) < MAXIMUM_PIECES_IN_FLIGHT, "the machines that connected hold every piece asked for (%ld)",
			fake_held(FALSE));
		CHECK(fake_connection(MAXIMUM_CONNECTIONS - 1, TRUE) == REQUESTS_PER_CONNECTION,
			"a machine the host named was asked for %ld pieces", fake_held(TRUE));
		/* (and they are asked again when one of theirs is done with) */
		map_share_globals.connections[0].request_count--;
		free(map_share_globals.connections[0].requests[1].buffer);
		connection_ask(&map_share_globals.connections[0]);
		CHECK(map_share_globals.connections[0].request_count == REQUESTS_PER_CONNECTION,
			"a machine that connected was not asked again");
		return 0;
	}
	/* the machines the host named arriving first take what they would have */
	CASE("named-first")
	{
		fake_download();
		for (index = 0; index < 6; index++)
			CHECK(fake_connection(index, TRUE) == REQUESTS_PER_CONNECTION, "a machine the host named was not asked");
		for (; index < MAXIMUM_CONNECTIONS; index++)
			fake_connection(index, FALSE);
		CHECK(fake_held(TRUE) + fake_held(FALSE) == MAXIMUM_PIECES_IN_FLIGHT, "%ld pieces asked for at once",
			fake_held(TRUE) + fake_held(FALSE));
		CHECK(fake_held(FALSE) == MAXIMUM_PIECES_IN_FLIGHT - 6 * REQUESTS_PER_CONNECTION,
			"the machines that connected hold %ld", fake_held(FALSE));
		return 0;
	}
	/* the machines the host named alone are asked for all there may be */
	CASE("named-alone")
	{
		fake_download();
		for (index = 0; index < MAXIMUM_CONNECTIONS; index++)
			fake_connection(index, TRUE);
		CHECK(fake_held(TRUE) == MAXIMUM_PIECES_IN_FLIGHT, "%ld pieces asked for at once", fake_held(TRUE));
		CHECK(fake_requests == MAXIMUM_PIECES_IN_FLIGHT, "%d requests sent", fake_requests);
		return 0;
	}
	fprintf(stderr, "unknown case: %s\n", case_name);
	return 2;
}
