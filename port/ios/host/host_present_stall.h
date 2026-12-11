#pragma once

/* A watchdog for frames that stop presenting (the a30 freeze after unpausing, Dec 10), on iPhone and
iPad only (not Vision Pro, Apple TV, Mac Catalyst or the native Mac app; elsewhere these do nothing).
Armed while frames present regularly, in gameplay, menus and pause alike (present_stall.h), after
debug.present_stall_ms (2000; 0 turns it off) without a present it logs once, then the game thread's and the main thread's stack frames
(across the guest's arena stack) go to ios-runtime.log through the crash handler's log. */

/* Once, on the thread that runs the game (the game thread, or the main thread when the game thread
is off), before the game starts. */
void host_present_stall_install(void);
/* At each present the renderer hands to the display, from any thread. */
void host_present_stall_note(void);
/* The guest's VISR_PRESENT_STEADY hint: frames present steadily (0 during map loads and movies). */
void host_present_stall_steady(int steady);
