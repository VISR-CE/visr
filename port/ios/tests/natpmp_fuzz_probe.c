/* A router's answers read from hostile bytes (port/ios/host/host_natpmp_packets.c):
each kind of answer cut to every length and with its bytes changed at random,
each held in a block of exactly its size so that the address and undefined
behavior sanitizers halt on any read past the end. An answer taken as a
success must be whole and must be the request's own. The changes come from a
fixed seed, so a failure repeats. Run by tools/ios_test.py. */
#include "host_natpmp.h"

#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define INTERNAL_PORT 12345
#define ROUNDS 200000

static uint32_t state = 0x2545F491u;

static uint32_t draw(void)
{
	state ^= state << 13;
	state ^= state >> 17;
	state ^= state << 5;
	return state;
}

static const unsigned char nonce[PCP_NONCE_SIZE] = { 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12 };

static uint16_t read16(const unsigned char *bytes)
{
	return (uint16_t)(bytes[0] << 8 | bytes[1]);
}

/* reads one answer every way it can be read; returns how many readers took it */
static int read_answer(const unsigned char *bytes, int size)
{
	/* (the block is the answer's size exactly, and is never empty) */
	unsigned char *packet = malloc(size > 0 ? (size_t)size : 1);
	uint32_t address = 0, lifetime = 0;
	uint16_t port = 0;
	int result = -1, taken = 0;

	assert(packet);
	if (size > 0)
		memcpy(packet, bytes, (size_t)size);
	if (natpmp_address_response(packet, size, &result, &address))
	{
		taken++;
		assert(size >= 4 && result == read16(packet + 2));
		assert(result != NATPMP_SUCCESS || size >= NATPMP_ADDRESS_RESPONSE_SIZE);
	}
	result = -1;
	if (natpmp_map_response(packet, size, INTERNAL_PORT, &result, &port, &lifetime))
	{
		taken++;
		assert(size >= 4 && result == read16(packet + 2));
		assert(result != NATPMP_SUCCESS ||
			(size >= NATPMP_MAP_RESPONSE_SIZE && read16(packet + 8) == INTERNAL_PORT && port == read16(packet + 10)));
	}
	result = -1;
	if (pcp_map_response(packet, size, nonce, INTERNAL_PORT, &result, &port, &address, &lifetime))
	{
		taken++;
		assert(size >= 4 && result >= 0);
		/* (a mapping is this request's: its nonce, its protocol, its port) */
		assert(result != PCP_SUCCESS || (size >= PCP_MAP_SIZE && !memcmp(packet + 24, nonce, PCP_NONCE_SIZE) &&
			packet[36] == 17 && read16(packet + 40) == INTERNAL_PORT && port == read16(packet + 42)));
	}
	free(packet);
	return taken;
}

int main(void)
{
	static const unsigned char address_answer[NATPMP_ADDRESS_RESPONSE_SIZE] = { 0, 128, 0, 0, 0, 0, 0, 9, 203, 0, 113, 7 };
	static const unsigned char map_answer[NATPMP_MAP_RESPONSE_SIZE] = { 0, 129, 0, 0, 0, 0, 0, 9, 0x30, 0x39, 0x30, 0x3A, 0, 0,
		0x0E, 0x10 };
	unsigned char pcp_answer[PCP_MAP_SIZE] = { 2, 0x81, 0, 0, 0, 0, 0x0E, 0x10 };
	unsigned char changed[PCP_MAP_SIZE + 8];
	const unsigned char *seeds[3];
	int sizes[3], seed, size, round, taken = 0;

	memcpy(pcp_answer + 24, nonce, PCP_NONCE_SIZE);
	pcp_answer[36] = 17;
	pcp_answer[40] = 0x30, pcp_answer[41] = 0x39, pcp_answer[42] = 0x30, pcp_answer[43] = 0x3A;
	pcp_answer[54] = 0xFF, pcp_answer[55] = 0xFF;
	pcp_answer[56] = 203, pcp_answer[57] = 0, pcp_answer[58] = 113, pcp_answer[59] = 7;
	seeds[0] = address_answer, sizes[0] = (int)sizeof(address_answer);
	seeds[1] = map_answer, sizes[1] = (int)sizeof(map_answer);
	seeds[2] = pcp_answer, sizes[2] = (int)sizeof(pcp_answer);

	/* whole answers are each taken by their own reader */
	assert(read_answer(address_answer, sizeof(address_answer)) == 1);
	/* (PCP's reader takes a NAT-PMP mapping answer too, as "unsupported version") */
	assert(read_answer(map_answer, sizeof(map_answer)) == 2);
	assert(read_answer(pcp_answer, sizeof(pcp_answer)) == 1);

	/* every length of every answer, and of each with a refusal's result */
	for (seed = 0; seed < 3; seed++)
	{
		for (size = 0; size <= sizes[seed]; size++)
		{
			memcpy(changed, seeds[seed], (size_t)sizes[seed]);
			read_answer(changed, size);
			changed[3] = 3;
			read_answer(changed, size);
		}
	}
	/* bytes changed at random, at random lengths, some longer than an answer */
	for (round = 0; round < ROUNDS; round++)
	{
		int changes = 1 + (int)(draw() % 4);

		seed = (int)(draw() % 3);
		memset(changed, 0, sizeof(changed));
		memcpy(changed, seeds[seed], (size_t)sizes[seed]);
		while (changes--)
		{
			int at = (int)(draw() % sizeof(changed));

			changed[at] = draw() & 1 ? (unsigned char)draw() : (unsigned char)(changed[at] ^ (1u << (draw() % 8)));
		}
		size = draw() % 4 ? (int)(draw() % (sizeof(changed) + 1)) : sizes[seed];
		taken += read_answer(changed, size);
	}
	/* (the changes leave many answers readable: the readers were exercised past their first check) */
	assert(taken > ROUNDS / 20);
	printf("natpmp-fuzz-probe: ok (%d of %d changed answers taken)\n", taken, ROUNDS);
	return 0;
}
