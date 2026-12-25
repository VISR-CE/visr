/* A saved game's folder (<root>\UDATA\<id>\, port/linux/src/xbox_xapi.c), as the game's listing of them needs it. */
#ifndef HALO_SAVE_FOLDER_H
#define HALO_SAVE_FOLDER_H

/* Not zero: the folder certainly holds nothing of the player's. It has no file but the metadata file with its name,
hidden files (a temporary file of a write the app ended, or the system's own) and a savegame.bin of zeros, which is how
a new profile's is made. That is what an app ended while it made, renamed or deleted a profile leaves. A folder that
cannot be listed, or a file that cannot be read whole, is taken to hold something. */
int halo_save_folder_holds_nothing(const char *directory);

/* Not zero: every file of the player's in the folder is in `other` too, byte for byte, so deleting the folder loses
nothing. The files halo_save_folder_holds_nothing looks past are not the player's here either. */
int halo_save_folder_is_copied(const char *directory, const char *other);

#endif
