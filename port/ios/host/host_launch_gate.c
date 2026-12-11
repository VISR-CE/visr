#include "host_launch_gate.h"

int host_launch_gate_defer(struct host_launch_gate *gate, unsigned action)
{
	if (gate->settled)
		return 0;
	gate->pending |= action;
	return 1;
}

unsigned host_launch_gate_settle(struct host_launch_gate *gate)
{
	unsigned pending = gate->pending;

	if (gate->settled)
		return 0;
	gate->settled = 1;
	gate->pending = 0;
	return pending;
}

void host_launch_gate_cancel(struct host_launch_gate *gate, unsigned actions)
{
	gate->pending &= ~actions;
}

int host_launch_gate_pending(const struct host_launch_gate *gate, unsigned action)
{
	return (gate->pending & action) != 0;
}
