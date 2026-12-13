/*
XGPU_TEXT.C

A growable string for the shader translators.
*/

#include "xgpu.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void xgpu_text_append(struct xgpu_text *text, const char *format, ...)
{
	va_list arguments;
	int needed;

	for (;;)
	{
		va_start(arguments, format);
		needed = vsnprintf(text->buffer ? text->buffer + text->length : NULL,
			text->buffer ? text->capacity - text->length : 0, format, arguments);
		va_end(arguments);
		if (text->buffer && text->length + (unsigned long)needed < text->capacity)
		{
			text->length += (unsigned long)needed;
			return;
		}
		text->capacity = (text->capacity + (unsigned long)needed + 1) * 2;
		text->buffer = realloc(text->buffer, text->capacity);
	}
}

void xgpu_text_append_code(struct xgpu_text *text, const char *code)
{
	unsigned long length = strlen(code);

	if (!text->buffer || text->length + length >= text->capacity)
	{
		text->capacity = (text->capacity + length + 1) * 2;
		text->buffer = realloc(text->buffer, text->capacity);
	}
	memcpy(text->buffer + text->length, code, length + 1);
	text->length += length;
}
