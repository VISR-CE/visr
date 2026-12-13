#ifndef MENU_EDIT_BEGIN_H
#define MENU_EDIT_BEGIN_H

/* Beginning an edit for the menus (menu_functions.c); cseries.h's boolean first.
pc_menu_profile_edit_begin: a profile for the settings, the one entry point ("profile set edit begin", each settings
screen as it opens, a new profile's settings, the debug screens); keep_picked keeps a profile already being edited.
FALSE when there is no profile. pc_menu_gametype_edit_begin: the first gametype, for the gametype editors' debug
screens. */
boolean pc_menu_profile_edit_begin(boolean keep_picked);
boolean pc_menu_gametype_edit_begin(void);

/* A screen that edits the profile, opened with none (menu_tags.c's pc_menu_screen_open): the name keyboard asks for a
new profile's, as the main menu's items do, and the screen opens on that profile once its name is confirmed
(pc_menu_profile_name_saved); a canceled name leaves the screen below as it was. pc_menu_profile_prompt_begin asks,
TRUE when the keyboard is up; pc_menu_profile_prompt_answer takes a confirmed name, TRUE when it answered the
question; pc_menu_profile_prompt_end forgets a question no name answered. */
boolean pc_menu_profile_prompt_begin(char const *screen_name);
boolean pc_menu_profile_prompt_answer(wchar_t const *name);
void pc_menu_profile_prompt_end(void);

/* whether a screen edits the profile: one of its widgets is bound to a profile setting or loads the keyboard's
bindings (menu_tags.c) */
boolean pc_menu_screen_edits_profile(long tag_index);

#endif
