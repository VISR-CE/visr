/* config_number_text.h: a number's text as every setting, profile and recording writes it, with a period. strtod and
atof follow the process's LC_NUMERIC, so a library that calls setlocale would make a native build read 7.5 as 7 in a
region with a decimal comma. The guest's C library ignores the locale and has no xlocale.h, so it keeps strtod. */
#pragma once
#include <stdio.h>
#include <stdlib.h>
#if defined(__APPLE__) && defined(__has_include)
#if __has_include(<xlocale.h>)
#include <xlocale.h> /* apple-only */
#define CONFIG_NUMBER_C_LOCALE 1
#endif
#endif

static inline double config_number_parse(const char *text, char **end)
{
#ifdef CONFIG_NUMBER_C_LOCALE
	return strtod_l(text, end, NULL); /* a null locale is the C locale */
#else
	return strtod(text, end);
#endif
}

static inline double config_number(const char *text)
{
	return config_number_parse(text, NULL);
}

/* DIGITS significant digits: 9 give back the same float and 17 the same double */
static inline int config_number_print(char *out, size_t size, int digits, double value)
{
#ifdef CONFIG_NUMBER_C_LOCALE
	return snprintf_l(out, size, NULL, "%.*g", digits, value);
#else
	return snprintf(out, size, "%.*g", digits, value);
#endif
}
