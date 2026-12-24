/* The topics internet play's signalling asks a broker for (port/linux/src/p2p_signal.c broker_sync_topics): one
for each thing wanted, each given up when it no longer is, and asked for again on a new connection. The whole of
p2p_signal.c (tools/test_p2p_signal_topics.py hands it over as under_test.inc) runs here against a fake broker: a
socket whose sends are read back as MQTT packets and whose receives are the packets a case queues. The rest of
internet play (the tunnel, the server browser, the crypto) is stand-ins that record what they were given. */

#include "harness.h"

#include <netinet/in.h>
#include <pthread.h>
#include <stdarg.h>

/* platform.h is the Xbox SDK's declarations, which this build has not; p2p_signal.c takes these from it */
#define __HALO_LINUX_PLATFORM_H
#define WSAEWOULDBLOCK 10035
#define WSAEINPROGRESS 10036
void platform_log(const char *format, ...);

#include "under_test.inc"

/* ---------- the fake broker */

enum
{
	FAKE_SOCKET = 7,
	MAXIMUM_RECORDED = 64,
	_packet_connect = 1,
	_packet_publish = 3,
	_packet_subscribe = 8,
	_packet_unsubscribe = 10,
};

static struct
{
	unsigned long now;
	int sockets_opened, open;
	/* the CONNACK's "retain available" (MQTT 5), and whether the next receive finds the connection closed */
	int retain_available, hang_up;
	unsigned char input[4096], sent[8192];
	int input_size, sent_size;
	/* each SUBSCRIBE and UNSUBSCRIBE read back from what was sent, in order */
	struct { int subscribe; char topic[TOPIC_SIZE]; } asked[MAXIMUM_RECORDED];
	int asked_count, publishes;
	/* what the server browser was handed (p2p_lobby_slot_heard) */
	struct { char hash[64]; int size, retained; unsigned char first; } heard[MAXIMUM_RECORDED];
	int heard_count;
} fake = { 1000, 0, 0, 1 };

static void fake_queue(const unsigned char *bytes, int size)
{
	CHECK(fake.input_size + size <= (int)sizeof(fake.input), "the fake broker's input is full");
	memcpy(fake.input + fake.input_size, bytes, (size_t)size);
	fake.input_size += size;
}

/* the packets sent since the last call: the topic of each SUBSCRIBE and UNSUBSCRIBE; a CONNECT is answered */
static void fake_read_sent(void)
{
	int offset = 0;

	while (offset < fake.sent_size)
	{
		int type = fake.sent[offset] >> 4, start = offset + 1, length = 0, body;

		CHECK(get_variable(fake.sent, fake.sent_size, &start, &length) && start + length <= fake.sent_size,
			"a packet was sent whole");
		body = start;
		if (type == _packet_connect)
		{
			/* CONNACK: accepted, with MQTT 5's properties */
			unsigned char answer[] = { 0x20, 5, 0, 0, 2, _property_retain_available, (unsigned char)fake.retain_available };

			fake_queue(answer, sizeof(answer));
		}
		else if (type == _packet_subscribe || type == _packet_unsubscribe)
		{
			int topic_size;

			/* the packet identifier, MQTT 5's empty properties, then the topic after its length */
			body += 3;
			topic_size = fake.sent[body] << 8 | fake.sent[body + 1];
			CHECK(fake.asked_count < MAXIMUM_RECORDED && topic_size < TOPIC_SIZE, "a topic asked for fits");
			fake.asked[fake.asked_count].subscribe = type == _packet_subscribe;
			memcpy(fake.asked[fake.asked_count].topic, fake.sent + body + 2, (size_t)topic_size);
			fake.asked[fake.asked_count].topic[topic_size] = 0;
			fake.asked_count++;
		}
		else if (type == _packet_publish)
			fake.publishes++;
		offset = start + length;
	}
	fake.sent_size = 0;
}

/* a PUBLISH from the broker, at most once: the topic, MQTT 5's empty properties, the payload */
static void fake_publish(const char *topic, const unsigned char *payload, int size, int retained)
{
	unsigned char packet[1024];
	int topic_size = (int)strlen(topic), at = 0;

	packet[at++] = (unsigned char)(0x30 | (retained ? 1 : 0));
	at += put_variable(packet + at, 2 + topic_size + 1 + size);
	packet[at++] = (unsigned char)(topic_size >> 8);
	packet[at++] = (unsigned char)topic_size;
	memcpy(packet + at, topic, (size_t)topic_size);
	at += topic_size;
	packet[at++] = 0;
	memcpy(packet + at, payload, (size_t)size);
	fake_queue(packet, at + size);
}

/* one pass of the tunnel's thread over signalling, the broker's socket ready both ways; a while later */
static void pass(void)
{
	int sockets[1] = { FAKE_SOCKET };

	fake.now += 100;
	p2p_signal_update(sockets, fake.open, sockets, fake.open);
	fake_read_sent();
}

static void settle(void)
{
	int count;

	for (count = 0; count < 4; count++)
		pass();
}

/* how many times the topic was asked for (subscribe) or given up */
static int asked(const char *topic, int subscribe)
{
	int index, count = 0;

	for (index = 0; index < fake.asked_count; index++)
		count += fake.asked[index].subscribe == subscribe && !strcmp(fake.asked[index].topic, topic);
	return count;
}

/* ---------- stand-ins: the sockets */

int posix_socket_last_error(void) { return WSAEWOULDBLOCK; }
int posix_socket(int family, int type, int protocol) { (void)family; (void)type; (void)protocol; fake.sockets_opened++; fake.open = 1; return FAKE_SOCKET; }
int posix_socket_close(int socket) { (void)socket; fake.open = 0; fake.input_size = 0; return 0; }
int posix_socket_connect(int socket, const void *address, int length) { (void)socket; (void)address; (void)length; return 0; }
int posix_socket_set_nonblocking(int socket, int nonblocking) { (void)socket; (void)nonblocking; return 0; }

int posix_socket_send(int socket, const void *buffer, int length, int flags)
{
	(void)socket; (void)flags;
	CHECK(fake.sent_size + length <= (int)sizeof(fake.sent), "the fake broker's record of sends is full");
	memcpy(fake.sent + fake.sent_size, buffer, (size_t)length);
	fake.sent_size += length;
	return length;
}

int posix_socket_recv(int socket, void *buffer, int length, int flags)
{
	int size = fake.input_size < length ? fake.input_size : length;

	(void)socket; (void)flags;
	if (fake.hang_up)
	{
		fake.hang_up = 0;
		return 0;
	}
	if (!size)
		return -1;
	memcpy(buffer, fake.input, (size_t)size);
	memmove(fake.input, fake.input + size, (size_t)(fake.input_size - size));
	fake.input_size -= size;
	return size;
}

void posix_random_bytes(void *buffer, posix_ulong size) { memset(buffer, 0x5a, size); }

/* ---------- stand-ins: the settings, the tunnel, the crypto and the server browser */

void platform_log(const char *format, ...) { (void)format; }
const char *config_string(const char *name) { (void)name; return "/brokers.txt"; }
void config_folder(char *path, size_t size) { (void)size; path[0] = 0; }

char *config_file_read(const char *path, size_t *size)
{
	static const char list[] = "broker.test:1883\n";
	char *text = malloc(sizeof(list));

	(void)path;
	memcpy(text, list, sizeof(list));
	*size = sizeof(list) - 1;
	return text;
}

pthread_mutex_t p2p_lock = PTHREAD_MUTEX_INITIALIZER;
static unsigned char own_key[P2P_KEY_SIZE] = { 1 }, own_identifier[P2P_IDENTIFIER_SIZE] = { 2 };

unsigned long p2p_now(void) { return fake.now; }
unsigned long p2p_resolve(const char *host) { (void)host; return 0x0100007f; }
const unsigned char *p2p_public_key(void) { return own_key; }
const unsigned char *p2p_identifier(void) { return own_identifier; }
void p2p_key_hash(const unsigned char *key, unsigned char *hash) { memcpy(hash, key, P2P_KEY_HASH_SIZE); }
void p2p_identifier_from_hash(const unsigned char *hash, unsigned char *identifier) { memcpy(identifier, hash, P2P_IDENTIFIER_SIZE); }
void p2p_webrtc_new_request(void) {}

void p2p_hex(const unsigned char *bytes, int size, char *text)
{
	int index;

	for (index = 0; index < size; index++)
		snprintf(text + 2 * index, 3, "%02x", bytes[index]);
	text[2 * size] = 0;
}

void p2p_lobby_slot_topic(const unsigned char *key_hash, char *topic, int size)
{
	char text[2 * P2P_KEY_HASH_SIZE + 1];

	p2p_hex(key_hash, P2P_KEY_HASH_SIZE, text);
	snprintf(topic, (size_t)size, "%s%s", P2P_LOBBY_SLOT_PREFIX, text);
}

void p2p_lobby_slot_heard(const char *hash_text, const unsigned char *payload, int size, int retained)
{
	CHECK(fake.heard_count < MAXIMUM_RECORDED, "the record of listings heard is full");
	snprintf(fake.heard[fake.heard_count].hash, sizeof(fake.heard[0].hash), "%s", hash_text);
	fake.heard[fake.heard_count].size = size;
	fake.heard[fake.heard_count].retained = retained;
	fake.heard[fake.heard_count].first = size ? payload[0] : 0;
	fake.heard_count++;
}

/* (a digest that differs for each label and token: topics must not collide) */
void p2p_sha256(const void *data, int size, unsigned char *digest)
{
	const unsigned char *bytes = data;
	unsigned int hash = 2166136261u;
	int index;

	for (index = 0; index < size; index++)
		hash = (hash ^ bytes[index]) * 16777619u;
	for (index = 0; index < P2P_SHA256_SIZE; index++)
	{
		hash = hash * 16777619u + 1;
		digest[index] = (unsigned char)(hash >> 16);
	}
}

/* (sealing here is a copy behind an empty nonce and tag: nothing in these cases opens a message) */
int p2p_seal(const unsigned char *key, const void *message, int size, unsigned char *sealed)
{
	(void)key;
	memset(sealed, 0, P2P_SEAL_OVERHEAD);
	memcpy(sealed + P2P_SEAL_OVERHEAD, message, (size_t)size);
	return size + P2P_SEAL_OVERHEAD;
}

int p2p_open(const unsigned char *key, const unsigned char *sealed, int size, unsigned char *plaintext)
{
	(void)key; (void)sealed; (void)size; (void)plaintext;
	return -1;
}

int p2p_equal(const void *first, const void *second, int size) { return !memcmp(first, second, (size_t)size); }
int p2p_shared_secret(const unsigned char *public_key, unsigned char *shared) { (void)public_key; (void)shared; return 0; }

/* (no machine answers in these cases: the tunnel is never offered a peer) */
int p2p_peer_offered(const unsigned char *identifier, const unsigned char *public_key, const unsigned char *secret,
	const struct p2p_candidate *candidates, int count, const struct p2p_webrtc *webrtc, int offered)
{
	(void)identifier; (void)public_key; (void)secret; (void)candidates; (void)count; (void)webrtc; (void)offered;
	return 0;
}

int p2p_peer_reoffered(const unsigned char *identifier, const unsigned char *secret,
	const struct p2p_candidate *candidates, int count, const struct p2p_webrtc *webrtc)
{
	(void)identifier; (void)secret; (void)candidates; (void)count; (void)webrtc;
	return 0;
}

int p2p_peer_turned_away(const unsigned char *identifier, int is_host) { (void)identifier; (void)is_host; return 0; }
int p2p_webrtc_ready(void) { return 1; }

int p2p_webrtc_describe(const unsigned char *identifier, int proven, struct p2p_webrtc *local,
	struct p2p_candidate *candidates, int maximum_count)
{
	(void)identifier; (void)proven; (void)candidates; (void)maximum_count;
	memset(local, 0, sizeof(*local));
	return 0;
}

void p2p_identifier_for(const unsigned char *public_key, unsigned char *identifier) { memcpy(identifier, public_key, P2P_IDENTIFIER_SIZE); }

void p2p_hmac_sha256(const unsigned char *key, int key_size, const void *data, int size, unsigned char *digest)
{
	unsigned char both[P2P_SHA256_SIZE];

	p2p_sha256(data, size, digest);
	p2p_sha256(key, key_size, both);
	both[0] ^= digest[0];
	p2p_sha256(both, sizeof(both), digest);
}

void p2p_code_heard(const unsigned char *payload, int size) { (void)payload; (void)size; }
void p2p_lobby_query_heard(void) {}

/* ---------- the cases */

static const unsigned char host_a[P2P_KEY_HASH_SIZE] = { 0xa1, 0xa2, 0xa3 }, host_b[P2P_KEY_HASH_SIZE] = { 0xb1, 0xb2 };
static const unsigned char token[P2P_TOKEN_SIZE] = { 9 };
static const unsigned char listing[40] = { 'H', 'L', 1 };

static void slot_of(const unsigned char *hash, char *topic)
{
	p2p_lobby_slot_topic(hash, topic, TOPIC_SIZE);
}

static void connect_to_broker(void)
{
	p2p_signal_start();
	settle();
	CHECK(p2p_signal_connected(), "the fake broker took the connection");
}

/* a join asks the broker for the host's slot, and what comes on it reaches the server browser's watch */
static void case_join_slot(void)
{
	char slot[TOPIC_SIZE];

	slot_of(host_a, slot);
	connect_to_broker();
	p2p_signal_join(host_a, token);
	settle();
	CHECK(asked(signalling.join_topic, 1) == 1, "joining asks for the answers' topic");
	CHECK(asked(slot, 1) == 1, "joining asks for the host's slot %s (asked %d times)", slot, asked(slot, 1));
	/* the retained listing the broker holds, then a live one (a tombstone, a newer invite, another version: the
	server browser tells them apart, tools/p2p_lobby_check.c) */
	fake_publish(slot, listing, sizeof(listing), 1);
	fake_publish(slot, listing, sizeof(listing), 0);
	settle();
	CHECK(fake.heard_count == 2, "both listings on the host's slot were handed on (%d)", fake.heard_count);
	CHECK(!strcmp(fake.heard[0].hash, slot + sizeof(P2P_LOBBY_SLOT_PREFIX) - 1) && fake.heard[0].size == (int)sizeof(listing) &&
		fake.heard[0].first == 'H' && fake.heard[0].retained == 1 && fake.heard[1].retained == 0,
		"each as it came: the slot's hash, the payload, and whether the broker had kept it");
}

/* the join over (the host reached, or given up): the slot is given up; a join of another host moves to its slot */
static void case_join_ends(void)
{
	char slot_a[TOPIC_SIZE], slot_b[TOPIC_SIZE];

	slot_of(host_a, slot_a);
	slot_of(host_b, slot_b);
	connect_to_broker();
	p2p_signal_join(host_a, token);
	settle();
	p2p_signal_join(host_b, token);
	settle();
	CHECK(asked(slot_a, 0) == 1 && asked(slot_b, 1) == 1, "a join of another host gives up the first's slot for its own");
	p2p_signal_stop_joining();
	settle();
	CHECK(asked(slot_b, 0) == 1 && asked(slot_b, 1) == 1, "the join over, its host's slot is given up, once");
	CHECK(asked(slot_a, 1) == 1 && asked(slot_a, 0) == 1, "and the first host's is not asked for again");
}

/* a broker that keeps no retained messages has no listing to give: its slot is not asked for */
static void case_no_retain(void)
{
	char slot[TOPIC_SIZE];

	slot_of(host_a, slot);
	fake.retain_available = 0;
	connect_to_broker();
	p2p_signal_join(host_a, token);
	settle();
	CHECK(asked(signalling.join_topic, 1) == 1 && asked(slot, 1) == 0, "no slot is asked of a broker without retained messages");
}

/* the connection lost while joining: the new one is asked for the slot again */
static void case_reconnect(void)
{
	char slot[TOPIC_SIZE];
	int count;

	slot_of(host_a, slot);
	connect_to_broker();
	p2p_signal_join(host_a, token);
	settle();
	fake.hang_up = 1;
	pass();
	CHECK(!p2p_signal_connected(), "the broker hung up");
	for (count = 0; count < 200 && !p2p_signal_connected(); count++)
		pass();
	settle();
	CHECK(fake.sockets_opened == 2 && p2p_signal_connected(), "and was reached again");
	CHECK(asked(slot, 1) == 2 && asked(slot, 0) == 0, "the host's slot is asked of the new connection (%d)", asked(slot, 1));
}

/* the server browser open as well: every slot and the host's own are both asked for, and closing the browser or
ending the join gives up only its own */
static void case_browsing(void)
{
	char slot[TOPIC_SIZE];

	slot_of(host_a, slot);
	connect_to_broker();
	p2p_signal_lobby_topics(0, 1);
	p2p_signal_join(host_a, token);
	settle();
	CHECK(asked(P2P_LOBBY_SLOT_PREFIX "+", 1) == 1 && asked(slot, 1) == 1, "browsing and joining ask for every slot and the host's");
	p2p_signal_stop_joining();
	settle();
	CHECK(asked(slot, 0) == 1 && asked(P2P_LOBBY_SLOT_PREFIX "+", 0) == 0, "the join over, the browser keeps every slot");
}

/* the class: whatever is wanted at once, each topic is asked for once, and all are given up after. One topic for
each of broker_sync_topics's wants (NUMBER_OF_TOPICS): a want with no room in the list is a topic never asked for */
static void case_every_topic(void)
{
	int index, other;

	connect_to_broker();
	p2p_signal_host(token);
	p2p_signal_lobby_topics(1, 1);
	p2p_signal_code_join("hceu/3/code/0123");
	p2p_signal_join(host_a, token);
	settle();
	CHECK(fake.asked_count == NUMBER_OF_TOPICS, "hosting, listed, browsing, looking up a code and joining ask for "
		"%d topics, of %d there are", fake.asked_count, NUMBER_OF_TOPICS);
	for (index = 0; index < fake.asked_count; index++)
	{
		CHECK(fake.asked[index].subscribe, "each is a subscription");
		for (other = 0; other < index; other++)
			CHECK(strcmp(fake.asked[index].topic, fake.asked[other].topic), "each topic once: %s", fake.asked[index].topic);
	}
	p2p_signal_stop_hosting();
	p2p_signal_lobby_topics(0, 0);
	p2p_signal_code_join("");
	p2p_signal_stop_joining();
	settle();
	CHECK(fake.asked_count == 2 * NUMBER_OF_TOPICS, "and all are given up after (%d asked and given up)", fake.asked_count);
	for (index = NUMBER_OF_TOPICS; index < fake.asked_count; index++)
		CHECK(!fake.asked[index].subscribe && asked(fake.asked[index].topic, 1) == 1, "each one that was asked for");
}

int main(int argc, char **argv)
{
	const char *name = argc > 1 ? argv[1] : "";

	if (!strcmp(name, "join-slot"))
		case_join_slot();
	else if (!strcmp(name, "join-ends"))
		case_join_ends();
	else if (!strcmp(name, "no-retain"))
		case_no_retain();
	else if (!strcmp(name, "reconnect"))
		case_reconnect();
	else if (!strcmp(name, "browsing"))
		case_browsing();
	else if (!strcmp(name, "every-topic"))
		case_every_topic();
	else
	{
		fprintf(stderr, "unknown case %s\n", name);
		return 2;
	}
	return 0;
}
