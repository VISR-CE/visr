#ifndef MENU_EDIT_BEGIN_H
#define MENU_EDIT_BEGIN_H

/* Beginning an edit for the menus (menu_functions.c); cseries.h's boolean first.
pc_menu_profile_edit_begin: a profile for the settings, the one entry point ("profile set edit begin", each settings
screen as it opens, a new profile's settings, the debug screens); keep_picked keeps a profile already being edited.
FALSE when there is no profile. pc_menu_gametype_edit_begin: the first gametype, for the gametype editors' debug
screens. */
boolean pc_menu_profile_edit_begin(boolean keep_picked);
boolean pc_menu_gametype_edit_begin(void);

#endif
