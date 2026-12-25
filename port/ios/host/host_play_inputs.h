/* What the player has to play with, and the one answer to "can this player play?" for everything that asks
   (visionOS's "Connect a game controller" note, host_tv.m). A way to play is a kind here: a new one (a hand, a
   keyboard that plays) adds its bit and every asker follows. The class: a note or a gate that tests one device it
   knows of, and so tells a player holding another working input that they have none. */
#ifndef HALO_HOST_PLAY_INPUTS_H
#define HALO_HOST_PLAY_INPUTS_H

enum {
    /* a game controller in a port (the merged pad's hardware controller, host_gamepad_merge.h) */
    HOST_PLAY_INPUT_GAMEPAD = 1u << 0,
    /* the pair of tracked controllers that controller aim owns (host_spatial_owns_sense_controllers): they take no
       port, and play all the same */
    HOST_PLAY_INPUT_AIM_CONTROLLERS = 1u << 1,
    HOST_PLAY_INPUT_KINDS = 2
};

/* the kinds present, from each one's own test */
static inline unsigned host_play_inputs(int gamepad, int aim_controllers) {
    return (gamepad ? HOST_PLAY_INPUT_GAMEPAD : 0u) | (aim_controllers ? HOST_PLAY_INPUT_AIM_CONTROLLERS : 0u);
}

/* any one way to play is enough */
static inline int host_play_inputs_can_play(unsigned inputs) {
    return (inputs & ((1u << HOST_PLAY_INPUT_KINDS) - 1u)) != 0;
}

#endif
