"""The backend's own pipelines are made before play, whatever the formats in force.

The bug class: a full-screen pass or a clear makes its pipeline at its first draw (quad_pipeline,
clear_pipeline), so a setting that changes a target's format, or a pass only one setting uses (the CRT effect,
dynamic resolution's clear), compiles in play. utility_pipelines_warm makes them when a map's list is built and
when the formats in force change; metal_utility_set.h says which, and is run here by itself. The whole class is
gated by the compile proof (tools/compile_proof.py --gate): a pass this set misses is a request in play there.
"""
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import cc as probe_cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
METAL = "port/ios/host/gpu_metal.m"

PROBE = r"""
#include <assert.h>
#include <stdio.h>
#include "metal_utility_set.h"

static unsigned seen, sampled, with_depth, masks[16], colors_seen[4];

static void each(void *context, uint32_t color, int depth, uint32_t mask, uint32_t samples)
{
	(void)context;
	assert(mask < 16 && color >= 1 && color <= 3);
	seen++;
	sampled += samples > 1;
	with_depth += depth != 0;
	masks[mask]++;
	colors_seen[color]++;
}

int main(void)
{
	const uint32_t same[METAL_UTILITY_COLORS] = { 1, 1, 1, 1, 9 }, mixed[METAL_UTILITY_COLORS] = { 1, 2, 3, 0, 2 };
	uint32_t colors[METAL_UTILITY_COLORS];
	unsigned mask;

	/* each format once, in order; no format is none */
	assert(metal_utility_colors(same, colors) == 2 && colors[0] == 1 && colors[1] == 9);
	assert(metal_utility_colors(mixed, colors) == 3 && colors[0] == 1 && colors[1] == 2 && colors[2] == 3);
	/* one color format, no multisampling: 16 masks, without and with depth */
	assert(metal_utility_clears(1, 1, 0, each, NULL) == 32 && seen == 32 && !sampled && with_depth == 16);
	/* the scene in another format and 4 samples in force: both formats, each sample count */
	seen = sampled = with_depth = 0;
	assert(metal_utility_clears(1, 2, 4, each, NULL) == 128 && seen == 128 && sampled == 64 && with_depth == 64);
	assert(colors_seen[1] == 32 + 64 && colors_seen[2] == 64);
	for (mask = 0; mask < 16; mask++)
		assert(masks[mask] == 2 + 8);
	puts("ok");
	return 0;
}
"""


def test_the_set_holds_every_format_mask_depth_and_sample_count(tmp_path):
    source = tmp_path / "utility_set_probe.c"
    source.write_text(PROBE)
    binary = probe_cc.build([source], output=tmp_path / "utility_set_probe", includes=[ROOT / "port/ios/host"],
                            sanitize=True)
    assert subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout.strip() == "ok"


def test_the_set_is_made_when_a_maps_list_is_built_and_when_formats_change():
    probe_source.assert_reaches(METAL, "gpu_metal_warm_end", "utility_pipelines_warm")
    probe_source.assert_reaches(METAL, "warm_formats_check", "utility_pipelines_warm")
    probe_source.assert_reaches(METAL, "utility_pipelines_warm", "metal_utility_clears")
    probe_source.assert_reaches(METAL, "utility_pipelines_warm", "quad_pipeline")
