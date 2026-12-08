/* HDR light sources in a performance report's graphics set (host_perf_reports.m). Apache-2.0.

The graphics set is hashed into the report's profileHash, which groups reports (tools/game_perf_reports.py), so it holds
only values fixed for a run: whether the presented layer is float and its format. The display's headroom and the
present limit change with the screen's brightness and, on a Mac, with other apps' extended-range content, so they are
not in the set while HDR is active; without HDR both are 1.0 by definition and are reported so. hdr_report_hashed
answers whether the set carries them and their values. */
#pragma once

static inline int hdr_report_hashed(int active, float *headroom, float *limit)
{
	if (active)
		return 0;
	*headroom = 1.0f;
	*limit = 1.0f;
	return 1;
}
