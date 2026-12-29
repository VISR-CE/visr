/*
HOST_PLAYER_TEXT.H

The catalog's text (halo_player_text.h) as NSString, for the app's own screens.
*/

#ifndef HOST_PLAYER_TEXT_H
#define HOST_PLAYER_TEXT_H

#include "../../linux/include/halo_player_text.h"

#import <Foundation/Foundation.h>
#include <stdlib.h>

static inline NSString *host_player_text(enum player_text_entry entry)
{
	return [NSString stringWithUTF8String:player_text(entry)];
}

static inline NSString *host_player_text_values(enum player_text_entry entry,
	const struct player_text_value *values, size_t count)
{
	size_t size = player_text_fill_values(NULL, 0, entry, values, count) + 1;
	char *filled = malloc(size);
	NSString *text;

	if (!filled)
		return host_player_text(entry);
	player_text_fill_values(filled, size, entry, values, count);
	text = [NSString stringWithUTF8String:filled];
	free(filled);
	return text ? text : host_player_text(entry);
}

/* host_player_text_filled(_text_import_maps, PLAYER_TEXT_NUMBER("done", done), PLAYER_TEXT_NUMBER("total", total)):
an NSString goes in as PLAYER_TEXT_STRING("name", name.UTF8String) */
#define host_player_text_filled(entry, ...) host_player_text_values(entry, PLAYER_TEXT_VALUES(__VA_ARGS__))

#endif
