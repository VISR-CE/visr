/*
HALO_UI_MAP_ART.H

What a place that shows a map's picture shows (the Map screen's tile strip; the server browser's detail picture reads
the same unknown-map frame through custom_edition_maps.c). Two "?" pictures mean different things, so each has one
role (tools/menu_geometry.py MAP_UNKNOWN_PICTURE and MAP_EMPTY_SLOT_PICTURE, exported to menu_geometry.h):

- PICTURE: a map with its own picture.
- UNKNOWN_MAP: a map that exists but has no picture: the disc's unknown-map picture (a "?" over a gridded map), frame
  MENU_MAP_UNKNOWN_FRAME of the map pictures. It is a map like any other: selectable, with its name and info line.
- EMPTY_SLOT: no map at all (the strip padded to a page): the disc's unknown picture on the plain blue gradient, frame
  MENU_MAP_EMPTY_SLOT_FRAME of the gametype pictures. It is no item: nothing to select, no name.
- BARE: a map, but the map pictures cannot be drawn at all (the player's ui.map lacks them): its name in an outlined
  box.

Pure rules, no engine types; tools/test_map_art.py checks them.
*/
#ifndef HALO_UI_MAP_ART_H
#define HALO_UI_MAP_ART_H

enum halo_ui_map_art
{
	HALO_UI_MAP_ART_PICTURE,
	HALO_UI_MAP_ART_UNKNOWN_MAP,
	HALO_UI_MAP_ART_EMPTY_SLOT,
	HALO_UI_MAP_ART_BARE
};

/* the art of a place: whether it holds a map, whether the map has its own picture, and whether the unknown-map
picture can be drawn */
static inline enum halo_ui_map_art halo_ui_map_art(int holds_map, int has_picture, int unknown_drawable)
{
	if (!holds_map)
		return HALO_UI_MAP_ART_EMPTY_SLOT;
	if (has_picture)
		return HALO_UI_MAP_ART_PICTURE;
	return unknown_drawable ? HALO_UI_MAP_ART_UNKNOWN_MAP : HALO_UI_MAP_ART_BARE;
}

/* whether a place's art is an item: shows a name, takes the focus and A */
static inline int halo_ui_map_art_is_item(enum halo_ui_map_art art)
{
	return art != HALO_UI_MAP_ART_EMPTY_SLOT;
}

#endif
