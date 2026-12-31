/* The saved game's writer in the host (port/runtime/save_writer.h has the rules): the guest's
   imports, and what the host itself calls around them. */
#ifndef HOST_SAVE_WRITER_H
#define HOST_SAVE_WRITER_H

#ifdef __APPLE__
#include <TargetConditionals.h> /* apple-only */
#endif

/* at startup, before the game: removes what a run that ended early left in <save_root>/z, and the checkpoint
   file builds before this one kept there (save_writer_clean) */
void host_save_writer_start(const char *save_root);
/* the guest is about to unlink path: a saved game being deleted is not written again behind it */
void host_save_writer_unlinking(const char *path);
/* waits, at most seconds, for a saved game, a profile or a game type that is being written or about to be; the log says
   how long it took and whether anything still was. 0 when anything was. */
int host_save_writer_wait(double seconds);
/* How long leaving the app waits for one. A slow or busy device has taken more than two seconds over the full sync
   alone, and a save given up on is lost. Nothing waits when nothing is being written, and a system that ends the app
   sooner leaves what giving up sooner would have. */
#define HOST_SAVE_WRITER_LEAVING_SECONDS 10
/* What host_exit may take in all: the wait above, the Apple TV's backup and the last upload. It holds the main thread, and
   iOS, tvOS and visionOS end an app that has not answered a change of scene (the home button pressed during the exit)
   within about ten seconds, so the three share less than that there. A Mac has no such limit. */
#define HOST_LEAVING_SECONDS (TARGET_OS_OSX || TARGET_OS_MACCATALYST ? 13 : 9)
/* The app is leaving the foreground: a thread of its own (never the caller's, which is the main thread) waits,
   at most seconds, for what is being written, and the log says whether anything still was. It starts no write
   and does not hold the app awake: the caller's background task does that, and a write cut short by a
   suspension leaves the old file (save_writer.h). */
void host_save_writer_wait_in_background(double seconds);

/* the guest's imports (guest_host.h): paths are host paths, as the guest's own file calls pass them */
int host_save_checkpoint_store(const void *image, unsigned int size, const char *session_path, const char *target_path);
int host_save_checkpoint_load(void *image, unsigned int size);
void host_save_withdraw_folder(const char *folder_path);
void host_save_folder_removing(const char *folder_path);
void host_save_folder_removed(void);
int host_save_checkpoint_failed(void);
int host_save_write_now(const char *session_path, const char *target_path, const void *image, unsigned int size);
int host_save_replace_file(const char *session_path, const char *target_path, const void *data, unsigned int size);
int host_save_copy_file(const char *session_path, const char *from_path, const char *to_path);
void host_save_file_pending(int change);
int host_save_writes_pending(void);

#endif
