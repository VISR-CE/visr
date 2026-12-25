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

typedef struct defaults_backup_store {
	void *context;
	/* the archive last stored: 1 with a malloc'd copy the caller frees, 0 when there is none */
	int (*get)(void *context, unsigned char **data, size_t *size);
	/* replaces the stored archive; 0 on success */
	int (*set)(void *context, const unsigned char *data, size_t size);
	void (*log)(void *context, const char *message);
} defaults_backup_store;

typedef struct defaults_backup_summary {
	int files;          /* files in the archive, or files put back */
	int units_left_out; /* save: units past the budget */
	size_t bytes;       /* save: the archive's size */
	int stored;         /* save: 1 when the archive differed from the stored one and was written */
	int kept_previous;  /* save: 1 when the folder had lost config.toml (a purge) and the stored archive was kept */
	int dropped;        /* save: files taken out of the stored archive after the store refused the new one */
	int failed;         /* restore: files that could not be written back */
} defaults_backup_summary;

/* Whether a store whose other keys take `others` bytes may replace an archive of `stored` bytes with one of `size`.
   One no larger than the stored one always may: the total only falls, and the system already took more. */
int defaults_backup_fits(size_t others, size_t stored, size_t size);

/* Builds the archive of `data_root` (config.toml beside save/) within `limit` bytes and stores it when it differs
   from the one stored. A folder without config.toml (a purge, not a player's deletion) never replaces a stored
   archive that holds files: that archive is what the next launch restores from. A config.toml that is there but past
   the budget is left out like any other unit, and the rest is stored. Returns 0, or -1 when the store refused it: then the files the player
   removed still leave the stored archive, which gets smaller by it, so no restore brings them back. */
int defaults_backup_save(const char *data_root, const defaults_backup_store *store, size_t limit,
                         defaults_backup_summary *summary);

/* Puts back every file in the stored archive that is missing under `data_root`, with its modification time.
   Returns 0 (also when nothing is stored), or -1 when the archive is damaged or a file could not be written. */
int defaults_backup_restore(const char *data_root, const defaults_backup_store *store,
                            defaults_backup_summary *summary);

#ifdef __cplusplus
}
#endif

#endif
