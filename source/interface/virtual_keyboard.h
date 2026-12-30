/*
VIRTUAL_KEYBOARD.H

header included in hcex build.
*/

#ifndef __VIRTUAL_KEYBOARD_H
#define __VIRTUAL_KEYBOARD_H
#pragma once

/* ---------- headers */

#include "cseries/cseries.h"

/* ---------- constants */

/* port: the longest text the letter grid edits: its buffer
(MAXIMUM_VIRTUAL_KEYBOARD_BUFFER_SIZE, 0x40 bytes of two-byte characters) less
the terminator. A menu text field the grid edits holds no more than this
(menu_functions.c, text_field_start; tools/test_touch_auto_keyboard.py lists
the fields allowed past it). */
#define VIRTUAL_KEYBOARD_FIELD_LENGTH 31

/* ---------- macros */

/* ---------- structures */

/* ---------- prototypes/EXAMPLE.C */

boolean virtual_keyboard_initialize(
	void);
void virtual_keyboard_dispose(
	void);
void virtual_keyboard_set_controller_context(short controller_index);
boolean virtual_keyboard_launch(
	wchar_t *text_buffer,
	word buffer_size,
	short caption_index);
boolean virtual_keyboard_launch_field(
	wchar_t *text_buffer,
	word buffer_size,
	wchar_t const *caption,
	void (*saved)(wchar_t const *text),
	void (*canceled)(void));
boolean virtual_keyboard_active(
	void);

short virtual_keyboard_local_player(
	void);
void virtual_keyboard_close(
	void);
boolean virtual_keyboard_last_exit_saved_text(
	void);
void virtual_keyboard_process(
	void);
void virtual_keyboard_render(
	void);

/* ---------- globals */

/* ---------- public code */

#endif // __VIRTUAL_KEYBOARD_H
