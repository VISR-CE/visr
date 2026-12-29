/* One axis of player one's look or movement when two pads give it: the virtual pad (the touch controls, the Siri
   Remote) and the hardware controller. The one pushed farther wins. The game's pad reads (host_touch.m, host_tv.m) and
   the turn warp's sample of the look stick (host_turn_warp.m) both use it, so that they see the same stick. */
#ifndef HALO_HOST_AXIS_MERGE_H
#define HALO_HOST_AXIS_MERGE_H
#include <math.h>

/* any unit: an SDL axis (every value is exact as a float) or -1 to 1 */
static inline float host_axis_merge(float virtual_pad, float hardware) {
    return fabsf(hardware) > fabsf(virtual_pad) ? hardware : virtual_pad;
}
#endif
