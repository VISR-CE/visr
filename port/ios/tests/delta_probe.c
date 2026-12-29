/* the Delta game list (delta_list.c, halo_network_join.h): an answer read as /v1/games gives it, what is left out
   of it, malformed and hostile answers, the announcement's form, the answer to it, and when announcing goes on */
#include "delta_list.h"
#include "delta_platform.h"
#include "halo_network_join.h"
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define INVITE_A "567f7f1ccc06b6e1f15ba7477f947f9e71d231a69db193503a02d1684e47269a"
#define INVITE_B "0123456789ABCDEF0123456789abcdef0123456789abcdef0123456789abcdef"

static const char answer[] =
	"{\"games\":[\n"
	"{\"invite\":\"" INVITE_A "\",\"name\":\". SWAT pistols\",\"map\":\"hangemhigh\",\"gametype\":\"SWAT\",\"engine\":2,"
	"\"players\":26,\"maximum_players\":128,\"open\":1,\"in_progress\":1,\"version\":32,\"score_limit\":0,\"teams\":0,"
	"\"roster\":[],\"verified\":true,\"age\":3,\"region\":\"\",\"mode\":\"multiplayer\",\"counted\":true,"
	"\"source\":\"broker\",\"platform\":\"\",\"machines\":{},\"locked\":false,\"family\":\"xbox\"},\n"
	"{\"invite\":\"" INVITE_B "\",\"name\":\"Caf\\u00e9 \\\"Slayer\\\"\\n\",\"map\":\"levels\\\\test\\\\bloodgulch\\\\bloodgulch@ce\","
	"\"engine\":1,\"players\":3,\"maximum_players\":16,\"open\":0,\"version\":29,\"teams\":1,"
	"\"roster\":[{\"team\":0,\"name\":\"a\"},{\"team\":1,\"name\":\"b\"}],\"verified\":true,\"locked\":false,"
	"\"machines\":{\"pc_linux\":2},\"future\":[1,2,{\"x\":[[]]}]},\n"
	"{\"invite\":\"\",\"name\":\"locked game\",\"map\":\"m\",\"version\":29,\"locked\":true},\n"
	"{\"invite\":\"" INVITE_A "\",\"name\":\"unverified\",\"map\":\"m\",\"version\":29,\"verified\":false},\n"
	"{\"invite\":\"" INVITE_A "\",\"name\":\"campaign\",\"map\":\"a10\",\"version\":29,\"mode\":\"coop\"},\n"
	"{\"invite\":\"" INVITE_A "0\",\"name\":\"too long\",\"map\":\"m\",\"version\":29},\n"
	"{\"invite\":\"short\",\"name\":\"old invite\",\"map\":\"m\",\"version\":22},\n"
	"{\"invite\":\"" INVITE_A "\",\"name\":\"\",\"map\":\"m\",\"version\":29},\n"
	"{\"invite\":\"" INVITE_A "\",\"name\":\"odd types\",\"map\":7,\"players\":\"many\",\"version\":29,\"open\":true},\n"
	"{\"invite\":\"" INVITE_A "\",\"name\":\"[C] CE+\",\"map\":\"wizard@cex\",\"family\":\"pack\",\"map_pack\":\"Halo CE+\","
	"\"version\":38}\n"
	"],\"extra\":\"x\"}";

static int parse(const char *text, struct delta_game *games, int maximum)
{
	return delta_parse_games(text, (int)strlen(text), games, maximum);
}

/* the roster is untrusted: entries out of range, nameless, or with names the list could not tell apart are left
out, the count is bounded, and nothing malformed is read */
static void roster_checks(void)
{
	static struct delta_game games[4];
	char text[4096];
	int length, index;

	assert(parse("{\"games\":[{\"invite\":\"" INVITE_A "\",\"name\":\"g\",\"map\":\"m\",\"version\":29,"
		"\"roster\":[{\"team\":-1,\"name\":\"  Chief  \"},{\"team\":16,\"name\":\"far\"},{\"team\":-2,\"name\":\"low\"},"
		"{\"name\":\"no team\"},{\"team\":3},{\"team\":2,\"name\":\"\"},{\"team\":2,\"name\":\"a|b\"},"
		"{\"team\":2,\"name\":\"a:b\"},{\"team\":15,\"name\":\"Caf\\u00e9\"},7,\"x\",[1],"
		"{\"team\":1,\"name\":\"twelve chars+\",\"extra\":{\"y\":[]}}]}]}", games, 4) == 1);
	assert(games[0].roster_known && games[0].roster_count == 4);
	assert(games[0].roster[0].team == -1 && !strcmp(games[0].roster[0].name, "Chief"));
	/* an entry with no team reads as no team (-1) */
	assert(games[0].roster[1].team == -1 && !strcmp(games[0].roster[1].name, "no team"));
	assert(games[0].roster[2].team == 15 && !strcmp(games[0].roster[2].name, "Caf?"));
	assert(games[0].roster[3].team == 1 && strlen(games[0].roster[3].name) == DELTA_ROSTER_NAME_SIZE);

	/* more than a game holds: the first DELTA_MAXIMUM_ROSTER are kept, the rest read and dropped */
	length = snprintf(text, sizeof(text), "{\"games\":[{\"invite\":\"" INVITE_A "\",\"name\":\"g\",\"map\":\"m\","
		"\"version\":29,\"roster\":[");
	for (index = 0; index < 40; index++)
		length += snprintf(text + length, sizeof(text) - (size_t)length, "%s{\"team\":%d,\"name\":\"p%d\"}",
			index ? "," : "", index % 2, index);
	snprintf(text + length, sizeof(text) - (size_t)length, "],\"players\":40}]}");
	assert(parse(text, games, 4) == 1);
	assert(games[0].roster_count == DELTA_MAXIMUM_ROSTER && games[0].players == 40);
	assert(!strcmp(games[0].roster[DELTA_MAXIMUM_ROSTER - 1].name, "p15"));
	/* cut off anywhere, it is never read: each prefix sits in a buffer of exactly its length, so a read past the
	end is caught by the address sanitizer */
	length = (int)strlen(text);
	for (index = 0; index < length; index++)
	{
		char *prefix = malloc(index ? (size_t)index : 1);

		assert(prefix);
		memcpy(prefix, text, (size_t)index);
		assert(delta_parse_games(prefix, index, games, 4) == -1);
		free(prefix);
	}
	/* a roster that is not an array is skipped and the game kept, its roster unknown */
	assert(parse("{\"games\":[{\"invite\":\"" INVITE_A "\",\"name\":\"g\",\"map\":\"m\",\"version\":29,"
		"\"roster\":\"a:b\"}]}", games, 4) == 1 && !games[0].roster_known);
	/* malformed inside it: the whole answer is refused */
	assert(parse("{\"games\":[{\"roster\":[{\"name\":\"a\",}]}]}", games, 4) == -1);
	assert(parse("{\"games\":[{\"roster\":[{\"name\":1 2}]}]}", games, 4) == -1);
	assert(parse("{\"games\":[{\"roster\":[{]}]}", games, 4) == -1);
	assert(parse("{\"games\":[{\"roster\":[[[[[[[[[[[[[[[[]]]]]]]]]]]]]]]]}]}", games, 4) == -1);

	/* fuzz: every byte of a roster answer replaced by each troublesome byte reads or is refused, never more */
	{
		static const char base[] = "{\"games\":[{\"invite\":\"" INVITE_A "\",\"name\":\"g\",\"map\":\"m\","
			"\"version\":29,\"roster\":[{\"team\":1,\"name\":\"ab\"},{\"team\":-1,\"name\":\"\\u0041\"}]}]}";
		static const char bytes[] = "[]{}\",:\\-0 \x01\x7f\xff";
		char fuzzed[sizeof(base)];
		unsigned at, which;

		for (at = 0; at < sizeof(base) - 1; at++)
			for (which = 0; which < sizeof(bytes) - 1; which++)
			{
				int count, player;

				memcpy(fuzzed, base, sizeof(base));
				fuzzed[at] = bytes[which];
				count = delta_parse_games(fuzzed, (int)strlen(fuzzed), games, 4);
				assert(count >= -1 && count <= 1);
				if (count == 1)
				{
					assert(games[0].roster_count >= 0 && games[0].roster_count <= DELTA_MAXIMUM_ROSTER);
					for (player = 0; player < games[0].roster_count; player++)
					{
						const char *name = games[0].roster[player].name;

						assert(name[0] && strlen(name) <= DELTA_ROSTER_NAME_SIZE && !strpbrk(name, "|:"));
						assert(games[0].roster[player].team >= -1 &&
							games[0].roster[player].team <= DELTA_MAXIMUM_ROSTER_TEAM);
					}
				}
			}
	}
}

static void platform_and_tag_checks(void)
{
	unsigned char reserved[26], original[26], key[8];
	const unsigned char expected[] = {'D', 'L', 1, 1, 38, 'a', 28, 'a', 0x97};
	const int platforms[] = {0, 2, 3, 20, 21, 22};
	const int memories[] = {0, 12, 12, 11, 11, 11};
	struct delta_advertised_tag tag;
	unsigned index, byte;

	memset(reserved, 0x7e, sizeof(reserved));
	memcpy(original, reserved, sizeof(original));
	delta_advertise(reserved);
	assert(!memcmp(reserved, original, 17));
	assert(!memcmp(reserved + 17, expected, sizeof(expected)));
	assert(delta_advertised_tag_parse(reserved, sizeof(reserved), &tag));
	assert(tag.major == 1 && tag.wire_number == 38 && tag.wire_letter == 'a');
	assert(tag.oldest_number == 28 && tag.oldest_letter == 'a');
	for (index = 0; index < sizeof(reserved); index++)
		assert(!delta_advertised_tag_parse(reserved, index, &tag));
	assert(!delta_advertised_tag_parse(NULL, 26, &tag));
	assert(!delta_advertised_tag_parse(reserved, 26, NULL));
	for (byte = 17; byte < 26; byte++)
	{
		reserved[byte] ^= 1;
		assert(!delta_advertised_tag_parse(reserved, 26, &tag));
		reserved[byte] ^= 1;
	}
	/* Invalid layout, letter and range are refused even with a matching check. */
	for (byte = 20; byte <= 24; byte++)
	{
		unsigned char old = reserved[byte];
		reserved[byte] = 255;
		reserved[25] ^= old ^ 255;
		if (byte != 21) /* Future wire numbers remain readable. */
			assert(!delta_advertised_tag_parse(reserved, 26, &tag));
		reserved[byte] = old;
		reserved[25] ^= old ^ 255;
	}
	for (index = 0; index < sizeof(platforms) / sizeof(platforms[0]); index++)
	{
		delta_platform_key(key, platforms[index], 0, 0, 0);
		assert(key[0] == platforms[index] && key[1] == 1 && key[2] == 0);
		assert(key[3] == 128 && key[4] == 128 && key[5] == 128);
		assert(key[6] == memories[index] && key[7] == 0);
		delta_platform_key(key, platforms[index], 1, 1, 4096);
		assert(key[2] == 3 && key[6] == 12 && key[7] == 0);
	}
	delta_platform_key(key, -1, 0, 0, 0);
	assert(key[0] == 0 && key[6] == 0);
	delta_platform_key(key, 999, 0, 0, 3072);
	assert(key[0] == 0 && key[6] == 11);
	delta_platform_key(key, 20, 0, 0, 1);
	assert(key[6] == 0);
#ifdef HALO_IOS
	assert(delta_platform_current(0, 0, 0) == 20);
	assert(delta_platform_current(0, 1, 0) == 21);
	assert(delta_platform_current(0, 0, 1) == 22);
	assert(delta_platform_current(1, 0, 0) == 2);
#elif defined(__APPLE__)
	assert(delta_platform_current(0, 0, 0) == 2);
#elif defined(__linux__)
	assert(delta_platform_current(0, 0, 0) == 3);
#endif
}

int main(void)
{
	static struct delta_game games[DELTA_MAXIMUM_GAMES];
	struct delta_announce announce;
	struct delta_announce_state state;
	char form[512];
	char deep[200];
	int count, seconds, index;

	/* the joinable versions: this build's, and the older ones back to the oldest joinable */
	assert(HALO_PORT_NETWORK_VERSION == 38 && HALO_PORT_NETWORK_OLDEST_JOINABLE == 29);
	assert(halo_network_joinable(43) && halo_network_joinable(41) && halo_network_joinable(40) && halo_network_joinable(39) && halo_network_joinable(38) && halo_network_joinable(36) && halo_network_joinable(34) &&
		halo_network_joinable(32) && halo_network_joinable(29));
	assert(!halo_network_joinable(28) && !halo_network_joinable(33) && !halo_network_joinable(37) &&
		!halo_network_joinable(42) && !halo_network_joinable(0) &&
		!halo_network_joinable(-1) && !halo_network_joinable(11));

	/* the answer: the first, second and last two games are offered; locked, unverified, co-op, short-invite and
	nameless ones are not */
	count = parse(answer, games, DELTA_MAXIMUM_GAMES);
	assert(count == 4);
	assert(!strcmp(games[0].invite, INVITE_A) && !strcmp(games[0].name, ". SWAT pistols"));
	assert(!strcmp(games[0].map, "hangemhigh") && !strcmp(games[0].gametype, "SWAT"));
	assert(games[0].engine == 2 && games[0].players == 26 && games[0].maximum_players == 128);
	assert(games[0].open && games[0].in_progress && games[0].version == 32 && !games[0].teams);
	/* the invite in lowercase, the name's accent a "?", its quotes kept, its newline a space-free gap, the map's
	path and family gone */
	assert(!strcmp(games[1].invite, "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"));
	assert(!strcmp(games[1].name, "Caf? \"Slayer\""));
	assert(!strcmp(games[1].map, "bloodgulch") && games[1].teams && !games[1].open && games[1].version == 29);
	assert(games[1].engine == 1 && games[1].players == 3 && games[1].maximum_players == 16);
	/* a field of the wrong type is left at its default, and the game kept */
	assert(!strcmp(games[2].name, "odd types") && games[2].players == 0 && games[2].map[0] == 0 && games[2].open);
	assert(games[2].maximum_players == 0);
	/* the map's family: the list's, else its map's @family suffix's, else none */
	assert(!strcmp(games[0].family, "xbox") && !strcmp(games[1].family, "ce") && games[2].family[0] == 0);
	assert(!strcmp(games[3].map, "wizard") && !strcmp(games[3].family, "pack"));
	/* the roster: an empty one known (a broker game), a full one read, none at all unknown */
	assert(games[0].roster_known && games[0].roster_count == 0);
	assert(games[1].roster_known && games[1].roster_count == 2);
	assert(games[1].roster[0].team == 0 && !strcmp(games[1].roster[0].name, "a"));
	assert(games[1].roster[1].team == 1 && !strcmp(games[1].roster[1].name, "b"));
	assert(!games[2].roster_known && !games[3].roster_known && games[3].roster_count == 0);
	roster_checks();

	/* no more than asked for */
	assert(parse(answer, games, 2) == 2);
	/* nothing, and the same with whitespace */
	assert(parse("{\"games\":[]}", games, 8) == 0);
	assert(parse(" \n{ \"games\" : [ ] } \n", games, 8) == 0);
	assert(parse("{\"other\":1,\"games\":[]}", games, 8) == 0);

	/* not the list */
	assert(parse("", games, 8) == -1);
	assert(parse("{}", games, 8) == -1);
	assert(parse("{\"other\":[]}", games, 8) == -1);
	assert(parse("[]", games, 8) == -1);
	assert(parse("{\"games\":{}}", games, 8) == -1);
	assert(parse("{\"games\":[}", games, 8) == -1);
	assert(parse("{\"games\":[] trailing", games, 8) == -1);
	assert(parse("{\"games\":[]} x", games, 8) == -1);
	assert(parse("{\"games\":[{\"invite\":\"" INVITE_A "\"", games, 8) == -1);
	assert(parse("{\"games\":[{\"invite\":\"" INVITE_A, games, 8) == -1);
	assert(parse("{\"games\":[1]}", games, 8) == -1);
	assert(parse("{\"games\":[{\"name\":\"\\x\"}]}", games, 8) == -1);
	assert(parse("{\"games\":[{\"name\":\"\\u12\"}]}", games, 8) == -1);
	assert(parse("<html>502 Bad Gateway</html>", games, 8) == -1);
	assert(delta_parse_games(NULL, 0, games, 8) == -1);
	assert(delta_parse_games(answer, 0, games, 8) == -1);
	assert(delta_parse_games(answer, DELTA_MAXIMUM_ANSWER + 1, games, 8) == -1);
	/* cut off anywhere, it is never read as a list (and never read past its end) */
	for (index = 0; index < (int)strlen(answer); index++)
		assert(delta_parse_games(answer, index, games, DELTA_MAXIMUM_GAMES) == -1);

	/* nested too deeply */
	memset(deep, '[', sizeof(deep) - 1);
	deep[sizeof(deep) - 1] = 0;
	{
		char text[400];

		snprintf(text, sizeof(text), "{\"games\":[{\"x\":%s}]}", deep);
		assert(parse(text, games, 8) == -1);
	}

	platform_and_tag_checks();

	/* the announcement */
	memset(&announce, 0, sizeof(announce));
	strcpy(announce.invite, INVITE_A);
	strcpy(announce.name, "Fun & games = 100%");
	strcpy(announce.map, "bloodgulch");
	announce.engine = 2;
	announce.players = 3;
	announce.maximum_players = 16;
	announce.open = 1;
	announce.teams = 0;
	announce.version = HALO_PORT_NETWORK_VERSION;
	delta_platform_key(announce.platform_key, _delta_platform_ios, 0, 0, 0);
	strcpy(announce.arch, "arm64");
	strcpy(announce.build, "0.6.14 & test=1");
	assert(delta_announce_form(form, sizeof(form), &announce) > 0);
	assert(!strcmp(form, "invite=" INVITE_A "&name=Fun%20%26%20games%20%3D%20100%25&map=bloodgulch&engine=2&players=3"
		"&maximum_players=16&open=1&version=38&teams=0&delta=0"
		"&platform_key=1401008080800b00&arch=arm64&build=0.6.14%20%26%20test%3D1&capabilities=00000000&roster="));
	{
		struct delta_announce bad = announce;
		int length = (int)strlen(form), size;

		for (size = 0; size <= length; size++)
			assert(delta_announce_form(form, size, &announce) == 0);
		assert(delta_announce_form(form, length + 1, &announce) == length);
		/* the players' names and teams are sent, last; machines, profile and stats are not */
		assert(!strstr(form, "machines=") && !strstr(form, "profile=") && !strstr(form, "stats="));
		bad = announce;
		bad.roster_count = 5;
		bad.roster[0].team = 0; strcpy(bad.roster[0].name, "Chief");
		bad.roster[1].team = -1; strcpy(bad.roster[1].name, "a & b");
		bad.roster[2].team = 1; strcpy(bad.roster[2].name, "x|y");
		bad.roster[3].team = 16; strcpy(bad.roster[3].name, "far");
		bad.roster[4].team = 15; strcpy(bad.roster[4].name, "Cortana");
		assert(delta_announce_form(form, sizeof(form), &bad) > 0);
		assert(strstr(form, "&capabilities=00000000&roster=0%3AChief%7C-1%3Aa%20%26%20b%7C15%3ACortana") &&
			strstr(form, "Cortana") + strlen("Cortana") == form + strlen(form));
		bad.roster_count = 1000;
		assert(delta_announce_form(form, sizeof(form), &bad) > 0);
		bad.roster_count = -3;
		assert(delta_announce_form(form, sizeof(form), &bad) > 0 && strstr(form, "&roster=") + 8 == form + strlen(form));
		{
			char big[DELTA_ANNOUNCE_FORM_SIZE];
			struct delta_announce full = announce;

			full.roster_count = DELTA_MAXIMUM_ROSTER;
			for (index = 0; index < DELTA_MAXIMUM_ROSTER; index++)
			{
				full.roster[index].team = 15;
				memset(full.roster[index].name, 'W', DELTA_ROSTER_NAME_SIZE);
				full.roster[index].name[DELTA_ROSTER_NAME_SIZE] = 0;
			}
			assert(delta_announce_form(big, sizeof(big), &full) > 0);
			assert(strstr(big, "15%3AWWWWWWWWWWW") && !strstr(strstr(big, "&roster="), "%7C%7C"));
			/* every field as long as it gets fits in the size given to callers */
			memset(full.invite, '#', DELTA_INVITE_DIGITS);
			memset(full.name, '#', DELTA_NAME_SIZE);
			memset(full.map, '#', DELTA_MAP_SIZE);
			memset(full.build, '#', DELTA_BUILD_SIZE);
			full.invite[DELTA_INVITE_DIGITS] = full.name[DELTA_NAME_SIZE] = full.map[DELTA_MAP_SIZE] = 0;
			full.build[DELTA_BUILD_SIZE] = 0;
			strcpy(full.arch, "arm64");
			full.engine = full.players = full.maximum_players = full.version = INT_MIN;
			full.delta = 255;
			for (index = 0; index < DELTA_MAXIMUM_ROSTER; index++)
				memset(full.roster[index].name, '#', DELTA_ROSTER_NAME_SIZE);
			assert(delta_announce_form(big, sizeof(big), &full) > 0);
		}
		assert(!delta_announce_form(NULL, sizeof(form), &announce));
		assert(!delta_announce_form(form, sizeof(form), NULL));
		memset(bad.build, 'A', sizeof(bad.build));
		assert(!delta_announce_form(form, sizeof(form), &bad));
		bad = announce; bad.build[0] = '\n';
		assert(!delta_announce_form(form, sizeof(form), &bad));
		bad = announce; bad.build[0] = (char)0x80;
		assert(!delta_announce_form(form, sizeof(form), &bad));
		bad = announce; strcpy(bad.arch, "other");
		assert(!delta_announce_form(form, sizeof(form), &bad));
		bad = announce; bad.delta = -1;
		assert(!delta_announce_form(form, sizeof(form), &bad));
		bad = announce; bad.delta = DELTA_MAJOR; bad.capabilities = 0x89abcdefu;
		assert(delta_announce_form(form, sizeof(form), &bad));
		assert(strstr(form, "&delta=1&") && strstr(form, "&capabilities=89abcdef"));
	}
	assert(delta_announce_form(form, 20, &announce) == 0);
	assert(delta_announce_form(form, 1, &announce) == 0);
	assert(delta_withdraw_form(form, sizeof(form), INVITE_A) == (int)strlen("invite=" INVITE_A));
	assert(!strcmp(form, "invite=" INVITE_A));
	assert(delta_withdraw_form(form, 10, INVITE_A) == 0);

	/* the answer to it */
	assert(delta_announce_answer("ok 150", &seconds) && seconds == 150);
	assert(delta_announce_answer("ok", &seconds) && seconds == 0);
	assert(delta_announce_answer("ok 90\n", &seconds) && seconds == 90);
	assert(!delta_announce_answer("okay", &seconds) && !delta_announce_answer("403 forbidden", &seconds));
	assert(!delta_announce_answer("", &seconds));

	/* a game still being set up (game type 0, no map) or co-op is not announced; a map is no sign of it:
	Derelict's is "carousel" and is announced as any other */
	announce.engine = 0;
	assert(!delta_announce_ready(&announce));
	memset(&state, 0, sizeof(state));
	assert(delta_announce_step(&state, &announce, 1000) == DELTA_STEP_NOTHING);
	strcpy(announce.map, "carousel");
	assert(delta_announce_step(&state, &announce, 1000) == DELTA_STEP_NOTHING);
	announce.engine = 7;
	assert(!delta_announce_ready(&announce) && delta_announce_step(&state, &announce, 1000) == DELTA_STEP_NOTHING);
	announce.engine = 2;
	announce.map[0] = 0;
	assert(!delta_announce_ready(&announce) && delta_announce_step(&state, &announce, 1000) == DELTA_STEP_NOTHING);
	strcpy(announce.map, "carousel");
	assert(delta_announce_ready(&announce) && delta_announce_step(&state, &announce, 1000) == DELTA_STEP_ANNOUNCE);
	delta_announce_done(&state, &announce, 200, 1, 1000);
	/* listed, then a moment of game type 0: left alone (not withdrawn, not announced again) */
	announce.engine = 0;
	assert(delta_announce_step(&state, &announce, 1500) == DELTA_STEP_NOTHING);
	assert(delta_announce_step(&state, &announce, 1000 + DELTA_ANNOUNCE_INTERVAL + 1) == DELTA_STEP_NOTHING);
	/* ... the game gone, or another invite: withdrawn */
	assert(delta_announce_step(&state, NULL, 1500) == DELTA_STEP_WITHDRAW);
	strcpy(announce.invite, INVITE_B);
	assert(delta_announce_step(&state, &announce, 1500) == DELTA_STEP_WITHDRAW);
	strcpy(announce.invite, INVITE_A);
	announce.engine = 2;
	strcpy(announce.map, "bloodgulch");

	/* when it goes on: nothing wanted, nothing done */
	memset(&state, 0, sizeof(state));
	assert(delta_announce_step(&state, NULL, 1000) == DELTA_STEP_NOTHING);
	/* a game wanted: announced; a failure waits, a refusal longer, and a second in a row longer still */
	assert(delta_announce_step(&state, &announce, 1000) == DELTA_STEP_ANNOUNCE);
	delta_announce_done(&state, &announce, 0, 0, 1000);
	assert(delta_announce_step(&state, &announce, 1000 + DELTA_RETRY_WAIT - 1) == DELTA_STEP_NOTHING);
	assert(delta_announce_step(&state, &announce, 1000 + DELTA_RETRY_WAIT) == DELTA_STEP_ANNOUNCE);
	delta_announce_done(&state, &announce, 403, 0, 50000);
	assert(state.failures == 2);
	assert(delta_announce_step(&state, &announce, 50000 + DELTA_REFUSED_WAIT - 1) == DELTA_STEP_NOTHING);
	assert(delta_announce_step(&state, &announce, 50000 + DELTA_REFUSED_WAIT) == DELTA_STEP_ANNOUNCE);
	for (index = 0; index < 20; index++)
		delta_announce_done(&state, &announce, 500, 0, 200000);
	assert(delta_announce_step(&state, &announce, 200000 + DELTA_RETRY_MAXIMUM) == DELTA_STEP_ANNOUNCE);
	assert(delta_announce_step(&state, &announce, 200000 + DELTA_RETRY_MAXIMUM - 1) == DELTA_STEP_NOTHING);
	/* listed: announced again at the interval, sooner when the game changed (not before the minimum), never when
	nothing changed */
	delta_announce_done(&state, &announce, 200, 1, 1000000);
	assert(state.listed && state.failures == 0 && !strcmp(state.invite, INVITE_A));
	assert(delta_announce_step(&state, &announce, 1000000 + DELTA_ANNOUNCE_INTERVAL - 1) == DELTA_STEP_NOTHING);
	assert(delta_announce_step(&state, &announce, 1000000 + DELTA_ANNOUNCE_INTERVAL) == DELTA_STEP_ANNOUNCE);
	announce.players = 4;
	assert(delta_announce_step(&state, &announce, 1000000 + DELTA_ANNOUNCE_MINIMUM - 1) == DELTA_STEP_NOTHING);
	assert(delta_announce_step(&state, &announce, 1000000 + DELTA_ANNOUNCE_MINIMUM) == DELTA_STEP_ANNOUNCE);
	/* the clock wrapping round does not stop it */
	delta_announce_done(&state, &announce, 200, 1, 0xFFFFFFFFul - 1000);
	assert(delta_announce_step(&state, &announce, 0xFFFFFFFFul - 1000 + DELTA_ANNOUNCE_INTERVAL) == DELTA_STEP_ANNOUNCE);
	/* the game gone, or on another invite: withdrawn first, whatever the wait; then the new one announced */
	assert(delta_announce_step(&state, NULL, 0xFFFFFFFFul - 1000 + 5) == DELTA_STEP_WITHDRAW);
	strcpy(announce.invite, INVITE_B);
	assert(delta_announce_step(&state, &announce, 0xFFFFFFFFul - 1000 + 5) == DELTA_STEP_WITHDRAW);
	delta_withdraw_done(&state);
	assert(!state.listed && delta_announce_step(&state, &announce, 0xFFFFFFFFul - 1000 + 5) == DELTA_STEP_ANNOUNCE);
	assert(delta_announce_step(&state, NULL, 0xFFFFFFFFul - 1000 + 5) == DELTA_STEP_NOTHING);

	printf("delta probe ok\n");
	return 0;
}
