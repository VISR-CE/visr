#ifndef HOST_LAUNCH_GATE_H
#define HOST_LAUNCH_GATE_H

/* what an immersive launch holds back until the first level is ready
(host_theater_launch_settled): until then the guest may hold the main thread
for seconds, and with the space open and the window put away visionOS kills
the app for an unresponsive scene. The theater keeps one gate and touches it
only on the main thread */
enum
{
	HOST_LAUNCH_OPEN = 1u << 0, /* opening the immersive space */
	HOST_LAUNCH_PARK = 1u << 1, /* putting the game's window away */
};

struct host_launch_gate
{
	int settled;
	unsigned pending;
};

/* 1 when the launch is unsettled: the action is now pending and the caller
returns; 0 once settled, and the caller goes ahead */
int host_launch_gate_defer(struct host_launch_gate *gate, unsigned action);
/* settles the launch and returns the pending actions for the caller to run, once:
a second settle returns 0 */
unsigned host_launch_gate_settle(struct host_launch_gate *gate);
/* drops pending actions (leaving VR before the launch settled) */
void host_launch_gate_cancel(struct host_launch_gate *gate, unsigned actions);
int host_launch_gate_pending(const struct host_launch_gate *gate, unsigned action);

#endif
