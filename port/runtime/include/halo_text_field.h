/*
HALO_TEXT_FIELD.H

What a menu's text field takes, from the menu that opens it (menu_functions.c,
through platform_text_field) to the system keyboard the host asks for
(host_sdl_text_input): the menu says, so the host never works it out from the
field's title, which is player text.

A plain field and a password's are the FALSE and TRUE of a caller that only
says whether the text is hidden.
*/

#ifndef HALO_TEXT_FIELD_H
#define HALO_TEXT_FIELD_H

enum halo_text_field_kind
{
	HALO_TEXT_FIELD_PLAIN = 0,
	/* its text is hidden */
	HALO_TEXT_FIELD_PASSWORD = 1,
	/* digits: the keyboard opens on them */
	HALO_TEXT_FIELD_NUMBER = 2
};

#endif
