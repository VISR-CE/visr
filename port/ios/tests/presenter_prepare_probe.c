/* SPDX-License-Identifier: Apache-2.0 */
/* presenter_prepare.h: what a present does about a presenter's pipelines, and the formats the launch builds for
(tools/test_presenter_prepare.py). */
#include "presenter_prepare.h"
#include <stdio.h>

static int failures;

static void check(int ok, const char *what)
{
	if (!ok) {
		printf("FAIL %s\n", what);
		failures++;
	}
}

/* every state a present can find, with compiles on and off the calling thread */
static void steps(void)
{
	int background, built;

	for (background = 0; background <= 1; background++) {
		struct presenter_prepare state = { 0 };

		for (built = 0; built <= 1; built++) {
			atomic_store(&state.building, 1);
			check(presenter_prepare_step(&state, built, background, 80, 252) == PRESENTER_PREPARE_BUILDING,
				"a build in progress is waited for, never joined or doubled, built or not");
			atomic_store(&state.building, 0);
		}
		check(presenter_prepare_step(&state, 1, background, 80, 252) == PRESENTER_PREPARE_READY,
			"built for the drawable's formats: the present compiles nothing");
		check(presenter_prepare_step(&state, 0, background, 80, 252) ==
			(background ? PRESENTER_PREPARE_START : PRESENTER_PREPARE_INLINE),
			"not built: a worker while compiles are off the thread, else this thread");
		/* the launch's build ends for other formats than the drawable's */
		presenter_prepare_built(&state, 1, 81, 252);
		check(presenter_prepare_step(&state, 0, background, 80, 252) ==
			(background ? PRESENTER_PREPARE_START : PRESENTER_PREPARE_INLINE),
			"a build that ended for other formats is followed by one for the drawable's");
		/* a failure is not tried again for its formats, and is for others */
		presenter_prepare_built(&state, 0, 80, 252);
		check(presenter_prepare_step(&state, 0, background, 80, 252) == PRESENTER_PREPARE_FAILED,
			"a failed build is not tried again for the same formats");
		check(presenter_prepare_step(&state, 0, background, 80, 260) != PRESENTER_PREPARE_FAILED,
			"a failure for one depth format does not stop a build for another");
		check(presenter_prepare_step(&state, 0, background, 81, 252) != PRESENTER_PREPARE_FAILED,
			"a failure for one color format does not stop a build for another");
		presenter_prepare_built(&state, 1, 80, 252);
		check(presenter_prepare_step(&state, 0, background, 80, 252) != PRESENTER_PREPARE_FAILED,
			"a build that succeeded clears the failure");
	}
}

static void formats(void)
{
	static const char *const broken[] = { "", ",", "81", "81,", ",252", "81,252,", "81;252", "x81,252", "81,252x",
		"0,252", "81,0", "-81,252", "123456,252", "81,123456", "99999999999999999999,252", " 81,252" };
	struct presenter_formats kept = { 81, 252 };
	size_t index;

	check(!presenter_formats_seen(&kept, 81, 252), "the launch's formats again are not news");
	check(presenter_formats_seen(&kept, 115, 252) && kept.color == 115 && kept.depth == 252, "another color format is kept");
	check(presenter_formats_seen(&kept, 115, 260) && kept.depth == 260, "another depth format is kept");
	check(!presenter_formats_seen(&kept, 115, 260), "and is not news the second time");

	kept = (struct presenter_formats){ 81, 252 };
	presenter_formats_parse("115,260", &kept);
	check(kept.color == 115 && kept.depth == 260, "the kept text is read back");
	presenter_formats_parse(NULL, &kept);
	check(kept.color == 115 && kept.depth == 260, "nothing kept leaves the defaults");
	for (index = 0; index < sizeof(broken) / sizeof(broken[0]); index++) {
		kept = (struct presenter_formats){ 81, 252 };
		presenter_formats_parse(broken[index], &kept);
		if (kept.color != 81 || kept.depth != 252) {
			printf("FAIL broken text \"%s\" changed the formats to %u,%u\n", broken[index], kept.color, kept.depth);
			failures++;
		}
	}
}

int main(void)
{
	steps();
	formats();
	if (failures)
		return 1;
	printf("presenter_prepare_probe: ok\n");
	return 0;
}
