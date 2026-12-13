/*
PHOTO_OVERLAY.H

What photo mode's overlay shows (port/linux/game/photo_mode.c fills it each update; the development AppKit host
draws it, port/macos/host_macos_services.m). It crosses from the guest to the host as it is through
host_photo_mode_overlay (port/runtime/guest/runtime/guest_host.h), so every field is four bytes on both ABIs.
*/

#ifndef PHOTO_OVERLAY_H
#define PHOTO_OVERLAY_H

struct photo_overlay_state
{
	float fov; /* radians; 0 hides the overlay */
	int speed; /* the fly speed step: 2^speed */
	int guides; /* 1 draws the master, safe and tile frames */
	int landmarks; /* the index of the last landmark G recorded, 0 for none */
	float focus_x, focus_y; /* the tile's focus, 0..1 across the master frame */
	float roll_degrees;
	/* a notice to show for a few seconds: the low byte is a PHOTO_NOTICE_* code, the rest a sequence
	number, so a repeated notice still shows again; 0 for none */
	int notice;
};

enum
{
	PHOTO_NOTICE_NONE,
	PHOTO_NOTICE_OUTSIDE_MAP, /* a save was refused: the camera is outside the map */
	PHOTO_NOTICE_BACKUP_FAILED, /* a save was refused: the active framing could not be backed up */
	PHOTO_NOTICE_FRAMING_IGNORED /* a damaged framing, or one outside the map, was skipped */
};

typedef char photo_overlay_state_size_checked[sizeof(struct photo_overlay_state) == 8 * 4 ? 1 : -1];

#endif
