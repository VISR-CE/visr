#ifndef HOST_DUO_DUAL_POLICY_H
#define HOST_DUO_DUAL_POLICY_H

#include <stdint.h>
#include "host_posture.h"

/* Duo two-screen play (display.two_screens): player 1 on the upright half of
   the inner display, where they were before player 2 joined, and player 2 on
   the outer display (HALO_VIEW_COVER). The fold posture comes
   from host_posture.h; the upright half is its laptop-L upper half, which
   host_external.m already renders into, so this file only decides whether to
   run the camera session that keeps the cover scene alive, and checks and
   fits the two player crops. */
struct host_duo_dual_input {
    enum host_duo_mode { HOST_DUO_AUTO, HOST_DUO_ON, HOST_DUO_OFF } mode;   /* display.two_screens; ON ignores strain */
    int has_cover;   /* a display that folds with a cover the camera accessory reaches: what the device reports, not its model */
    int app_active;   /* on screen: in the foreground, active or not */
    enum host_posture posture;
    /* Whether the laptop L's upper half is the one with the outer display on
       its back (host_duo_dual_cover_upright); otherwise the cover faces the
       table. */
    int cover_upright;
    unsigned local_players;   /* taking part on this device, in a game or on their way into one */
    enum host_duo_permission { HOST_DUO_PERMISSION_UNASKED, HOST_DUO_PERMISSION_GRANTED,
        HOST_DUO_PERMISSION_REFUSED, HOST_DUO_PERMISSION_RESTRICTED } permission;
    /* what the player answered the game's own question, which comes before the system's prompt; none, the question; not now holds for the launch */
    enum host_duo_answer { HOST_DUO_UNANSWERED, HOST_DUO_YES, HOST_DUO_NOT_NOW } answer;
    int other_output;   /* an external display has the game's picture, so the presenter gives the cover none */
    int strained;   /* host_duo_dual_strained: the camera and second display wait */
    int closed;     /* the device's hinge says so: the game's picture is on the cover */
};

/* debug.duo_dual_simulate's input: a device with a cover, held in the laptop L, whose camera permission is the setting's */
struct host_duo_dual_input host_duo_dual_simulated(struct host_duo_dual_input input, const char *permission);
/* debug.duo_dual_simulate_closed and debug.duo_dual_simulate_flat: whether the simulated device is so now, shown
   seconds after its first picture (negative: none yet). "true": always; "25": from 25 s on; "25-40": from 25 s until 40 s,
   so that a capture can close the device and open it again with a menu up; anything else, never. */
int host_duo_dual_simulated_now(const char *value, double shown);
/* "auto", "on" or "off"; "true" and "false" are what the setting was before. Anything else is auto. */
enum host_duo_mode host_duo_dual_mode(const char *value);
/* Low Power Mode or critical heat (NSProcessInfoThermalState, 3) ends two-screen play; it returns at fair heat (1) with
   Low Power Mode off, so that heat near a limit does not turn the cover on and off. */
int host_duo_dual_strained(int was, int low_power, int thermal);

/* Whether a question could ever come up: not on a device that has not got the second display. */
int host_duo_dual_device(enum host_duo_mode mode, int folds, int simulate);

/* The notice that camera access is refused, told once ever: due while it is wanted and has not been told, and noted as
   told (kept for later launches) only once the game has shown it. */
struct host_duo_notice { int due, told; };
/* kept: told in an earlier launch. Returns 1 when telling must be kept now. A simulated refusal reads and keeps nothing. */
int host_duo_notice_step(struct host_duo_notice *notice, int wanted, int kept, int simulate, int shown);

/* The outer display sits behind one native half of the inner display (the
   bottom of the portrait panel, measured on a device: the upright cover
   half read PortraitUpsideDown; debug.duo_cover_half=top flips it). In a
   portrait scene, the upper half is that half when the scene's orientation
   puts the native bottom on top. UIKit orientations: 1 portrait, 2 upside
   down; anything else (landscape, unknown) is not a laptop L and answers 0. */
int host_duo_dual_cover_upright(int interface_orientation, int cover_native_top);

struct host_duo_dual_decision {
    int want_camera_session;
    int ask_question;     /* at a second player's joining, in any posture: not at launch, not at folding */
    int ask_permission;   /* the system's prompt, only after a yes */
    int closed;           /* two players and one small display: player 1's view is the game's one view, whatever the permission */
    int notice;           /* where the cover would be in use but camera access is refused */
    const char *reason;
};

struct host_duo_rect { double x, y, width, height; };

/* The camera is for two players (three or four share the ordinary split), and only the laptop L has an upright half with the outer display behind it:
   flat open and book L show the whole inner screen, closed shows nothing. */
struct host_duo_dual_decision host_duo_dual_decide(struct host_duo_dual_input input);
/* Two normalized xywh rectangles in player order, with player 1 above player 2.
   Insets and gaps are valid; overlapping or out-of-bounds crops are not,
   allowing two float rounding steps when adding normalized edges. */
int host_duo_dual_viewports_valid(unsigned count, const float rects[8]);
/* A view's crop (xy, then size, fractions of a width x height picture) trimmed about its center to its display's shape,
   where the two differ only by the whole lines and columns a view is made of: the display is then filled, with no bars.
   A crop of another shape (a movie's) is left whole. */
void host_duo_dual_trim(const float crop[4], double width, double height, struct host_duo_rect destination, float out[4]);
/* The part of a display clear of what covers it: insets are left, right, top, bottom, fractions of the display. A
   whole frame the cover is given is laid out for the game's own screen alone, so the cover shows it inside this
   (a picture's layout never depends on another display). Insets that leave nothing give the whole display. */
struct host_duo_rect host_duo_dual_safe(struct host_duo_rect display, const float insets[4]);
/* The covered areas a display reports, kept to their own shapes: one that wholly contains another (the cover reports
   its camera lens and a larger block around it) is dropped, so what is laid out clear of them clears the lens alone.
   holes are left, top, right, bottom fractions; returns how many are kept, compacted in order. */
int host_duo_dual_innermost(float (*holes)[4], int count);
/* Aspect-fit the source inside destination, preserving its center. Invalid
   rectangles or source sizes return an empty rectangle. */
struct host_duo_rect host_duo_dual_fit(struct host_duo_rect destination,
                                    double source_width, double source_height);

/* The camera session's life. A session nobody wants is stopped and given up, whether or not it runs at that moment: an
   interrupted one (the background, a call, another camera app) does not run, and the system resumes it by itself.
   Failed starts are tried three times, two seconds apart, between interruptions. */
enum { HOST_DUO_CAPTURE_ATTEMPTS = 3 };
enum host_duo_capture_action { HOST_DUO_CAPTURE_NOTHING, HOST_DUO_CAPTURE_START, HOST_DUO_CAPTURE_GIVE_UP };
struct host_duo_capture {
    int interrupted;
    unsigned attempts;
    double retry_after;
};
/* After every event, and again after acting on the answer until there is nothing to do. exists: there is a session;
   running: it says it runs. */
enum host_duo_capture_action host_duo_capture_step(struct host_duo_capture *capture, int wanted, int exists,
                                                   int running, double now);
void host_duo_capture_interruption(struct host_duo_capture *capture, int ended);
/* The session broke: it is given up now, and another may be tried. */
void host_duo_capture_failed(struct host_duo_capture *capture, double now);

/* The outer display's frame pacing, reported once per HOST_DUO_PACING_FRAMES frames of the game while the cover is
   connected. The caller locks: frames are noted by the presenter, shown times by the drawables' handlers. */
enum { HOST_DUO_PACING_FRAMES = 600 };
struct host_duo_pacing {
    unsigned frames, missing, unshown, intervals;
    double last;
    float interval[HOST_DUO_PACING_FRAMES];
    /* when each display showed a frame, until both have (by frame id) */
    struct { uint64_t frame; double shown[2]; } pair[8];
    unsigned lags;
    float lag[HOST_DUO_PACING_FRAMES];
};
struct host_duo_pacing_report {
    unsigned frames, shown, missing, unshown;  /* missing: no cover drawable was ready; unshown: given up by the system */
    unsigned late;                             /* intervals over 1.5 times the median */
    double median, longest;                    /* seconds */
    unsigned lags;                             /* frames both displays were seen to show */
    double lag, lag_longest;                   /* the cover's time after the inner display's, median and longest, seconds */
};
/* One game frame: whether a cover drawable was there for it. Returns 1 and fills *out at the end of a window. */
int host_duo_pacing_frame(struct host_duo_pacing *pacing, int had_drawable, struct host_duo_pacing_report *out);
/* A cover drawable's presentedTime (0 when it was not shown). */
void host_duo_pacing_shown(struct host_duo_pacing *pacing, double presented_time);
/* A display's presentedTime of a frame (cover 0: the inner display's), for the lag between the two. */
void host_duo_pacing_pair(struct host_duo_pacing *pacing, uint64_t frame, int cover, double presented_time);
#endif
