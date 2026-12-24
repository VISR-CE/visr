/* What reaches the player's facing from every look source while a screen holds the input, a pause included:
get_local_player_input_blob's look block (source/game/player_control.c) over fakes of its edges. The mouse and the
turn warp hand over what they gathered since they were last asked, as the real ones do. tools/test_look_hold.py */
#include <math.h>
#include <stdio.h>
#include <string.h>

typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define TICKS_PER_SECOND 30.f
#define _real_epsilon 0.0001f
#define DEGREES_TO_RADIANS(value) ((value) * 0.0174532925f)
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define match_assert(file, line, condition) ((void)(condition))
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address)
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4

typedef struct { real yaw, pitch; } real_euler_angles2d;
struct block { long count; void *address; };
struct game_globals_player_information { real stun_turning_penalty; };
struct globals { struct block player_information; };
struct unit_datum { struct { real body_stun; } unit; };
struct player_control { short zoom_level; long target_object_index; real autoaim_level, magnetism_level,
	look_acceleration_time; real_euler_angles2d desired_angles; };
struct player_datum { long unit_index; };
struct game_input_state { byte buttons[16]; };
struct input_blob { struct { real i, j; } throttle; real_euler_angles2d facing_delta; };
struct game_globals_player_control { struct block look_function; real look_acceleration_time, look_acceleration_scale,
	look_pegging_threshold, magnetism_friction, magnetism_adhesion; };
enum { _button_scope_zoom = 5 };

static struct game_globals_player_information information;
static struct globals globals = { { 1, &information } };
static struct unit_datum unit;
static real_euler_angles2d network_seat_stick_delta[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
static real player_look_yaw_rate[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
static boolean controls_enable_doubled_spin, controls_swap_doubled_spin_state, player_magnetism_flag = TRUE;

static boolean paused, screen[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
static int warp, warp_held;
static float mouse, warp_turn, head;

static struct globals *scenario_get_game_globals(void) { return &globals; }
static struct unit_datum *unit_get(long index) { (void)index; return &unit; }
static real unit_get_zoom_magnification(long index, short level) { (void)index; (void)level; return 1.f; }
static real evaluate_piecewise_linear_function(short count, void *values, real x) { (void)count; (void)values; return x; }
static long local_player_aim_assist(short local, real *a, real *m, real_euler_angles2d *p, real_euler_angles2d *v)
{ (void)local; *a = *m = 0.f; memset(p, 0, sizeof(*p)); memset(v, 0, sizeof(*v)); return NONE; }
static real game_time_get_speed(void) { return 1.f; }
static boolean game_players_are_double_speed(void) { return FALSE; }
static boolean game_time_get_paused(void) { return paused; }
static boolean ui_widgets_hold_player_input(short local) { return screen[local]; }
static boolean player_control_camera_control_is_active(void) { return !paused; }
static boolean player_control_camera_control_disabled(void) { return FALSE; }
int halo_linux_mouse_aiming(short index) { (void)index; return 0; }
int halo_controller_hand_aiming(short local) { (void)local; return 0; }
int halo_controller_network_head_camera(short local) { (void)local; return 0; }
int halo_head_look_no_magnetism(short index, float level) { (void)index; (void)level; return 0; }
int photo_mode_active(void) { return 0; }
/* fake: hands over the motion the probe gathered, once */
int halo_linux_mouse_look(short index, real *yaw, real *pitch)
{
	*yaw = *pitch = 0.f;
	if (index != 0 || mouse == 0.f)
		return 0;
	*yaw = *pitch = mouse;
	mouse = 0.f;
	return 1;
}
/* fake: answers whether the case runs under the warp */
int host_turn_warp_presenting(void) { return warp; }
/* fake: hands over the turn the probe gathered, once */
float host_turn_warp_take(void) { float taken = warp_turn; warp_turn = 0.f; return taken; }
/* fake: the turn has no pitch in it */
float host_turn_warp_take_pitch(float scale) { (void)scale; return 0.f; }
/* fake: the look and its curve go to no presenter */
void host_turn_warp_look(const float *values, int count) { (void)values; (void)count; }
/* fake: the turn is in the game's own look */
int host_turn_warp_option(int which) { (void)which; return 1; }
/* fake: the pixels go to no presenter */
void host_turn_warp_mouse_take(float a, float b, float c, float d) { (void)a; (void)b; (void)c; (void)d; }
int halo_turn_warp_inverted(short index) { (void)index; return 0; }
void halo_linux_mouse_scale(float *a, float *b) { *a = *b = 1.f; }
void platform_mouse_unread(float *x, float *y) { *x = *y = 0.f; }
/* fake: records the hold the checks read back */
void host_turn_warp_held(int held) { warp_held = held; }
static int halo_stereo_head_look(short index, float pitch, float *yaw, float *out)
{ (void)index; (void)pitch; *yaw = head; *out = 0.f; return head != 0.f; }

/* PRODUCTION_HOLD */

/* one frame of a player's look; the stick is as input_abstraction_update leaves it, 0 under a screen */
static real_euler_angles2d frame(short local_player_index, real stick)
{
	static struct player_control controls[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
	struct player_control *control = &controls[local_player_index];
	struct player_datum datum = { 1 }, *player = &datum;
	struct game_input_state state = { { 0 } }, *input_state = &state;
	struct input_blob blob = { { 0 } }, *input = &blob;
	real curve[2] = { 0.f, 1.f };
	struct game_globals_player_control table = { { 2, curve }, 1.f, 1.f, 2.f, 0.f, 0.f }, *constants = &table;
	short gamepad_index = local_player_index;
	boolean replay_head_look = FALSE;
	real clamped_yaw = stick, clamped_pitch = 0.f, look_yaw_rate = 1.f, look_pitch_rate = 1.f;
	real time_delta_sec = 1.f / TICKS_PER_SECOND;

	boolean look_held = player_look_held(gamepad_index);

	(void)look_held;
	control->zoom_level = NONE;
	/* PRODUCTION_LOOK */
	return blob.facing_delta;
}

static int failures;
static void expect(const char *what, real got, real want)
{
	if (fabsf(got - want) > 0.0001f)
	{
		fprintf(stderr, "%s: turned %.3f, expected %.3f\n", what, got, want);
		failures++;
	}
}

int main(void)
{
	real_euler_angles2d turn;

	/* play: each source turns the player */
	expect("play, stick", frame(0, 0.5f).yaw, 0.5f);
	mouse = 2.f;
	turn = frame(0, 0.f);
	expect("play, mouse", turn.yaw, 2.f);
	expect("play, mouse pitch", turn.pitch, 2.f);
	warp = 1;
	warp_turn = 3.f;
	expect("play, the warp's stick", frame(0, 0.f).yaw, 3.f);
	expect("play, the warp is not held", (real)warp_held, 0.f);
	warp = 0;

	/* a network game's menu: the game runs on behind it */
	screen[0] = TRUE;
	mouse = 2.f;
	turn = frame(0, 0.f);
	expect("network menu, mouse", turn.yaw, 0.f);
	expect("network menu, mouse pitch", turn.pitch, 0.f);
	warp = 1;
	warp_turn = 3.f;
	expect("network menu, the warp's stick", frame(0, 0.f).yaw, 0.f);
	expect("network menu, the warp is held", (real)warp_held, 1.f);
	warp = 0;
	head = 0.25f;
	mouse = 2.f;
	expect("network menu, the head alone turns the view", frame(0, 0.f).yaw, 0.25f);
	expect("network menu, the seat's stick turn", network_seat_stick_delta[0].yaw, 0.f);
	head = 0.f;
	expect("another player's menu", frame(1, 0.5f).yaw, 0.5f);
	/* the frame it closes in still has what was gathered under it */
	screen[0] = FALSE;
	mouse = 2.f;
	head = 0.25f;
	expect("network menu closes, mouse", frame(0, 0.f).yaw, 0.25f);
	head = 0.f;
	mouse = 2.f;
	expect("play again, mouse", frame(0, 0.f).yaw, 2.f);

	/* the campaign's pause: motion gathers and is not applied at the resume */
	screen[0] = paused = TRUE;
	mouse += 2.f;
	warp_turn += 3.f;
	warp = 1;
	expect("pause", frame(0, 0.f).yaw, 0.f);
	mouse += 2.f;
	screen[0] = paused = FALSE;
	expect("resume", frame(0, 0.f).yaw, 0.f);
	warp = 0;
	mouse = 2.f;
	expect("play after the resume", frame(0, 0.f).yaw, 2.f);
	/* another player's pause stops this one's game too */
	paused = TRUE;
	mouse = 2.f;
	frame(0, 0.f);
	paused = FALSE;
	expect("resume from another player's pause", frame(0, 0.f).yaw, 0.f);
	return failures != 0;
}
