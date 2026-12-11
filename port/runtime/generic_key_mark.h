/*
GENERIC_KEY_MARK.H

display.shader_library: the comment that heads a base pixel key's translated source and carries the key's bytes as
hex, so the Metal backend can make the shader from its generic library instead of compiling the source. The front
end (d3d8_device.c) writes it and the backend (gpu_metal.m) reads it; both use these two functions, so the form is
defined once. The key travels in the source so that the backend interface (gpu.h, whose text is
GPU_INTERFACE_HASH) keeps its shape. Depends on shader_record.h's SHADER_RECORD_KEY_BASE_SIZE and libc alone.
*/
#ifndef GENERIC_KEY_MARK_H
#define GENERIC_KEY_MARK_H

#include <stddef.h>
#include <string.h>

#define GENERIC_KEY_MARK "/* generic-key "
#define GENERIC_KEY_MARK_END " */\n"
/* the characters of a mark, without a terminator */
#define GENERIC_KEY_MARK_SIZE (sizeof(GENERIC_KEY_MARK) - 1 + 2 * SHADER_RECORD_KEY_BASE_SIZE + \
	sizeof(GENERIC_KEY_MARK_END) - 1)

/* writes a base key's mark at out (GENERIC_KEY_MARK_SIZE characters, no terminator) */
static inline void generic_key_mark_write(char *out, const unsigned char *key)
{
	static const char digits[] = "0123456789abcdef";
	size_t index;

	memcpy(out, GENERIC_KEY_MARK, sizeof(GENERIC_KEY_MARK) - 1);
	out += sizeof(GENERIC_KEY_MARK) - 1;
	for (index = 0; index < SHADER_RECORD_KEY_BASE_SIZE; index++)
	{
		*out++ = digits[key[index] >> 4];
		*out++ = digits[key[index] & 15];
	}
	memcpy(out, GENERIC_KEY_MARK_END, sizeof(GENERIC_KEY_MARK_END) - 1);
}

static inline int generic_key_mark_digit(char c)
{
	return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
}

/* the base key a source's mark carries, read into key; 0 if the source does not start with a whole, well-formed
mark (a short or malformed one is not read past its terminator) */
static inline int generic_key_mark_read(const char *source, unsigned char *key)
{
	const char *digits = source + sizeof(GENERIC_KEY_MARK) - 1;
	size_t index;

	if (strncmp(source, GENERIC_KEY_MARK, sizeof(GENERIC_KEY_MARK) - 1))
		return 0;
	for (index = 0; index < SHADER_RECORD_KEY_BASE_SIZE; index++)
	{
		int high = generic_key_mark_digit(digits[2 * index]), low;

		if (high < 0)
			return 0;
		low = generic_key_mark_digit(digits[2 * index + 1]);
		if (low < 0)
			return 0;
		key[index] = (unsigned char)(high << 4 | low);
	}
	return !strncmp(digits + 2 * SHADER_RECORD_KEY_BASE_SIZE, GENERIC_KEY_MARK_END,
		sizeof(GENERIC_KEY_MARK_END) - 1);
}

#endif
