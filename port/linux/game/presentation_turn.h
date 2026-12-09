/* SPDX-License-Identifier: Apache-2.0 */
#ifndef PRESENTATION_TURN_H
#define PRESENTATION_TURN_H

/* display.presentation_turn: how far past the player's facing a frame's camera turns, so a turn the stick makes
advances with the time each frame is shown (render_interpolation.c, late_look). Any display whose frames' presentation
times are known; the headset's smooth turn and a flat picture's stick alike.

The facing is turned up to the loop clock's read, and the frame is seen a lead later. The lead differs from frame to
frame (a tick, the display's wait, a frame held for one refresh more; in the headset the system re-aims a late frame by
the head alone), so a steady turn is seen in unequal steps. Here the camera turns on by the stick's rate over the part
of the lead past a constant, and the turn shown is the stick's as of the presentation less that constant:

    extra = rate * (lead - constant)

Where the lead does not vary (a steady frame rate) the constant is the lead and the extra is nothing.

The constant is the shortest lead of the last second and a half (PRESENTATION_TURN_BUCKETS of them), so extra never points against the turn:
no frame shows an older turn than it would without. KNOWN_UNTIL says how far the stick's turn is known: the clock's
read, or the camera's moment when display.late_look read the stick again there. The constant is then the shortest lead
from that moment, and the turn is seen that much sooner.

Past KNOWN_UNTIL the turn is a guess that the stick stays where it is. When it lets go, the facing stops and the extra
eases back over PRESENTATION_TURN_EASE_MS, so the picture passes its resting place by at most the rate times the longest
lead past the constant (never more than PRESENTATION_TURN_MAXIMUM_MS of it). A turn the other way drops what is left
of the old one at once: kept, it would hold the new turn back.

The picture alone: nothing here is read by the game. */

#define PRESENTATION_TURN_AXES 2
#define PRESENTATION_TURN_BUCKETS 8
#define PRESENTATION_TURN_BUCKET_MS 200.0
#define PRESENTATION_TURN_MAXIMUM_MS 45.0
#define PRESENTATION_TURN_EASE_MS 100.0
/* a presentation this long after its clock read, or not after it, is a load or a hitch, not a lead */
#define PRESENTATION_TURN_LEAD_LIMIT_MS 200.0
/* a longer time than this between two presentations is a gap: what was turning or easing is not carried over it */
#define PRESENTATION_TURN_GAP_MS 250.0
/* the constant rises to a longer shortest lead at 2% of time: at most 2% of the turn's rate, not a step */
#define PRESENTATION_TURN_RISE 0.02
/* a stick this near rest gives no rate of its own: a turn with it there is the other stick's look */
#define LATE_LOOK_STICK_AT_REST 0.01f
/* radians a second: a faster turn is a respawn's or a script's, not the stick's */
#define PRESENTATION_TURN_FASTEST 12.0f

struct presentation_turn
{
	double shortest[PRESENTATION_TURN_BUCKETS]; /* each bucket's shortest lead, in milliseconds */
	int bucket, buckets;
	double bucket_ms;                           /* the time the newest bucket covers so far */
	double constant;                            /* milliseconds; meaningful once buckets is not 0 */
	double presentation;                        /* the last frame's */
	double span;                                /* the last frame's lead past the constant, in milliseconds */
	struct presentation_turn_axis
	{
		float rate;                             /* the last frame's rate */
		float turning;                          /* the part of the last extra the rate made */
		float easing;                           /* the part left over from a rate that fell */
	} axes[PRESENTATION_TURN_AXES];
};

struct presentation_turn_frame
{
	double clock_read, known_until, presentation; /* milliseconds on one clock */
	float rate[PRESENTATION_TURN_AXES];           /* the stick's turn: yaw (left positive) and pitch, radians a second */
};

void presentation_turn_reset(struct presentation_turn *state);

/* this frame's extra turn in radians, an axis each; once a frame, with a rate of 0 while the stick is at rest. 0 for a
frame whose lead is no lead */
void presentation_turn_step(struct presentation_turn *state, const struct presentation_turn_frame *frame,
	float extra[PRESENTATION_TURN_AXES]);

#endif
