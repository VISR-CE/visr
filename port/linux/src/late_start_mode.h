/* display.late_start's values as numbers, for the game and the host both: the game resolves the setting for the workload
context and scene class in force and hands the host the number (the guest import host_late_start_scene), and the host
reads its own setting with the same function. One definition, so the two cannot name a value differently. */
#ifndef HALO_LATE_START_MODE_H
#define HALO_LATE_START_MODE_H

#include <string.h>

/* (empty, or anything else, is unset: the platform's default) */
enum
{
	FRAME_PACER_LATE_START_UNSET,
	FRAME_PACER_LATE_START_FALSE,
	FRAME_PACER_LATE_START_CLASSIC,     /* "true" */
	FRAME_PACER_LATE_START_EXTENDED,
	FRAME_PACER_LATE_START_EXTENDED_ALL
};

static inline int frame_pacer_late_start_mode(const char *value)
{
	return !strcmp(value, "false") ? FRAME_PACER_LATE_START_FALSE : !strcmp(value, "true") ? FRAME_PACER_LATE_START_CLASSIC :
		!strcmp(value, "extended") ? FRAME_PACER_LATE_START_EXTENDED :
		!strcmp(value, "extended_all") ? FRAME_PACER_LATE_START_EXTENDED_ALL : FRAME_PACER_LATE_START_UNSET;
}

#endif
