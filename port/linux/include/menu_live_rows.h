/*
MENU_LIVE_ROWS.H

The port's flags on a list's child reference (ui_widget_child_reference.flags; the game uses only bit 0 there, and
menu_tags.c's rows_pack borrows bit 31 while it packs): a row that is shown only while a kind of device is there
(<child shown_when="...">, re-read every frame, so a keyboard plugged in or taken out shows or hides its row at once)
and a row that is gray, and does nothing when chosen, while a condition holds (<child disabled_when="...">, a patch
<row disabled_when="...">, or a patch <disable child= when=> for a row the map already has). Written by menu_tags.c,
read by menu_functions.c. No row is found by its name.

One table of words, so the reader's error, the generator's check (tools/xbox_menus.py's ROW_CONDITIONS) and the
flags cannot drift apart: tools/test_menu_row_conditions.py compares them.
*/

#ifndef MENU_LIVE_ROWS_H
#define MENU_LIVE_ROWS_H

#include <string.h>

/* shown_when */
#define MENU_SHOWN_TOUCH         0x00010000UL /* an iPhone or an iPad */
#define MENU_SHOWN_KEYBOARD      0x00020000UL /* a keyboard is connected (a Mac and the desktop ports always have one) */
#define MENU_SHOWN_NO_CONTROLLER 0x00080000UL /* no game controller is connected */
#define MENU_SHOWN_MASK          0x000F0000UL
/* disabled_when */
#define MENU_DISABLED_NO_CONTROLLER   0x00100000UL /* no game controller is connected */
#define MENU_DISABLED_INTERNET_OFF    0x00200000UL /* internet play is off in Settings (network.online) */
#define MENU_DISABLED_SPLIT_NEEDS_PAD 0x00400000UL /* an iPhone with no controller for a second player */
/* (never written by a menu file: ui_widget.c answers it for every row of a list that declares a condition and whose
rows and references are not in step, so such a row can never be chosen) */
#define MENU_DISABLED_UNKNOWN         0x00800000UL
#define MENU_DISABLED_MASK            0x00F00000UL

#define MENU_SHOWN_WORDS "\"touch\", \"keyboard\" or \"no_controller\""
#define MENU_DISABLED_WORDS "\"no_controller\", \"internet_off\" or \"split_needs_controller\""

/* the flag of a shown_when word, 0 for a word that is none */
static inline unsigned long menu_shown_when_flag(char const *word)
{
	if (!strcmp(word, "touch"))
		return MENU_SHOWN_TOUCH;
	if (!strcmp(word, "keyboard"))
		return MENU_SHOWN_KEYBOARD;
	return !strcmp(word, "no_controller") ? MENU_SHOWN_NO_CONTROLLER : 0;
}

/* the flag of a disabled_when word, 0 for a word that is none */
static inline unsigned long menu_disabled_when_flag(char const *word)
{
	if (!strcmp(word, "no_controller"))
		return MENU_DISABLED_NO_CONTROLLER;
	if (!strcmp(word, "internet_off"))
		return MENU_DISABLED_INTERNET_OFF;
	return !strcmp(word, "split_needs_controller") ? MENU_DISABLED_SPLIT_NEEDS_PAD : 0;
}

#endif
