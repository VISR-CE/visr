/* display.turn_warp: the guest side of the turn-warp presenter (port/ios/host_turn_warp.m), which shows the
first-person view re-aimed to the newest look input at the display's refresh rate. */
#ifndef TURN_WARP_GUEST_H
#define TURN_WARP_GUEST_H

/* the host presenter */
int host_turn_warp_active(void);
int host_turn_warp_presenting(void);
float host_turn_warp_rate(void);
float host_turn_warp_rate_pitch(void);
float host_turn_warp_age(void);
float host_turn_warp_shown_in(void);
float host_turn_warp_middle(float x, float y, float z, int tick, float *added);
int host_turn_warp_option(int which);
void host_turn_warp_guard(float free_ticks, int cut, int carried);
float host_turn_warp_overscan_drawn(void);
void host_turn_warp_camera(float pitch, float added_yaw, float tangent_x, float tangent_y);
void host_turn_warp_position(float x, float y, float z, float yaw, float added_pitch, int tick, float p22, float p32);
/* the presenter's half of the debug status line: what it shows, the screen's rate and the game's frame rate */
void host_turn_warp_label(char *text, unsigned long size);

/* render_interpolation.c */
int render_interpolation_turn_warp(real *added_yaw, real *added_pitch);
int render_interpolation_turn_warp_frame(int made, int first_player, int zoomed);
/* the A/B switch: flips it and returns whether SMOOTH VIEW is now on; and whether it is on */
int render_interpolation_turn_warp_switch(void);
int render_interpolation_turn_warp_switched_on(void);

#endif
