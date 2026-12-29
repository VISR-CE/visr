/* debug.savings_counters' pure parts (port/linux/src/savings_counters.h; tools/test_savings_counters.py runs this):
the decal draw counts against a plain reference over random lists, the caster and snapshot rules case by case, and
the registers a vertex program can read. */
#include <stdio.h>
#include <stdlib.h>

#include "../../linux/src/savings_counters.h"

static int failures = 0;

#define CHECK(condition) \
	do \
	{ \
		if (!(condition)) \
		{ \
			printf("FAILED line %d: %s\n", __LINE__, #condition); \
			failures++; \
		} \
	} while (0)

static unsigned long state = 0x2545f491UL;

static unsigned long next(unsigned long below)
{
	state = (state * 1664525UL + 1013904223UL) & 0xffffffffUL;
	return ((state >> 8) & 0xffffffUL) % below;
}

enum { MAXIMUM_DECALS = 2000, BLENDS = 4 };

struct decal
{
	uint32_t texture;
	int blend; /* 1 and 2 are the sortable ones */
};

static int sortable(int blend)
{
	return blend == 1 || blend == 2;
}

/* today's draws, the plain way: a draw for each change of texture or blend, and for each 256 in a row */
static unsigned long reference_today(const struct decal *decals, unsigned long count)
{
	unsigned long index, draws = 0, batch = 0;

	for (index = 0; index < count; index++)
	{
		if (!index || decals[index].texture != decals[index - 1].texture || decals[index].blend != decals[index - 1].blend ||
			batch == SAVINGS_DECAL_BATCH)
		{
			draws++;
			batch = 0;
		}
		batch++;
	}
	return draws;
}

/* the sorted draws, the plain way: each maximal run of sortable decals is drawn as one batch list per distinct
texture and blend; the others are drawn as today */
static unsigned long reference_sorted(const struct decal *decals, unsigned long count)
{
	unsigned long index = 0, draws = 0;

	while (index < count)
	{
		unsigned long end = index, a, b;

		if (!sortable(decals[index].blend))
		{
			unsigned long batch = 0;

			/* (a run of unsortable decals: today's rule, starting a draw at its first) */
			for (end = index; end < count && !sortable(decals[end].blend); end++)
			{
				if (end == index || decals[end].texture != decals[end - 1].texture ||
					decals[end].blend != decals[end - 1].blend || batch == SAVINGS_DECAL_BATCH)
				{
					draws++;
					batch = 0;
				}
				batch++;
			}
			index = end;
			continue;
		}
		while (end < count && sortable(decals[end].blend))
			end++;
		for (a = index; a < end; a++)
		{
			unsigned long same = 0;
			int first = 1;

			for (b = index; b < a; b++)
				if (decals[b].texture == decals[a].texture && decals[b].blend == decals[a].blend)
					first = 0;
			if (!first)
				continue;
			for (b = a; b < end; b++)
				if (decals[b].texture == decals[a].texture && decals[b].blend == decals[a].blend)
					same++;
			draws += (same + SAVINGS_DECAL_BATCH - 1) / SAVINGS_DECAL_BATCH;
		}
		index = end;
	}
	return draws;
}

static void decal_checks(void)
{
	static struct decal decals[MAXIMUM_DECALS];
	struct savings_decal_run run;
	unsigned long round, index;

	/* the case the counter is for: two textures alternating are a draw each today and two draws sorted */
	memset(&run, 0, sizeof(run));
	for (index = 0; index < 100; index++)
		savings_decal_note(&run, (uint32_t)(index & 1), (int)(1 + (index & 1)), 1);
	savings_decal_end(&run);
	CHECK(run.decals == 100 && run.draws_today == 100 && run.draws_sorted == 2);

	/* an unsortable decal between them is a barrier: nothing moves across it */
	memset(&run, 0, sizeof(run));
	savings_decal_note(&run, 7, 1, 1);
	savings_decal_note(&run, 8, 1, 1);
	savings_decal_note(&run, 7, 0, 0);
	savings_decal_note(&run, 7, 1, 1);
	savings_decal_note(&run, 8, 1, 1);
	savings_decal_end(&run);
	CHECK(run.draws_today == 5 && run.draws_sorted == 5);

	/* one texture, 600 decals: three batches either way */
	memset(&run, 0, sizeof(run));
	for (index = 0; index < 600; index++)
		savings_decal_note(&run, 3, 2, 1);
	savings_decal_end(&run);
	CHECK(run.draws_today == 3 && run.draws_sorted == 3);

	/* an ended list starts the next one's first draw, and the totals carry on */
	savings_decal_note(&run, 3, 2, 1);
	savings_decal_end(&run);
	CHECK(run.draws_today == 4 && run.draws_sorted == 4 && run.decals == 601);

	/* random lists against the references; few enough textures that none is forgotten */
	for (round = 0; round < 400; round++)
	{
		unsigned long count = 1 + next(MAXIMUM_DECALS - 1), textures = 1 + next(12), stickiness = 1 + next(6);

		for (index = 0; index < count; index++)
		{
			if (index && next(stickiness))
				decals[index] = decals[index - 1];
			else
			{
				decals[index].texture = (uint32_t)next(textures);
				decals[index].blend = next(10) ? (int)(1 + next(2)) : (int)(next(2) * 3);
			}
		}
		memset(&run, 0, sizeof(run));
		for (index = 0; index < count; index++)
			savings_decal_note(&run, decals[index].texture, decals[index].blend, sortable(decals[index].blend));
		savings_decal_end(&run);
		CHECK(run.decals == count);
		CHECK(run.draws_today == reference_today(decals, count));
		CHECK(run.draws_sorted == reference_sorted(decals, count));
		CHECK(run.draws_sorted <= run.draws_today);
	}

	/* more textures in one run than are remembered: the sorted count is never below the true one */
	memset(&run, 0, sizeof(run));
	for (index = 0; index < 3 * SAVINGS_DECAL_TEXTURES; index++)
	{
		decals[index].texture = (uint32_t)index;
		decals[index].blend = 1;
		savings_decal_note(&run, decals[index].texture, 1, 1);
	}
	savings_decal_end(&run);
	CHECK(run.draws_sorted >= reference_sorted(decals, 3 * SAVINGS_DECAL_TEXTURES));
	CHECK(run.draws_sorted <= run.draws_today);
}

static void caster_checks(void)
{
	struct savings_caster caster = { SAVINGS_CASTER_NEVER, 0 };
	float matrix[12] = { 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 4.0f, 5.0f, 6.0f };
	uint64_t a = savings_hash_words(SAVINGS_HASH_START, matrix, sizeof(matrix)), b;

	CHECK(savings_hash_words(SAVINGS_HASH_START, matrix, sizeof(matrix)) == a);
	matrix[11] = 6.0000005f;
	b = savings_hash_words(SAVINGS_HASH_START, matrix, sizeof(matrix));
	CHECK(a != b);
	/* in two pieces as in one */
	CHECK(savings_hash_words(savings_hash_words(SAVINGS_HASH_START, matrix, 16), (const char *)matrix + 16,
		sizeof(matrix) - 16) == b);

	CHECK(savings_caster_note(&caster, 10, a) == 0); /* first seen */
	CHECK(savings_caster_note(&caster, 10, a) == -1); /* another window of the frame */
	CHECK(savings_caster_note(&caster, 11, a) == 1); /* unchanged */
	CHECK(savings_caster_note(&caster, 12, b) == 0); /* changed */
	CHECK(savings_caster_note(&caster, 13, b) == 1);
	CHECK(savings_caster_note(&caster, 15, b) == 0); /* it cast no shadow on frame 14: no map to keep */
	CHECK(savings_caster_note(&caster, 0, b) == 0); /* a new map's frames start again */
}

static void snapshot_checks(void)
{
	struct savings_snapshot snapshot;

	memset(&snapshot, 0, sizeof(snapshot));
	CHECK(savings_snapshot_note(&snapshot, 5, 100, 7) == SAVINGS_SNAPSHOT_FIRST);
	CHECK(savings_snapshot_note(&snapshot, 5, 100, 7) == SAVINGS_SNAPSHOT_NONE);
	CHECK(savings_snapshot_note(&snapshot, 5, 160, 7) == SAVINGS_SNAPSHOT_CONSTANTS);
	CHECK(savings_snapshot_note(&snapshot, 5, 160, 8) == SAVINGS_SNAPSHOT_UNIFORMS);
	CHECK(savings_snapshot_note(&snapshot, 5, 161, 9) == SAVINGS_SNAPSHOT_BOTH);
	CHECK(savings_snapshot_note(&snapshot, 5, 161, 9) == SAVINGS_SNAPSHOT_NONE);
	/* a new frame copies whatever the serials say */
	CHECK(savings_snapshot_note(&snapshot, 6, 161, 9) == SAVINGS_SNAPSHOT_FIRST);
	CHECK(savings_snapshot_note(&snapshot, 6, 161, 9) == SAVINGS_SNAPSHOT_NONE);
}

/* an instruction whose A, B and C operands select these sources (1 temporary, 2 input, 3 constant), naming this
register, read through the address register or not */
static void instruction(uint32_t *words, unsigned mux_a, unsigned mux_b, unsigned mux_c, unsigned constant, int relative)
{
	words[0] = 0;
	words[1] = (uint32_t)constant << 13;
	words[2] = ((uint32_t)mux_a << 26) | ((uint32_t)mux_b << 11);
	words[3] = ((uint32_t)mux_c << 28) | (relative ? 2u : 0u);
}

static void program_checks(void)
{
	uint32_t program[4 * 4];

	/* no constant read at all */
	instruction(program, 1, 2, 1, 150, 0);
	CHECK(savings_program_registers(program, 1, 192) == 0);
	/* the highest named, whichever operand selects it */
	instruction(program, 3, 2, 1, 96, 0);
	instruction(program + 4, 2, 3, 1, 101, 0);
	instruction(program + 8, 1, 2, 3, 99, 0);
	instruction(program + 12, 1, 2, 1, 180, 0); /* its register field is not read */
	CHECK(savings_program_registers(program, 4, 192) == 102);
	/* the address register on an instruction that reads no constant changes nothing */
	instruction(program + 12, 1, 2, 1, 180, 1);
	CHECK(savings_program_registers(program, 4, 192) == 102);
	/* an indexed read can reach any register */
	instruction(program + 12, 3, 2, 1, 120, 1);
	CHECK(savings_program_registers(program, 4, 192) == 192);
	/* the last register */
	instruction(program, 3, 3, 3, 191, 0);
	CHECK(savings_program_registers(program, 1, 192) == 192);
	CHECK(savings_program_registers(program, 0, 192) == 0);
}

int main(void)
{
	decal_checks();
	caster_checks();
	snapshot_checks();
	program_checks();
	if (failures)
	{
		printf("%d checks failed\n", failures);
		return 1;
	}
	printf("savings counters: ok\n");
	return 0;
}
