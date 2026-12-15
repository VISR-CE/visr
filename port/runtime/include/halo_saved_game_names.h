/*
HALO_SAVED_GAME_NAMES.H

Names the saved game's files share between the game (source/saved games/game_state_xbox.c) and the host's writer
(port/runtime/save_writer.h). A saved game of another size (another build's, or a torn one) is moved to its own path
with this suffix before a new one takes its place, replacing an earlier one there: the opener does it on the desktop
builds, the host's writer on the Apple builds. One definition, so the two can never move it to different names
(tools/test_save_atomic.py checks that no other save file spells it).
*/
#ifndef HALO_SAVED_GAME_NAMES_H
#define HALO_SAVED_GAME_NAMES_H

#define SAVED_GAME_ASIDE_SUFFIX ".old"

#endif
