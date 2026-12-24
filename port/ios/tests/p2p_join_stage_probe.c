/* The stages a join by invite logs and Direct Link shows, over the port's own
update_joining, join_stage and p2p_join_stage; the clock, the brokers and the
host's answer are the probe's. */
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "p2p_internal.h"

#define HALO_PORT_NETWORK_VERSION 38
#define CHECK(condition) \
	do { if (!(condition)) { fprintf(stderr, "%s:%d: %s\n", __func__, __LINE__, #condition); exit(1); } } while (0)

enum
{
	JOIN_TIMEOUT = /* JOIN_TIMEOUT */,
};
struct peer { int is_host, connected; };
static struct
{
	int join_requested, joining, join_over, join_failed, join_shown, join_answered, join_punch_failures;
	int join_local_refused, join_stage, stun_started;
	unsigned long join_time, join_begin_time, join_broker_time;
	unsigned char join_host[P2P_IDENTIFIER_SIZE], join_host_hash[P2P_KEY_HASH_SIZE], join_token[P2P_TOKEN_SIZE];
	unsigned char reaching[4];
} p2p;
static unsigned long clock_now;
static int broker_connected;
static char log_text[4096];

unsigned long p2p_now(void) { return clock_now; }
static int elapsed(unsigned long since, unsigned long time)
{
	return (unsigned int)(p2p_now() - since) >= (unsigned int)time;
}
/* fake: keeps the log, whose lines the cases check */
void platform_log(const char *format, ...)
{
	size_t length = strlen(log_text);
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(log_text + length, sizeof(log_text) - length, format, arguments);
	va_end(arguments);
}
static int halo_network_version_joinable(unsigned version, unsigned host_version) { return version == host_version; }
static int stun_settled(void) { return 1; }
int p2p_webrtc_ready(void) { return 1; }
void p2p_hex(const unsigned char *bytes, int size, char *text) { (void)bytes, (void)size, text[0] = 0; }
void p2p_signal_start(void) {}
void p2p_signal_join(const unsigned char *hash, const unsigned char *token) { (void)hash, (void)token; }
void p2p_signal_stop_joining(void) {}
int p2p_signal_connected(void) { return broker_connected; }
int p2p_signal_brokers_failed(int *brokers) { *brokers = 2; return 0; }
int p2p_lobby_watched(int *version) { *version = 0; return P2P_WATCH_NONE; }
static struct peer *find_peer(const unsigned char *identifier) { (void)identifier; return NULL; }

/* PRODUCTION_FUNCTIONS */

/* a broker is reached 0.3 s into a join, at this time of the clock */
static void join_at(unsigned long reached)
{
	unsigned long passed;

	memset(&p2p, 0, sizeof(p2p));
	log_text[0] = 0;
	broker_connected = 0;
	clock_now = (unsigned int)(reached - 300);
	p2p.join_shown = p2p.join_requested = 1;
	p2p.join_begin_time = clock_now;
	update_joining();
	update_joining();
	CHECK(p2p.join_stage == P2P_JOIN_STARTING);
	broker_connected = 1;
	clock_now = reached;
	update_joining();
	CHECK(p2p.join_stage == P2P_JOIN_ASKING);
	for (passed = 1; passed < P2P_JOIN_ANSWER_WAIT; passed += 499)
	{
		clock_now = (unsigned int)(reached + passed);
		update_joining();
		CHECK(p2p.join_stage == P2P_JOIN_ASKING);
	}
	CHECK(!strstr(log_text, "no answer"));
	/* (a host that does not answer is still told of, in its time) */
	clock_now = (unsigned int)(reached + P2P_JOIN_ANSWER_WAIT + 1);
	update_joining();
	CHECK(p2p.join_stage == P2P_JOIN_NOT_FOUND && strstr(log_text, "no answer"));
}

int main(void)
{
	join_at(100000);
	join_at(100001);
	/* (the clock wraps to 0, which stands for no time) */
	join_at(0);
	join_at(0xFFFFFFFEUL);
	return 0;
}
