#pragma once

/* A watchdog for frames that stop presenting during gameplay (the a30 freeze after unpausing,
Dec 10), on iPhone and iPad only (not Vision Pro or Mac Catalyst; elsewhere these do nothing). Armed
while gameplay presents regularly (present_stall.h), after debug.present_stall_ms (2000; 0 turns it
off) without a present it logs once, then the game thread's and the main thread's stack frames
(across the guest's arena stack) go to ios-runtime.log through the crash handler's log. */

/* Once, on the thread that runs the game (the game thread, or the main thread when the game thread
is off), before the game starts. */
void host_present_stall_install(void);
/* At each present the renderer hands to the display, from any thread. */
void host_present_stall_note(void);
/* The guest's VISR_TOUCH_GAMEPLAY hint: a map is running with nothing over it. */
void host_present_stall_gameplay(int gameplay);
