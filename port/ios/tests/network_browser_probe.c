/* The production browser's row binding, with name/layout boundaries replaced. */
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <wchar.h>
#include "halo_network_content.h"
#include "halo_network_join.h"
#include "p2p.h"
#define ROW_TEXT_LENGTH 96
#define FALSE 0
#define TRUE 1
typedef int boolean;
#define _multiplayer_mode_server_browser 0
#define _multiplayer_mode_lan 1
#define NONE -1
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
#define NUMBEROF(a) (sizeof(a) / sizeof((a)[0]))
#define ustrncpy wcsncpy
struct advertised_game { wchar_t game_name[16]; int engine_type, player_count, maximum_player_count; };
struct widget_instance { wchar_t text[96]; char const *name; struct widget_instance *parent; struct { short current_frame_index; } animation; };
static struct { struct advertised_game *games[1]; int mode, game_count; } multiplayer;
struct list_detail_state { short count, first, chosen, hidden; short tab_counts[4]; };
static struct list_detail_state browser_list;
static struct { struct p2p_listing games[3]; } lobby_browser;
static int online = 1;
/* fake: the probe switches the online setting per case */
static int config_boolean(char const *name) { (void)name; return online; }
/* DECLARATIONS */
static void render_tint(struct widget_instance *widget, float *red, float *green, float *blue)
{
	struct { float red, green, blue; } color = { 0.1f, 0.3f, 0.8f };
	/* TINT */
	*red = color.red; *green = color.green; *blue = color.blue;
}
int main(void)
{
	struct widget_instance list = { .name = "join_game_items_list" };
	struct widget_instance row = { .name = "server_item_1", .parent = &list };
	struct widget_instance cell = { .name = "server_item_type", .parent = &row };
	struct widget_instance outside = { .name = "profile_name" };
	float red, green, blue;
	assert(!ui_widget_port_row_unavailable(&outside));
	/* a tap selects first only on a row the kind declares, never on a cell inside it or a widget elsewhere */
	assert(ui_widget_port_selection_row(&row));
	assert(!ui_widget_port_selection_row(&cell) && !ui_widget_port_selection_row(&outside) &&
		!ui_widget_port_selection_row(&list));
	render_tint(&cell, &red, &green, &blue);
	assert(red == 0.1f && green == 0.3f && blue == 0.8f);
	multiplayer.mode = _multiplayer_mode_server_browser;
	browser_list.count = 2;
	{
		/* a row tells which game it shows, not where the game is in the list: the same after the games are sorted
		again, another when another game takes the row, and nothing below the last game or off the rows */
		struct p2p_listing *games = lobby_browser.games;
		unsigned long first, second;

		memset(games, 0, 2 * sizeof(*games));
		memcpy(games[0].identifier, "\1\2\3\4\5\6", 6); strcpy(games[0].name, "Same name");
		memcpy(games[1].identifier, "\1\2\3\4\5\7", 6); strcpy(games[1].name, "Same name");
		browser_list.first = 0; first = ui_widget_port_selection_entry(&row);
		browser_list.first = 1; second = ui_widget_port_selection_entry(&row);
		assert(first && second && first != second);
		games[0] = games[1];
		browser_list.first = 0; assert(ui_widget_port_selection_entry(&row) == second);
		/* (a game no host answered for yet is told by its name) */
		memset(games[0].identifier, 0, 6); first = ui_widget_port_selection_entry(&row);
		strcpy(games[0].name, "Other name"); assert(ui_widget_port_selection_entry(&row) != first);
		games[0].open = 1; games[0].kind = 3; second = ui_widget_port_selection_entry(&row);
		games[0].kind = 0; assert(ui_widget_port_selection_entry(&row) == second);
		browser_list.first = 2; assert(!ui_widget_port_selection_entry(&row));
		assert(!ui_widget_port_selection_entry(&cell) && !ui_widget_port_selection_entry(&outside));
	}
	browser_list.first = 1;
	{
		/* the internet row's gray comes from the real browser_listing_blocked: a version this build cannot join, or a
		kind it does not play; offline, a failed join and a full game stay readable (not gray), and a Delta listing is
		judged by its kind like any other */
		struct p2p_listing *listing = &lobby_browser.games[1];

		memset(listing, 0, sizeof(*listing));
		listing->open = 1; listing->network_version = HALO_PORT_NETWORK_VERSION;
		assert(!ui_widget_port_row_unavailable(&cell));
		listing->network_version = HALO_PORT_NETWORK_VERSION + 20;
		assert(ui_widget_port_row_unavailable(&cell));
		listing->network_version = 0;
		assert(!ui_widget_port_row_unavailable(&cell));
		listing->network_version = HALO_PORT_NETWORK_VERSION;
		for (unsigned k = 0; k <= 255; k++)
		{
			listing->kind = (unsigned char)k;
			assert(ui_widget_port_row_unavailable(&cell) == (halo_network_kind_reason(k) != NULL));
		}
		listing->kind = 0;
		online = 0; assert(!ui_widget_port_row_unavailable(&cell)); online = 1;
		listing->failed = 1; assert(!ui_widget_port_row_unavailable(&cell)); listing->failed = 0;
		listing->open = 0; assert(!ui_widget_port_row_unavailable(&cell)); listing->open = 1;
		listing->from_delta = 1; listing->kind = 3;
		assert(ui_widget_port_row_unavailable(&cell));
		listing->kind = 0;
		assert(!ui_widget_port_row_unavailable(&cell));
	}
	puts("PASS: the internet browser's gray unavailable rows");
	return 0;
}
