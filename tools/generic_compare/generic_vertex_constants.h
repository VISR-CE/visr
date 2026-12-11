/*
GENERIC_VERTEX_CONSTANTS.H

The function constants that make a vertex program's function from generic_vertex.metal (in this folder): a
program's instructions as the unit's constants. Only the comparison tool uses it; the app's generic library holds
the pixel function alone. The indices are the ones generic_vertex.metal declares; the two must change together.
*/

#ifndef GENERIC_VERTEX_CONSTANTS_H
#define GENERIC_VERTEX_CONSTANTS_H

#include "generic_constants.h"

#define GENERIC_VERTEX_SLOTS 136
#define GENERIC_VERTEX_COUNT_INDEX 16
#define GENERIC_VERTEX_PACKED_MASK_INDEX 17
#define GENERIC_VERTEX_REVERSED_OP_INDEX 18
#define GENERIC_VERTEX_SALT_INDEX 19
#define GENERIC_VERTEX_SLOT_INDEX 32

struct generic_vertex_constants
{
	const char *entry;
	struct generic_constant_word words[4 + 4 * GENERIC_VERTEX_SLOTS];
	int word_count;
};

static inline uint32_t generic_vertex_field(const uint32_t *instruction, int word, int low_bit, int bit_count)
{
	return (instruction[word] >> low_bit) & ((1u << bit_count) - 1);
}

/* a program's constants: instructions is 4 words an instruction (nv2a_vsh.c's field layout). The slot flags follow
nv2a_vertex_shader_translate_lit: the clip position's capture at an rcc of r12.w, and depth_rows_track's rule for
which instructions' operands last made r12's z and w. 0 for a program the unit does not hold: one longer than its
slots, or one whose captures would rebuild the reversed depth in different ways */
static inline int generic_vertex_constants_fill(struct generic_vertex_constants *constants, const uint32_t *instructions,
	unsigned long instruction_count, uint32_t packed_attribute_mask)
{
	enum { mac_nop = 0, mac_dp3 = 5, mac_dph = 6, mac_dp4 = 7, mac_arl = 13, ilu_nop = 0, ilu_rcc = 3, mux_temporary = 1 };
	uint32_t z_op = 0, w_op = 0, reversed_op = 0;
	unsigned long index, count = 0;
	int captured = 0;

	memset(constants, 0, sizeof(*constants));
	if (instruction_count > GENERIC_VERTEX_SLOTS)
		return 0;
#define GENERIC_WORD(at, word) \
	(constants->words[constants->word_count].index = (uint32_t)(at), constants->words[constants->word_count++].value = (word))
	for (index = 0; index < instruction_count; index++)
	{
		const uint32_t *instruction = instructions + index * 4;
		uint32_t mac = generic_vertex_field(instruction, 1, 21, 4), ilu = generic_vertex_field(instruction, 1, 25, 3);
		uint32_t temporary = generic_vertex_field(instruction, 3, 20, 4);
		int mac_dot = mac == mac_dp3 || mac == mac_dph || mac == mac_dp4;
		uint32_t dot = 0, other = 0, flags = 0;

		if (ilu == ilu_rcc && generic_vertex_field(instruction, 3, 28, 2) == mux_temporary &&
			((generic_vertex_field(instruction, 2, 0, 2) << 2) | generic_vertex_field(instruction, 3, 30, 2)) == 12)
		{
			uint32_t op = z_op && z_op == w_op ? z_op : 0;

			if (captured && op != reversed_op)
				return 0;
			captured = 1;
			reversed_op = op;
			flags |= 1;
		}
		if (mac != mac_nop && mac != mac_arl && temporary == 12)
			*(mac_dot ? &dot : &other) |= generic_vertex_field(instruction, 3, 24, 4);
		if (ilu != ilu_nop && (mac != mac_nop ? 1u : temporary) == 12)
			other |= generic_vertex_field(instruction, 3, 16, 4);
		if (generic_vertex_field(instruction, 3, 11, 1) && generic_vertex_field(instruction, 3, 3, 8) == 0 &&
			(generic_vertex_field(instruction, 3, 2, 1) ? ilu : mac) != 0)
		{
			*(!generic_vertex_field(instruction, 3, 2, 1) && mac_dot ? &dot : &other) |= generic_vertex_field(instruction, 3, 12, 4);
		}
		if ((dot | other) & 2)
		{
			z_op = (dot & 2) && !(other & 2) ? mac : 0;
			if (z_op)
				flags |= 2;
		}
		if ((dot | other) & 1)
		{
			w_op = (dot & 1) && !(other & 1) ? mac : 0;
			if (w_op)
				flags |= 4;
		}
		GENERIC_WORD(GENERIC_VERTEX_SLOT_INDEX + 4 * index, flags);
		GENERIC_WORD(GENERIC_VERTEX_SLOT_INDEX + 4 * index + 1, instruction[1]);
		GENERIC_WORD(GENERIC_VERTEX_SLOT_INDEX + 4 * index + 2, instruction[2]);
		GENERIC_WORD(GENERIC_VERTEX_SLOT_INDEX + 4 * index + 3, instruction[3]);
		count = index + 1;
		if (generic_vertex_field(instruction, 3, 0, 1))
			break;
	}
	constants->entry = count <= 32 ? "generic_vertex_32" : count <= 64 ? "generic_vertex_64" : count <= 96 ?
		"generic_vertex_96" : "generic_vertex_136";
	/* (the slots past the program's end, up to the entry point's: their constants must exist, and never run) */
	for (index = count; index < (count <= 32 ? 32u : count <= 64 ? 64u : count <= 96 ? 96u : 136u); index++)
	{
		GENERIC_WORD(GENERIC_VERTEX_SLOT_INDEX + 4 * index, 0);
		GENERIC_WORD(GENERIC_VERTEX_SLOT_INDEX + 4 * index + 1, 0);
		GENERIC_WORD(GENERIC_VERTEX_SLOT_INDEX + 4 * index + 2, 0);
		GENERIC_WORD(GENERIC_VERTEX_SLOT_INDEX + 4 * index + 3, 0);
	}
	GENERIC_WORD(GENERIC_VERTEX_COUNT_INDEX, (uint32_t)count);
	GENERIC_WORD(GENERIC_VERTEX_PACKED_MASK_INDEX, packed_attribute_mask);
	GENERIC_WORD(GENERIC_VERTEX_REVERSED_OP_INDEX, reversed_op);
#undef GENERIC_WORD
	return 1;
}

#endif
