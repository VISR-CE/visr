/* host_launch_gate: what an immersive launch holds back until the first level is ready */
#include "host_launch_gate.h"
#include <stdio.h>
#include <stdlib.h>

static int failures;
#define CHECK(cond) do { if (!(cond)) { fprintf(stderr, "launch-gate-probe: %s:%d: %s\n", __FILE__, __LINE__, #cond); failures++; } } while (0)

int main(void)
{
	struct host_launch_gate gate = {0};

	/* unsettled: both actions wait, and asking twice keeps one pending */
	CHECK(host_launch_gate_defer(&gate, HOST_LAUNCH_OPEN) == 1);
	CHECK(host_launch_gate_defer(&gate, HOST_LAUNCH_OPEN) == 1);
	CHECK(host_launch_gate_defer(&gate, HOST_LAUNCH_PARK) == 1);
	CHECK(host_launch_gate_pending(&gate, HOST_LAUNCH_OPEN));
	CHECK(host_launch_gate_pending(&gate, HOST_LAUNCH_PARK));
	/* settling hands back what waited, once */
	CHECK(host_launch_gate_settle(&gate) == (HOST_LAUNCH_OPEN | HOST_LAUNCH_PARK));
	CHECK(!host_launch_gate_pending(&gate, HOST_LAUNCH_OPEN | HOST_LAUNCH_PARK));
	CHECK(host_launch_gate_settle(&gate) == 0);
	/* settled: nothing waits any more */
	CHECK(host_launch_gate_defer(&gate, HOST_LAUNCH_OPEN) == 0);
	CHECK(host_launch_gate_defer(&gate, HOST_LAUNCH_PARK) == 0);
	CHECK(!host_launch_gate_pending(&gate, HOST_LAUNCH_OPEN | HOST_LAUNCH_PARK));

	/* leaving VR before the level is ready drops what waited */
	gate = (struct host_launch_gate){0};
	CHECK(host_launch_gate_defer(&gate, HOST_LAUNCH_OPEN) == 1);
	CHECK(host_launch_gate_defer(&gate, HOST_LAUNCH_PARK) == 1);
	host_launch_gate_cancel(&gate, HOST_LAUNCH_OPEN | HOST_LAUNCH_PARK);
	CHECK(host_launch_gate_settle(&gate) == 0);
	CHECK(host_launch_gate_defer(&gate, HOST_LAUNCH_OPEN) == 0);

	/* a settle with nothing pending still settles */
	gate = (struct host_launch_gate){0};
	CHECK(host_launch_gate_settle(&gate) == 0);
	CHECK(host_launch_gate_defer(&gate, HOST_LAUNCH_PARK) == 0);

	/* canceling one action leaves the other */
	gate = (struct host_launch_gate){0};
	host_launch_gate_defer(&gate, HOST_LAUNCH_OPEN);
	host_launch_gate_defer(&gate, HOST_LAUNCH_PARK);
	host_launch_gate_cancel(&gate, HOST_LAUNCH_PARK);
	CHECK(host_launch_gate_settle(&gate) == HOST_LAUNCH_OPEN);

	if (failures)
		return EXIT_FAILURE;
	printf("launch-gate-probe: ok\n");
	return EXIT_SUCCESS;
}
