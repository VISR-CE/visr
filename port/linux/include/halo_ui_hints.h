/* What the guest tells the host about the menus each frame (d3d8_device.c's halo_ui_pointer_update): plain C, so a
probe can try every state. */
#ifndef HALO_UI_HINTS_H
#define HALO_UI_HINTS_H

struct halo_ui_hints
{
	int pause_menu; /* VISR_PAUSE_MENU: a menu over play that owns input (the audio output button, touch's menu buttons) */
	int menu_up;    /* VISR_MENU_ACTIVE: any menu is up, heard or not */
	int gameplay;   /* VISR_TOUCH_GAMEPLAY: a map is being played with nothing over it */
};

/* menus_active: a menu is up (ui_mouse_menus_active); menus_hear_input: the menus get the players' input
(halo_ui_menus_hear_input: not while a closed Duo's game waits behind its notice); menu_scene: the main menu's
scene; gameplay_scene: a map's; covered: a movie or the loading bar */
static inline struct halo_ui_hints halo_ui_hints_of(int menus_active, int menus_hear_input, int menu_scene,
	int gameplay_scene, int covered)
{
	struct halo_ui_hints hints;

	hints.pause_menu = menus_active && menus_hear_input && !menu_scene;
	hints.menu_up = menus_active != 0;
	hints.gameplay = !menus_active && !covered && gameplay_scene;
	return hints;
}

#endif
