/* debug.savings_counters: counts that say whether four render-CPU savings are worth building. Nothing here changes
what is drawn; the counts go to the log every 60 frames (d3d8_device.c, D3DDevice_Present).

- decals: the draws a layer makes today, and the draws it would make if each run of consecutive multiply and double
  multiply decals were sorted by texture first (those two blends only scale what is there, so their order matters
  only through rounding and the clamp at white). Counted twice: sorting within one cluster's list, and across the
  whole layer.
- shadow receivers: object shadows applied, and those whose walk for receiving surfaces found none (their map and
  blur were drawn for nothing).
- shadow casters: object shadow maps generated, and those whose caster inputs (the shadow's matrix and radius, and
  the node matrices of the object and what it carries) are bit for bit what they were on the frame before.
- constant snapshots: the backend copies all 192 vertex registers and the draw uniforms whenever either's serial
  moves (bind_constants, gpu_metal.m). Counted here from the same serials: copies where only one of the two moved,
  and the highest register the draw's vertex program can read.

Pure functions, so tools/test_savings_counters.py can run them on a development machine. */
#ifndef SAVINGS_COUNTERS_H
#define SAVINGS_COUNTERS_H

#include <stdint.h>
#include <string.h>

/* ---------- decals */

enum
{
	/* a batched decal draw holds at most this many decals (DECAL_BATCH_MAXIMUM, rasterizer_xbox_decals.c) */
	SAVINGS_DECAL_BATCH = 256,
	/* distinct textures remembered in one sortable run; a run with more counts each further decal as today */
	SAVINGS_DECAL_TEXTURES = 64
};

struct savings_decal_run
{
	/* today's batching: the last decal's texture and blend, and the decals in the open batch */
	int open;
	uint32_t texture;
	int blend;
	unsigned long batch;
	/* the sortable run in progress: each texture and blend seen, and its decals */
	struct
	{
		uint32_t texture;
		int blend;
		unsigned long decals;
	} seen[SAVINGS_DECAL_TEXTURES];
	unsigned long seen_count;
	/* results so far */
	unsigned long decals, draws_today, draws_sorted;
};

static inline unsigned long savings_decal_batches(unsigned long decals)
{
	return (decals + SAVINGS_DECAL_BATCH - 1) / SAVINGS_DECAL_BATCH;
}

/* the sortable run ends: one draw for each texture and blend in it, per 256 decals */
static inline void savings_decal_run_close(struct savings_decal_run *run)
{
	unsigned long index;

	for (index = 0; index < run->seen_count; index++)
		run->draws_sorted += savings_decal_batches(run->seen[index].decals);
	run->seen_count = 0;
}

/* the next decal in draw order. sortable: its blend is multiply or double multiply */
static inline void savings_decal_note(struct savings_decal_run *run, uint32_t texture, int blend, int sortable)
{
	unsigned long index;
	int begins;

	run->decals++;
	/* today: a draw begins when the texture or blend changes, or the batch is full */
	begins = !run->open || run->texture != texture || run->blend != blend || run->batch == SAVINGS_DECAL_BATCH;
	if (begins)
	{
		run->draws_today++;
		run->batch = 0;
	}
	run->open = 1;
	run->texture = texture;
	run->blend = blend;
	run->batch++;
	/* sorted: a decal of another blend ends the run and is drawn where it is, batched as today */
	if (!sortable)
	{
		savings_decal_run_close(run);
		if (begins)
			run->draws_sorted++;
		return;
	}
	for (index = 0; index < run->seen_count; index++)
	{
		if (run->seen[index].texture == texture && run->seen[index].blend == blend)
		{
			run->seen[index].decals++;
			return;
		}
	}
	if (run->seen_count == SAVINGS_DECAL_TEXTURES)
	{
		/* (more textures than remembered: never undercount the sorted draws) */
		run->draws_sorted++;
		return;
	}
	run->seen[run->seen_count].texture = texture;
	run->seen[run->seen_count].blend = blend;
	run->seen[run->seen_count].decals = 1;
	run->seen_count++;
}

/* the list ends (a cluster's, or the layer's): the open batch and the open run with it. The totals stay */
static inline void savings_decal_end(struct savings_decal_run *run)
{
	savings_decal_run_close(run);
	run->open = 0;
	run->batch = 0;
}

/* ---------- shadow casters */

/* FNV-1a over 32-bit words; size is a multiple of 4 */
static inline uint64_t savings_hash_words(uint64_t hash, const void *data, unsigned long size)
{
	const unsigned char *bytes = data;
	unsigned long index;

	for (index = 0; index + 4 <= size; index += 4)
	{
		uint32_t word;

		memcpy(&word, bytes + index, sizeof(word));
		hash = (hash ^ word) * 1099511628211ULL;
	}
	return hash;
}

#define SAVINGS_HASH_START 14695981039346656037ULL

struct savings_caster
{
	long frame; /* the frame its inputs were last noted on; SAVINGS_CASTER_NEVER before the first */
	uint64_t hash;
};

#define SAVINGS_CASTER_NEVER (-0x7fffffffL)

/* a caster's map is generated on frame with these inputs: 1 when they are what the frame before generated it from,
0 when they changed or it cast no shadow then, -1 when the frame already noted it (another window's map) */
static inline int savings_caster_note(struct savings_caster *caster, long frame, uint64_t hash)
{
	int unchanged;

	if (caster->frame == frame)
		return -1;
	unchanged = caster->frame != SAVINGS_CASTER_NEVER && caster->frame == frame - 1 && caster->hash == hash;
	caster->frame = frame;
	caster->hash = hash;
	return unchanged;
}

/* ---------- constant snapshots */

enum
{
	SAVINGS_SNAPSHOT_NONE, /* neither serial moved: the draw shares the last copy */
	SAVINGS_SNAPSHOT_FIRST, /* the frame's first */
	SAVINGS_SNAPSHOT_CONSTANTS, /* only the vertex registers changed: the uniforms were copied again for nothing */
	SAVINGS_SNAPSHOT_UNIFORMS, /* only the uniforms changed: the 192 registers were copied again for nothing */
	SAVINGS_SNAPSHOT_BOTH,
	NUMBER_OF_SAVINGS_SNAPSHOTS
};

struct savings_snapshot
{
	int valid;
	unsigned long frame;
	uint64_t constants_serial;
	uint32_t uniforms_serial;
};

/* a draw with these serials on this frame: which copy bind_constants makes for it */
static inline int savings_snapshot_note(struct savings_snapshot *snapshot, unsigned long frame, uint64_t constants_serial,
	uint32_t uniforms_serial)
{
	int kind;

	if (!snapshot->valid || snapshot->frame != frame)
		kind = SAVINGS_SNAPSHOT_FIRST;
	else if (snapshot->constants_serial != constants_serial && snapshot->uniforms_serial != uniforms_serial)
		kind = SAVINGS_SNAPSHOT_BOTH;
	else if (snapshot->constants_serial != constants_serial)
		kind = SAVINGS_SNAPSHOT_CONSTANTS;
	else if (snapshot->uniforms_serial != uniforms_serial)
		kind = SAVINGS_SNAPSHOT_UNIFORMS;
	else
		kind = SAVINGS_SNAPSHOT_NONE;
	snapshot->valid = 1;
	snapshot->frame = frame;
	snapshot->constants_serial = constants_serial;
	snapshot->uniforms_serial = uniforms_serial;
	return kind;
}

/* The registers a vertex program can read: one more than the highest it names, or all of them (register_count)
when any instruction reads through the address register (c[a0 + n]). An instruction is four words; each of its three
operands has a source selector, and one register index serves whichever of them select a constant (nv2a_vsh.c,
operand). An operand an opcode does not use still counts if it selects a constant, so the answer is never too low. */
static inline unsigned long savings_program_registers(const uint32_t *instructions, unsigned long instruction_count,
	unsigned long register_count)
{
	enum { MUX_CONSTANT = 3 };
	unsigned long index, reach = 0;

	for (index = 0; index < instruction_count; index++)
	{
		const uint32_t *instruction = instructions + index * 4;
		unsigned long mux_a = (instruction[2] >> 26) & 3, mux_b = (instruction[2] >> 11) & 3;
		unsigned long mux_c = (instruction[3] >> 28) & 3;
		unsigned long constant = (instruction[1] >> 13) & 0xff;

		if (mux_a != MUX_CONSTANT && mux_b != MUX_CONSTANT && mux_c != MUX_CONSTANT)
			continue;
		if ((instruction[3] >> 1) & 1)
			return register_count;
		if (constant + 1 > reach)
			reach = constant + 1;
	}
	return reach < register_count ? reach : register_count;
}

#endif
