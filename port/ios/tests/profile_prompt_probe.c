/* Runs menu_functions.c's profile name prompt (pc_menu_profile_prompt_begin, _end, _answer) against fakes for the
keyboard, the profile store and the widget port. tools/test_settings_profile_prompt.py splices the production code in
at PRODUCTION and checks what a canceled or foreign name does: no profile is made and no screen opens. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

typedef int boolean;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(a) (sizeof(a) / sizeof((a)[0]))
#define SOUND_ERROR 0
struct player_profile { int unused; };
struct widget_instance { struct widget_instance *focused_child; };

void platform_log(char const *format, ...);

/* fake: the name keyboard, which only records that it was launched (the player never answers it) */
static boolean keyboard_up;
static int keyboard_launches;
boolean virtual_keyboard_active(void) { return keyboard_up; }
boolean virtual_keyboard_launch(wchar_t *buffer, unsigned long size, long maximum)
{
	(void)buffer; (void)size; (void)maximum;
	keyboard_launches++;
	return TRUE;
}
void saved_game_file_get_useable_untitled_profile_name(wchar_t *name) { wcscpy(name, L"New001"); }
wchar_t *ustrncpy(wchar_t *to, wchar_t const *from, unsigned long count) { return wcsncpy(to, from, count); }

/* fake: the profile store and the widget port, which count what reaches them */
static int profiles_made, screens_opened;
long player_profile_new(short player, wchar_t const *name) { (void)player; (void)name; profiles_made++; return 0; }
boolean player_profile_get(long index, struct player_profile *profile) { (void)index; (void)profile; return TRUE; }
void player_ui_set_active_player_profile(short player, long index, struct player_profile *profile)
{ (void)player; (void)index; (void)profile; }
boolean pc_menu_profile_edit_begin(boolean keep_picked) { (void)keep_picked; return TRUE; }
static struct widget_instance root_widget;
struct widget_instance *ui_widget_port_active_screen(short player) { (void)player; return &root_widget; }
boolean ui_widget_port_open(struct widget_instance *widget, char const *name, boolean *deleted)
{
	(void)widget; (void)name; (void)deleted;
	screens_opened++;
	return TRUE;
}
void ui_play_audio_feedback_sound(int sound) { (void)sound; }

void pc_menu_profile_prompt_end(void);
boolean pc_menu_profile_prompt_answer(wchar_t const *name);

/* PRODUCTION */

int main(void)
{
	wchar_t other[12] = L"New001";

	/* the question is asked, and a name from the question's own keyboard buffer answers it once */
	assert(pc_menu_profile_prompt_begin("pc\\xbox\\settings\\controller"));
	assert(keyboard_launches == 1);
	assert(!pc_menu_profile_prompt_answer(other)); /* another keyboard's buffer holding the same text */
	assert(profiles_made == 0 && screens_opened == 0);

	/* canceled: the next root screen forgets the question, and a late answer makes nothing */
	pc_menu_profile_prompt_end();
	assert(!pc_menu_profile_prompt_answer(profile_prompt.name));
	assert(profiles_made == 0 && screens_opened == 0);

	/* answered: the profile is made and the screen opens, once */
	assert(pc_menu_profile_prompt_begin("pc\\xbox\\settings\\controller"));
	assert(pc_menu_profile_prompt_answer(profile_prompt.name));
	assert(profiles_made == 1 && screens_opened == 1);
	assert(!pc_menu_profile_prompt_answer(profile_prompt.name));
	puts("PASS: the name prompt");
	return 0;
}
