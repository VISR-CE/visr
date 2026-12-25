/* "Can this player play?" (host_play_inputs.h): every kind of input alone is enough, any set of them is, and
   only none at all is not. The class: a test of one known device standing in for "has a way to play". */
#include "host_play_inputs.h"
#include <assert.h>
#include <stdio.h>

int main(void) {
    unsigned set;

    assert(!host_play_inputs_can_play(0));
    assert(!host_play_inputs_can_play(host_play_inputs(0, 0)));
    for (set = 1; set < 1u << HOST_PLAY_INPUT_KINDS; set++)
        assert(host_play_inputs_can_play(set));
    /* each test's answer reaches its own kind, and a nonzero answer of any value counts */
    assert(host_play_inputs(1, 0) == HOST_PLAY_INPUT_GAMEPAD);
    assert(host_play_inputs(0, 1) == HOST_PLAY_INPUT_AIM_CONTROLLERS);
    assert(host_play_inputs(7, 0) == HOST_PLAY_INPUT_GAMEPAD);
    assert(host_play_inputs(1, 1) == (HOST_PLAY_INPUT_GAMEPAD | HOST_PLAY_INPUT_AIM_CONTROLLERS));
    /* the tracked controllers alone, which take no port: the case the note got wrong */
    assert(host_play_inputs_can_play(host_play_inputs(0, 1)));
    /* bits past the kinds are not ways to play */
    assert(!host_play_inputs_can_play(1u << HOST_PLAY_INPUT_KINDS));
    printf("PASS: any one of %d kinds of input can play, and none cannot\n", HOST_PLAY_INPUT_KINDS);
    return 0;
}
