/* A pad that changes ports while its player holds a button (source/input/input_xbox.c). The guest's own reading of
one port is included from pad_port_hold.inc, which tools/test_pad_port_hold.py extracts; this file supplies the pads.
Each case reads the ports as input_get_device_states does: one read of every port with a pad, in port order, per update. */
#include <stdio.h>
#include <string.h>

#define TRUE 1
#define FALSE 0
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define MIN(a, b) ((a) > (b) ? (b) : (a))
#define PIN(n, floor, ceiling) ((n) < (floor) ? (floor) : MIN((n), (ceiling)))

typedef unsigned char byte;
typedef unsigned char boolean;
typedef unsigned short word;
typedef struct { short x, y; } point2d;

enum { TICKS_PER_SECOND = 30, UNSIGNED_CHAR_MAX = 255, MAXIMUM_GAMEPADS = 4 };

typedef struct
{
	struct
	{
		word wButtons;
		byte bAnalogButtons[8];
		short sThumbLX, sThumbLY, sThumbRX, sThumbRY;
	} Gamepad;
} XINPUT_STATE;

static unsigned long milliseconds = 1000;
static unsigned long port_pads[MAXIMUM_GAMEPADS];
static XINPUT_STATE port_states[MAXIMUM_GAMEPADS];

static unsigned long system_milliseconds(void)
{
	return milliseconds;
}

static short fix_dead_zone(short value, short dead_range)
{
	return value > -dead_range && value < dead_range ? 0 : value;
}

unsigned long halo_linux_port_pad(short port)
{
	return port_pads[port];
}

#include "pad_port_hold.inc"

enum { A = 0, TRIGGER = 7, START = 12, START_MASK = 0x10 };
enum { NOBODY = 0, FIRST = 11, SECOND = 22 };

static int failures;

#define CHECK(condition) \
	do \
	{ \
		if (!(condition)) \
		{ \
			printf("FAIL line %d: %s\n", __LINE__, #condition); \
			failures++; \
		} \
	} while (0)

static byte ticks(short port, short button)
{
	return input_globals.gamepad_states[port].buttons[button];
}

static void clear(void)
{
	memset(&input_globals, 0, sizeof(input_globals));
	memset(gamepad_button_down_times, 0, sizeof(gamepad_button_down_times));
	memset(pad_holds, 0, sizeof(pad_holds));
	memset(port_pads, 0, sizeof(port_pads));
	memset(port_states, 0, sizeof(port_states));
	pad_hold_update = 0;
}

static void seat(unsigned long first, unsigned long second)
{
	port_pads[0] = first;
	port_pads[1] = second;
	memset(port_states, 0, sizeof(port_states));
}

static void hold(short port, byte a, byte trigger, int start)
{
	port_states[port].Gamepad.bAnalogButtons[0] = a;
	port_states[port].Gamepad.bAnalogButtons[7] = trigger;
	port_states[port].Gamepad.wButtons = start ? START_MASK : 0;
}

/* `read` is a mask of the ports that have a pad */
static void update(int read)
{
	short port;

	milliseconds += 33;
	pad_hold_update++;
	for (port = 0; port < MAXIMUM_GAMEPADS; port++)
	{
		if (read & (1 << port))
			read_port(port, port_states[port]);
		else /* the guest clears a port whose pad left */
			memset(&input_globals.gamepad_states[port], 0, sizeof(input_globals.gamepad_states[port]));
	}
}

/* player 1's pad leaves while player 2 holds buttons: the seats close up */
static void check_moves_down(void)
{
	long down_a, down_start;
	byte before;

	clear();
	seat(FIRST, SECOND);
	hold(1, 255, 0, 1);
	update(3);
	CHECK(ticks(1, A) == 1 && ticks(1, START) == 1);
	update(3);
	update(3);
	before = ticks(1, START);
	down_a = gamepad_button_down_times[1][A];
	down_start = gamepad_button_down_times[1][START];
	seat(SECOND, NOBODY);
	hold(0, 255, 0, 1);
	update(1);
	CHECK(ticks(0, A) >= 2 && ticks(0, START) >= 2);
	CHECK(ticks(0, START) >= before);
	CHECK(gamepad_button_down_times[0][A] == down_a && gamepad_button_down_times[0][START] == down_start);
	CHECK(ticks(1, A) == 0 && ticks(1, START) == 0);
	/* the hold ends as usual, and the next press is a press */
	hold(0, 0, 0, 0);
	update(1);
	CHECK(ticks(0, A) == 0 && ticks(0, START) == 0);
	hold(0, 255, 0, 1);
	update(1);
	CHECK(ticks(0, A) == 1 && ticks(0, START) == 1);
}

/* a button that goes down in the update that moves the pad is a press */
static void check_press_at_the_move(void)
{
	clear();
	seat(FIRST, SECOND);
	update(3);
	seat(SECOND, FIRST);
	hold(0, 0, 0, 1);
	update(3);
	CHECK(ticks(0, START) == 1);
	CHECK(ticks(1, START) == 0);
}

/* a trigger the guest already reads as pulled goes on past the travel that counts as use, and its pad becomes
player 1's */
static void check_trigger(void)
{
	byte threshold;

	clear();
	seat(FIRST, SECOND);
	update(3);
	hold(1, 0, 60, 0);
	update(3);
	CHECK(ticks(1, TRIGGER) == 1);
	hold(1, 0, 200, 0);
	update(3);
	threshold = input_globals.gamepad_states[1].analog_button_thresholds[TRIGGER];
	CHECK(threshold == 200 - 32);
	seat(SECOND, FIRST);
	hold(0, 0, 200, 0);
	update(3);
	CHECK(ticks(0, TRIGGER) >= 2);
	CHECK(input_globals.gamepad_states[0].analog_button_thresholds[TRIGGER] == threshold);
	CHECK(ticks(1, TRIGGER) == 0);
}

/* two pads change places with a button held on each, and one update reads neither */
static void check_swap_with_a_gap(void)
{
	clear();
	seat(FIRST, SECOND);
	hold(0, 255, 0, 0);
	hold(1, 0, 0, 1);
	update(3);
	update(3);
	update(0);
	seat(SECOND, FIRST);
	hold(0, 0, 0, 1);
	hold(1, 255, 0, 0);
	update(3);
	CHECK(ticks(0, START) >= 2 && ticks(0, A) == 0);
	CHECK(ticks(1, A) >= 2 && ticks(1, START) == 0);
}

/* a pad gone for longer than that comes back with a press, not a hold */
static void check_stale(void)
{
	clear();
	seat(FIRST, SECOND);
	hold(1, 0, 0, 1);
	update(3);
	update(3);
	seat(FIRST, NOBODY);
	update(1);
	update(1);
	update(1);
	seat(SECOND, NOBODY);
	hold(0, 0, 0, 1);
	update(1);
	CHECK(ticks(0, START) == 1);
}

/* the first port keeps the longer hold: the touch controls hold START there as a pad arrives */
static void check_longer_hold(void)
{
	byte longer;

	clear();
	seat(FIRST, SECOND);
	hold(0, 0, 0, 1);
	update(3);
	update(3);
	update(3);
	hold(1, 0, 0, 1);
	update(3);
	longer = ticks(0, START);
	seat(SECOND, FIRST);
	hold(0, 0, 0, 1);
	update(3);
	CHECK(ticks(0, START) >= longer);
}

/* a port without a pad (the touch controls alone, or a script) shares no hold with another such port */
static void check_no_pad(void)
{
	clear();
	hold(0, 0, 0, 1);
	update(3);
	update(3);
	hold(1, 0, 0, 1);
	update(3);
	CHECK(ticks(1, START) == 1);
}

/* many pads come and go: the oldest entry makes room, never one in use */
static void check_many_pads(void)
{
	unsigned long pad;

	clear();
	seat(FIRST, SECOND);
	hold(1, 0, 0, 1);
	for (pad = 100; pad < 140; pad++)
	{
		port_pads[2] = pad;
		update(7);
	}
	seat(SECOND, NOBODY);
	hold(0, 0, 0, 1);
	port_pads[2] = NOBODY;
	update(1);
	CHECK(ticks(0, START) >= 2);
}

int main(void)
{
	check_moves_down();
	check_press_at_the_move();
	check_trigger();
	check_swap_with_a_gap();
	check_stale();
	check_longer_hold();
	check_no_pad();
	check_many_pads();
	if (failures)
		return 1;
	printf("PASS pad port hold\n");
	return 0;
}
