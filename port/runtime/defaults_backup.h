/* A copy of the player's small files (settings, profiles, game types) kept outside the data folder.

tvOS gives an app no lasting storage of its own beyond a small key-value store: the data folder is in Caches, which
the system empties when it needs room, and with it go config.toml, the last-used pointers, every profile and every
game type. The host (host_defaults_backup.m) keeps one archive of those files in that store and, at launch, puts
back any of them the system removed. An existing file is never replaced: the archive only fills gaps.

The archive has a byte budget. Files are taken in priority order (settings, then profiles, then game types; the
newest first within each kind), whole units at a time: a profile's or a game type's folder goes in complete or not at
all. A unit past the budget is left out and logged. Campaign saved games (savegame.bin, tens of megabytes) are never taken.
Built-in profiles are not special-cased: any profile folder in the data folder is a unit like the rest. */
#ifndef DEFAULTS_BACKUP_H
#define DEFAULTS_BACKUP_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Under tvOS's documented 500 KB of NSUserDefaults (the system warns at 512 KB and ends the app near 1 MB),
   leaving room for the app's other keys. */
#define DEFAULTS_BACKUP_LIMIT (384u * 1024u)
/* All of the app's defaults together with the archive: measured on an Apple TV HD, 1,024,000 bytes were stored and
   1,109,264 ended the app, so this stays under what was stored. */
#define DEFAULTS_BACKUP_SYSTEM_LIMIT (1000u * 1000u)
#define DEFAULTS_BACKUP_SYSTEM_STORED (1000u * 1024u)

typedef struct defaults_backup_store {
	void *context;
	/* the archive last stored: 1 with a malloc'd copy the caller frees, 0 when there is none */
	int (*get)(void *context, unsigned char **data, size_t *size);
	/* replaces the stored archive; 0 on success */
	int (*set)(void *context, const unsigned char *data, size_t size);
	void (*log)(void *context, const char *message);
	/* the largest archive it would take now, given the stored one's size (defaults_backup_room); NULL: any */
	size_t (*room)(void *context, size_t stored);
} defaults_backup_store;

typedef struct defaults_backup_summary {
	int files;          /* files in the archive, or files put back */
	int units_left_out; /* save: units past the budget */
	size_t bytes;       /* save: the archive's size */
	int stored;         /* save: 1 when the archive differed from the stored one and was written */
	int kept_previous;  /* save: 1 when the folder was found emptied (a purge) and the stored archive was kept */
	int failed;         /* restore: files that could not be written back */
} defaults_backup_summary;

/* The largest archive a store may take whose other keys take `others` bytes and whose stored archive has `stored`.
   Past DEFAULTS_BACKUP_SYSTEM_LIMIT one as large as the stored one still may: the files the player removed leave it,
   and no total past what was measured to be stored is ever written. */
size_t defaults_backup_room(size_t others, size_t stored);

/* Builds the archive of `data_root` (config.toml beside save/) within `limit` bytes and stores it when it differs
   from the one stored. A folder the system emptied is not one the player deleted from: it lacks the mark an earlier
   pass left in it, so the stored archive's missing files are put back first, also when the running app has written a new
   config.toml since. When they cannot be, or config.toml is still absent, the stored archive that holds files stays:
   it is what the next launch restores from. A config.toml that is there but past
   the budget is left out like any other unit, and the rest is stored. With less room in the store than `limit` the
   archive is built to fit it, the newest first, so a removed file does not stay in it for want of room; with room for
   less than is stored and for less than every file, what is stored stays. Returns 0, or -1 when nothing could be
   stored. */
int defaults_backup_save(const char *data_root, const defaults_backup_store *store, size_t limit,
                         defaults_backup_summary *summary);

/* Called before the first file of a saved game's folder goes (a delete, a rename's last step, a removal that came from
   another device): notes the folder, given by its full path, so that a launch does not put its files back from the
   archive when the app ends before the next pass. The pass drops the note once the archive does not hold the folder,
   or holds one the player made anew under the same name.
   Any other folder is ignored. Returns 0, or -1 when the note could not be written; the removal goes on without it. */
int defaults_backup_removing(const char *data_root, const char *folder);

/* Puts back every file in the stored archive that is missing under `data_root`, with its modification time, except in
   the folders that were being removed. Called at a launch, before anything can remove a folder.
   Returns 0 (also when nothing is stored), or -1 when the archive is damaged or a file could not be written. */
int defaults_backup_restore(const char *data_root, const defaults_backup_store *store,
                            defaults_backup_summary *summary);

#ifdef __cplusplus
}
#endif

#endif
