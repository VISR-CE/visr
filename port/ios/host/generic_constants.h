/*
GENERIC_CONSTANTS.H

The function constants that make a game's shader from the generic shader library (port/ios/shaders): a pixel
shader key's bytes (struct nv2a_pixel_shader_key, xgpu.h) as generic_fragment.metal's constants, and a vertex
program's instructions as generic_vertex.metal's. Plain C with no Metal types, so that the Metal backend
(gpu_metal.m) and the comparison tool (tools/generic_compare) fill the same values the same way.

The indices are the ones the .metal files declare; the two must change together.
*/

#ifndef GENERIC_CONSTANTS_H
#define GENERIC_CONSTANTS_H

#include <stdint.h>
#include <string.h>

/* ---------- pixel shaders */

/* a base key (shader_record.h's SHADER_RECORD_KEY_BASE_SIZE): the generic function covers no longer one */
#define GENERIC_PIXEL_KEY_SIZE 252
#define GENERIC_PIXEL_STATE_INDEX 32
#define GENERIC_PIXEL_TEXTURE_MODES_INDEX 89
#define GENERIC_PIXEL_SAMPLER_KINDS_INDEX 90
#define GENERIC_PIXEL_ALPHA_KILL_INDEX 91
#define GENERIC_PIXEL_COLOR_SIGN_INDEX 92
#define GENERIC_PIXEL_ALPHA_FUNCTION_INDEX 93
#define GENERIC_PIXEL_FOG_INDEX 94
#define GENERIC_PIXEL_COVERAGE_INDEX 95
#define GENERIC_PIXEL_EXACT_BORDERS_INDEX 96
#define GENERIC_PIXEL_SALT_INDEX 97
#define GENERIC_PIXEL_TEXTURE_INDEX 100
#define GENERIC_PIXEL_FOVEATED_INDEX 112
#define GENERIC_PIXEL_BORDERS_INDEX 113
#define GENERIC_PIXEL_WHITE_INDEX 114

struct generic_constant_word
{
	uint32_t index;
	uint32_t value;
};

struct generic_constant_flag
{
	uint32_t index;
	/* (a Metal bool constant is one byte) */
	uint8_t value;
};

struct generic_pixel_constants
{
	/* the entry point: generic_fragment, or generic_fragment_depth for a key with a DOT_ZW stage */
	const char *entry;
	struct generic_constant_word words[48];
	int word_count;
	struct generic_constant_flag flags[24];
	int flag_count;
};

static inline uint32_t generic_key_word(const uint8_t *key, unsigned offset)
{
	uint32_t word;

	memcpy(&word, key + offset, sizeof(word));
	return word;
}

static inline unsigned generic_key_mode(const uint8_t *key, int stage)
{
	return (generic_key_word(key, 228) >> (5 * stage)) & 0x1f;
}

/* whether the generic function makes this key's shader: a base key (no multisampled alpha test, soft particle
edge, lighting program, traced shadow or traced light, which stay on the translator). Two shapes the translator
itself cannot make are left to it too, so that they fail there as they always have: a dot product mode on stage 0
(it has no earlier stage to read), and a final combiner whose E or F names the V1R0 sum or the E*F product. */
static inline int generic_pixel_covers(const uint8_t *key, unsigned long key_size)
{
	uint32_t final_efg = generic_key_word(key, 9 * 4);
	unsigned mode = generic_key_mode(key, 0), kind = key[232];

	if (key_size != GENERIC_PIXEL_KEY_SIZE)
		return 0;
	/* (a stage without a texture is NONE whatever it is programmed as, but for the modes that need none) */
	if (mode >= 0x09 && mode != 0x0f && mode != 0x10 && (kind != 0 || mode == 0x0a || mode == 0x11))
		return 0;
	if (final_efg || generic_key_word(key, 8 * 4))
	{
		if (((final_efg >> 24) & 0x0f) >= 14 || ((final_efg >> 16) & 0x0f) >= 14)
			return 0;
	}
	return 1;
}

static inline void generic_pixel_constants_fill(struct generic_pixel_constants *constants, const uint8_t *key,
	unsigned exact_borders)
{
	/* the D3DRS_PS* words generic_fragment.metal declares: the rest are the constants, which are uniforms */
	static const uint8_t states[] = { 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38,
		39, 40, 41, 42, 45, 46, 47, 48, 49, 50, 51, 52, 53, 55, 56 };
	int index, stage, writes_depth = 0, foveated = 0;

	memset(constants, 0, sizeof(*constants));
#define GENERIC_WORD(at, word) \
	(constants->words[constants->word_count].index = (at), constants->words[constants->word_count++].value = (word))
#define GENERIC_FLAG(at, flag) \
	(constants->flags[constants->flag_count].index = (at), constants->flags[constants->flag_count++].value = (flag) ? 1 : 0)
	for (index = 0; index < (int)sizeof(states); index++)
		GENERIC_WORD(GENERIC_PIXEL_STATE_INDEX + states[index], generic_key_word(key, 4u * states[index]));
	GENERIC_WORD(GENERIC_PIXEL_TEXTURE_MODES_INDEX, generic_key_word(key, 228));
	GENERIC_WORD(GENERIC_PIXEL_SAMPLER_KINDS_INDEX, generic_key_word(key, 232));
	GENERIC_WORD(GENERIC_PIXEL_ALPHA_KILL_INDEX, (key[236] ? 1u : 0u) | (key[237] ? 2u : 0u) | (key[238] ? 4u : 0u) |
		(key[239] ? 8u : 0u));
	GENERIC_WORD(GENERIC_PIXEL_COLOR_SIGN_INDEX, generic_key_word(key, 240));
	GENERIC_WORD(GENERIC_PIXEL_ALPHA_FUNCTION_INDEX, generic_key_word(key, 244));
	GENERIC_WORD(GENERIC_PIXEL_FOG_INDEX, (key[248] ? 1u : 0u) | ((uint32_t)key[249] << 8));
	GENERIC_WORD(GENERIC_PIXEL_COVERAGE_INDEX, key[251]);
	GENERIC_WORD(GENERIC_PIXEL_EXACT_BORDERS_INDEX, exact_borders);
	for (stage = 0; stage < 4; stage++)
	{
		unsigned kind = key[232 + stage];

		/* (as nv2a_msl.c declares a stage's texture: 3D, cube, or 2D for every other kind) */
		GENERIC_FLAG(GENERIC_PIXEL_TEXTURE_INDEX + 3 * stage, kind != 2 && kind != 3);
		GENERIC_FLAG(GENERIC_PIXEL_TEXTURE_INDEX + 3 * stage + 1, kind == 2);
		GENERIC_FLAG(GENERIC_PIXEL_TEXTURE_INDEX + 3 * stage + 2, kind == 3);
		GENERIC_FLAG(GENERIC_PIXEL_WHITE_INDEX + stage, (exact_borders >> stage) & 1);
		foveated |= kind == 4;
		writes_depth |= stage >= 1 && generic_key_mode(key, stage) == 0x0a;
	}
	GENERIC_FLAG(GENERIC_PIXEL_FOVEATED_INDEX, foveated);
	GENERIC_FLAG(GENERIC_PIXEL_BORDERS_INDEX, exact_borders != 0);
	constants->entry = writes_depth ? "generic_fragment_depth" : "generic_fragment";
#undef GENERIC_WORD
#undef GENERIC_FLAG
}

/* ---------- vertex programs (generic_vertex.metal; spike: timing only) */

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
