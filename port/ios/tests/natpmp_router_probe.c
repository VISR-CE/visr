/* A forwarding asked of a stand-in router over a socket pair
(port/ios/host/host_natpmp.c's map_udp_over): an address the internet reaches
is taken; a private one (another NAT beyond the router) is refused with a
reason, NAT-PMP's before a mapping is made and PCP's with the mapping it came
with removed. A mapping answered with external port 0 is refused too.

A renewal the router answers with another external port replaces the mapping
(forward_udp_over, stop_forwarding_udp_over): a stop that names the old port
removes nothing, and one that names the new port removes it. */

#include "../host/host_natpmp.c"

#include <assert.h>
#include <pthread.h>

struct router
{
	int fd;
	int speaks; /* 1 NAT-PMP, 2 PCP */
	unsigned char address[4];
	int no_port; /* answers a mapping with external port 0 */
	int gives_port; /* answers a mapping with this external port (0: the one asked for) */
	int mappings, removals;
};

static void *run_router(void *context)
{
	struct router *router = context;
	unsigned char packet[1100];
	ssize_t size;

	while ((size = recv(router->fd, packet, sizeof(packet), 0)) > 1)
	{
		if (packet[0] == 0 && router->speaks == 2)
		{
			static const unsigned char unsupported[12] = { 0, 128, 0, 1 };

			send(router->fd, unsupported, sizeof(unsupported), 0);
		}
		else if (packet[0] == 0 && packet[1] == 0)
		{
			unsigned char answer[12] = { 0, 128 };

			memcpy(answer + 8, router->address, 4);
			send(router->fd, answer, sizeof(answer), 0);
		}
		else if (packet[0] == 0)
		{
			unsigned char answer[16] = { 0, 129 };

			if (packet[8] | packet[9] | packet[10] | packet[11])
				router->mappings++;
			else
				router->removals++;
			memcpy(answer + 8, packet + 4, 8);
			if (router->gives_port && (packet[8] | packet[9] | packet[10] | packet[11]))
			{
				answer[10] = (unsigned char)(router->gives_port >> 8);
				answer[11] = (unsigned char)router->gives_port;
			}
			if (router->no_port)
				answer[10] = answer[11] = 0;
			send(router->fd, answer, sizeof(answer), 0);
		}
		else
		{
			unsigned char lifetime[4];

			memcpy(lifetime, packet + 4, 4);
			if (lifetime[0] | lifetime[1] | lifetime[2] | lifetime[3])
				router->mappings++;
			else
				router->removals++;
			packet[1] |= 0x80;
			packet[3] = 0;
			if (router->gives_port && (lifetime[0] | lifetime[1] | lifetime[2] | lifetime[3]))
			{
				packet[42] = (unsigned char)(router->gives_port >> 8);
				packet[43] = (unsigned char)router->gives_port;
			}
			if (router->no_port && (lifetime[0] | lifetime[1] | lifetime[2] | lifetime[3]))
				packet[42] = packet[43] = 0;
			memset(packet + 44, 0, 10);
			packet[54] = packet[55] = 0xFF;
			memcpy(packet + 56, router->address, 4);
			send(router->fd, packet, (size_t)size, 0);
		}
	}
	return NULL;
}

static int ask_router(struct router *router, uint32_t *address, char *error, int error_size)
{
	pthread_t thread;
	int fds[2], method, mapped;
	uint16_t port = 0;
	uint32_t lifetime = 0;

	assert(socketpair(AF_UNIX, SOCK_DGRAM, 0, fds) == 0);
	router->fd = fds[1];
	assert(pthread_create(&thread, NULL, run_router, router) == 0);
	*address = 0;
	mapped = map_udp_over(fds[0], htonl(0x7F000001), 12345, 12345, address, &port, &lifetime, &method, error,
		error_size);
	assert(method == router->speaks);
	assert(!mapped || (port == 12345 && lifetime == NATPMP_LIFETIME));
	/* (a datagram of one byte ends the router's thread) */
	assert(send(fds[0], "", 1, 0) == 1);
	pthread_join(thread, NULL);
	close(fds[0]);
	close(fds[1]);
	return mapped;
}

/* hosting's forwarding through a renewal the router moves to another port,
then the stops p2p.c makes */
static void renewal_on_another_port(int speaks)
{
	struct router router = { .speaks = speaks, .address = { 203, 0, 113, 7 } };
	pthread_t thread;
	int fds[2], method;
	uint16_t port = 0;
	uint32_t address = 0, lifetime = 0, client = htonl(0x7F000001);
	char error[160] = "";

	assert(socketpair(AF_UNIX, SOCK_DGRAM, 0, fds) == 0);
	router.fd = fds[1];
	assert(pthread_create(&thread, NULL, run_router, &router) == 0);
	assert(forward_udp_over(fds[0], client, 12345, 12345, &address, &port, &lifetime, &method, error, sizeof(error)));
	assert(port == 12345 && router.mappings == 1 && router.removals == 0);
	router.gives_port = 23456;
	assert(forward_udp_over(fds[0], client, 12345, 12345, &address, &port, &lifetime, &method, error, sizeof(error)));
	assert(port == 23456 && router.mappings == 2 && router.removals == 0);
	/* (the port before the renewal: the router dropped it, and the mapping
	made in its place stays) */
	stop_forwarding_udp_over(fds[0], client, 12345);
	assert(router.removals == 0 && forwarding_held_at(23456));
	/* (a renewal after it is still one mapping, not a second) */
	assert(forward_udp_over(fds[0], client, 12345, 23456, &address, &port, &lifetime, &method, error, sizeof(error)));
	assert(port == 23456 && router.mappings == 3 && router.removals == 0);
	/* (hosting over: the port held goes, once) */
	stop_forwarding_udp_over(fds[0], client, 23456);
	assert(router.removals == 1 && !forwarding_held_at(23456));
	stop_forwarding_udp_over(fds[0], client, 23456);
	assert(router.removals == 1);
	/* (the tunnel's socket on another port: the older port's mapping goes) */
	router.gives_port = 0;
	assert(forward_udp_over(fds[0], client, 12345, 12345, &address, &port, &lifetime, &method, error, sizeof(error)));
	assert(forward_udp_over(fds[0], client, 12346, 12346, &address, &port, &lifetime, &method, error, sizeof(error)));
	assert(port == 12346 && router.removals == 2 && forwarding_held_at(12346));
	stop_forwarding_udp_over(fds[0], client, 12346);
	assert(router.removals == 3);
	assert(send(fds[0], "", 1, 0) == 1);
	pthread_join(thread, NULL);
	close(fds[0]);
	close(fds[1]);
}

int main(void)
{
	static const struct
	{
		unsigned char address[4];
		int private_one;
	} cases[] = {
		{ { 203, 0, 113, 7 }, 0 }, { { 9, 255, 255, 255 }, 0 }, { { 11, 0, 0, 0 }, 0 }, { { 100, 63, 255, 255 }, 0 },
		{ { 100, 128, 0, 0 }, 0 }, { { 172, 15, 0, 1 }, 0 }, { { 172, 32, 0, 1 }, 0 }, { { 192, 167, 0, 1 }, 0 },
		{ { 223, 255, 255, 1 }, 0 }, { { 0, 0, 0, 0 }, 1 }, { { 10, 0, 0, 2 }, 1 }, { { 100, 64, 0, 1 }, 1 },
		{ { 100, 127, 255, 254 }, 1 }, { { 127, 0, 0, 1 }, 1 }, { { 169, 254, 1, 1 }, 1 }, { { 172, 16, 0, 1 }, 1 },
		{ { 172, 31, 255, 1 }, 1 }, { { 192, 168, 0, 2 }, 1 }, { { 240, 0, 0, 1 }, 1 },
	};
	unsigned int index;
	int speaks;

	for (index = 0; index < sizeof(cases) / sizeof(*cases); index++)
	{
		for (speaks = 1; speaks <= 2; speaks++)
		{
			struct router router = { .speaks = speaks };
			uint32_t address, expected;
			char error[160] = "";
			int mapped;

			memcpy(router.address, cases[index].address, 4);
			memcpy(&expected, cases[index].address, 4);
			mapped = ask_router(&router, &address, error, sizeof(error));
			assert(mapped == !cases[index].private_one);
			if (mapped)
			{
				assert(address == expected && !*error && router.mappings == 1 && router.removals == 0);
			}
			else
			{
				assert(address == 0 && strstr(error, "another NAT"));
				assert(router.mappings == (speaks == 2) && router.removals == (speaks == 2));
			}
		}
	}
	for (speaks = 1; speaks <= 2; speaks++)
	{
		struct router router = { .speaks = speaks, .address = { 203, 0, 113, 7 }, .no_port = 1 };
		uint32_t address;
		char error[160] = "";

		assert(!ask_router(&router, &address, error, sizeof(error)));
		assert(address == 0 && strstr(error, "no external port"));
		assert(router.mappings == 1 && router.removals == (speaks == 2));
	}
	for (speaks = 1; speaks <= 2; speaks++)
		renewal_on_another_port(speaks);
	puts("PASS: a router's forwarding is taken only with an address the internet reaches and a port");
	return 0;
}
