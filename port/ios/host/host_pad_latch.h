/* Presses of a hardware controller shorter than one guest input frame.

   The guest polls a controller's state once per frame, and between two of its reads SDL can take in both a press and
   its release: at 30 fps a quick D-pad tap was never seen. The press is latched from SDL's own event, on the thread
   that takes it in, until one guest input frame has read it (host_touch_latch.h, the rule the touch controls and the
   Siri Remote follow). Every host reads its hardware controllers through this; the touch controls' and the remote's
   own pads have their own latches.

   The limit: SDL polls the system's controller state, so a tap that starts and ends between two of SDL's own updates
   makes no event and stays unseen. */
#ifndef HALO_HOST_PAD_LATCH_H
#define HALO_HOST_PAD_LATCH_H

#include <stdint.h>
typedef struct SDL_Gamepad SDL_Gamepad; /* as SDL_gamepad.h has it: the shared probe stubs build without SDL */

/* A press nothing reads (the game is loading) is dropped after this long, so it cannot act late. */
#define HOST_PAD_LATCH_MAX_NS 250000000ull

/* An axis past this, of 32767, is a stick pushed over or a trigger pulled: more than any stick drifts at rest. */
#define HOST_PAD_AXIS_OVER 8000

/* Whether a hardware controller's button counts as down for this guest input frame. Any thread. */
int host_pad_button(SDL_Gamepad *pad, int button);
/* A hardware controller's axis; a trigger pulled and let go since the last frame still reads as far as it went. */
int host_pad_axis(SDL_Gamepad *pad, int axis);
/* A new guest input frame: retires the presses the last one read. While `blocked` (a system sheet has the input) every
   press is dropped, so none acts when the sheet closes. */
void host_pad_latch_frame(int blocked);
/* Drops every press. */
void host_pad_latch_reset(void);
/* Whether the player pressed a button, or pushed a stick or trigger well over, on this controller (an SDL_JoystickID)
   since the last call: which of the connected ones is in someone's hands (host_gamepad_seats.h). Counts presses made
   while the game takes no input, and forgets them when the controller goes away. */
int host_pad_used(uint32_t id);
#endif
