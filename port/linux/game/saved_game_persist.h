/* port: the campaign's saved game (a profile's savegame.bin) is written at every checkpoint, where the
Xbox game wrote it only at Save and Quit: a phone, a headset or an Apple TV ends an app without warning.
The host writes the file (port/runtime/save_writer.h): whole, on a thread of its own at a checkpoint,
from the copy of the game state it keeps as the session's checkpoint. */
#ifndef __SAVED_GAME_PERSIST_H
#define __SAVED_GAME_PERSIST_H

/* Whether the player started this level, rather than a replay, a scripted run or the app itself. A level the player did
not start neither reads nor writes the player's saved game, and records nothing in the player's profile. */
boolean saved_game_run_is_the_players(void);

/* Whether this game has a saved game to write at all: the campaign, one player, with a profile, not in a
network game and not a replay (which plays under the device's own profile and must leave its saved game
alone). Save and Quit and the checkpoint ask the same question. */
boolean saved_game_persist_allowed(void);

/* The Apple builds' checkpoint (game_state_write_to_file and game_state_read_from_file call these where the
desktop builds use the file z:\savegame.bin). store: the host keeps a copy of the image as the session's
checkpoint and, when saved_game_persist_allowed and saves.checkpoint_persist say so, writes it to the profile's
saved game on its own thread; the game's thread touches no file. FALSE when the copy could not be kept. load: that
copy, into image, for a revert; FALSE when there is none. Both are FALSE on a build without a host. */
boolean saved_game_persist_checkpoint_store(const void *image, long size);
boolean saved_game_persist_checkpoint_load(void *image, long size);

/* Save and Quit: the image (the game state, as reverted to its checkpoint) becomes the saved game before
this returns TRUE; FALSE, and the saved game is the one it was. */
boolean saved_game_persist_write_now(const void *image, long size);

/* A profile's or a game type's file (blam.sav, blam.lst; path is the game's, as u:\...): data is the whole
file before this returns TRUE; FALSE, and the file is whatever it was, the old one or none. Every write of
such a file goes through here. On the Apple builds the host's writer replaces the file (a temporary file,
synced, renamed into place), so an app ended at any moment leaves the old file or the new one; the desktop
builds, which have no host, write in place as the game always did. Any thread. */
boolean saved_game_persist_replace_file(const char *path, const void *data, long size);

/* A copy of a save file to a new path (a rename makes a new folder for a profile and copies its file and its
campaign's saved game into it): to_path holds all of from_path's bytes before this returns TRUE; FALSE, and
to_path is whatever it was. The Apple builds copy through the host's writer, as above; the desktop builds use
the system's copy. Any thread. */
boolean saved_game_persist_copy_file(const char *from_path, const char *to_path);

/* An asynchronous write of such a file (the profile and game type write threads): TRUE where the game asks
for it, FALSE when its thread is done or was never made. The host waits for what is pending when the app
goes to the background or exits. */
void saved_game_persist_write_pending(boolean pending);
/* TRUE while a checkpoint or such a file is still to be written, or is being written. It does not wait. Any thread. */
boolean saved_game_persist_writes_pending(void);

/* A profile, a game type or a checkpoint that could not be saved (a full disk) is told to the player, once a run:
one line on each local player's screen in a game, when no cutscene plays and the game is not paused, or the dialog Save
and Quit has at the main menu. note_failure: a file of the player's could not be made, or its write never got as
far as replace_file (which says so itself).
Any thread. update: once a frame, from the game loop. */
void saved_game_persist_note_failure(void);
void saved_game_persist_update(boolean main_menu_loaded);

#endif
