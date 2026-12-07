/* config_text_false.h: what counts as false in a setting's text, shared by port_config_text.h (the game and the host's
config.toml reader) and headers that need the rule without the TOML parser (port/ios/host/capture_settings.h). */
#pragma once
#include <string.h>

/* a boolean's text as the game reads one from the environment or a setting's text: false, 0, no and off (any case)
are false, anything else is true */
static inline int config_text_is_false(const char *text)
{
	char lower[8];
	size_t index;

	for (index = 0; index + 1 < sizeof(lower) && text[index]; index++)
		lower[index] = (text[index] >= 'A' && text[index] <= 'Z') ? (char)(text[index] + 32) : text[index];
	lower[index] = 0;
	return !strcmp(lower, "0") || !strcmp(lower, "false") || !strcmp(lower, "no") || !strcmp(lower, "off");
}
