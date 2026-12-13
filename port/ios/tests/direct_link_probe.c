/* tools/test_direct_link.py builds this: Direct Link's next step for every state of the join. */
#include "halo_direct_link.h"
#include <assert.h>
#include <stdio.h>

int main(void)
{
	int stage;

	/* nothing sent: the field, whatever the network says */
	assert(halo_direct_link_step(0, 0, 0, 0, 1, 0) == HALO_DIRECT_LINK_ASK);
	assert(halo_direct_link_step(0, 7, 1, 1, 1, 0) == HALO_DIRECT_LINK_ASK);
	/* connecting stages (starting, asking, reaching, connected) wait */
	for (stage = 0; stage < HALO_DIRECT_LINK_STAGE_FIRST_FAILURE; stage++)
		assert(halo_direct_link_step(1, stage, 0, 0, 1, 0) == HALO_DIRECT_LINK_WAIT);
	/* every failure stage fails, and so does a join that gave up in a waiting stage */
	for (stage = HALO_DIRECT_LINK_STAGE_FIRST_FAILURE; stage < 12; stage++)
		assert(halo_direct_link_step(1, stage, 0, 0, 1, 0) == HALO_DIRECT_LINK_FAILED);
	assert(halo_direct_link_step(1, 2, 1, 0, 1, 0) == HALO_DIRECT_LINK_FAILED);
	/* the game being here outranks a failure stage (the brokers fail after the host answered directly) */
	assert(halo_direct_link_step(1, 6, 1, 1, 1, 0) == HALO_DIRECT_LINK_JOIN);
	assert(halo_direct_link_step(1, 3, 0, 1, 1, 0) == HALO_DIRECT_LINK_JOIN);
	assert(halo_direct_link_step(1, 3, 0, 1, 1, 1) == HALO_DIRECT_LINK_UNDER_WAY);
	assert(halo_direct_link_step(1, 3, 0, 1, 0, 0) == HALO_DIRECT_LINK_BLOCKED);
	assert(halo_direct_link_step(1, 3, 0, 1, 0, 1) == HALO_DIRECT_LINK_BLOCKED);
	puts("PASS: Direct Link's step for every state of the join");
	return 0;
}
