#pragma once

/* A watchdog for frames that stop presenting while the game is in the foreground (the a30 freeze
after unpausing, Dec 10): after debug.present_stall_ms (2000; 0 turns it off) without a present it
logs once, then writes the game thread's and the main thread's backtraces to stderr so the next
freeze leaves evidence. */

/* On the game thread, once, before the game starts. */
void host_present_stall_install(void);
/* At each present the renderer hands to the display, from any thread. */
void host_present_stall_note(void);
