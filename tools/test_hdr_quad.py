"""HDR light sources' cap and floor quads (review F12): the combiner constant's 8-bit level and range for a value.

The class: a cap that changes the picture where it should be today's. A value of at most 1.0 is drawn as it is (a cap
of exactly 1.0 is the 8-bit clamp), a value above 1.0 is drawn divided by HDR_RANGE in a screen effect's last pass's role
(its shader scales back by HDR_RANGE), and the level read back times its range is the value to within a level; the
roles in force before the quad come back after it. `halo_hdr_quad_begin` is compiled here on its own.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source as probe_source  # noqa: E402

FRONT = ROOT / "port/linux/src/d3d8_device.c"


def test_the_quad_level_and_range_give_back_the_value():
    with tempfile.TemporaryDirectory() as directory:
        c_file, binary = Path(directory) / "quad.c", Path(directory) / "quad"
        c_file.write_text(r'''
#include <assert.h>
#include <math.h>
#include "hdr_light.h"
#include "shader_record.h"
#define IMMEDIATE_FLUSH() ((void)0)
static int hdr_effect_roles = SHADER_RECORD_ROLE_SCREEN_EFFECT_FIRST, hdr_quad_saved_roles;
#define hdr_quad_range (hdr_effect_roles == SHADER_RECORD_ROLE_SCREEN_EFFECT_LAST)
''' + probe_source.function(FRONT, "halo_hdr_quad_begin") + probe_source.function(FRONT, "halo_hdr_quad_end") + r'''
int main(void) {
    /* today's clamp and below: as is, no range */
    assert(halo_hdr_quad_begin(1.0f) == 255 && !hdr_quad_range && hdr_effect_roles == 0);
    halo_hdr_quad_end();
    assert(halo_hdr_quad_begin(0.5f) == 128 && !hdr_quad_range);
    halo_hdr_quad_end();
    assert(halo_hdr_quad_begin(-1.0f) == 0 && !hdr_quad_range);
    halo_hdr_quad_end();
    /* above white up to the range: scaled down, and back up to within a level */
    for (float value = 1.01f; value <= HDR_RANGE; value += 0.01f) {
        unsigned long level = halo_hdr_quad_begin(value);
        assert(hdr_quad_range);
        assert(fabsf(level / 255.0f * HDR_RANGE - value) <= HDR_RANGE / 255.0f);
        halo_hdr_quad_end();
        /* the roles in force before the quad come back after it */
        assert(hdr_effect_roles == SHADER_RECORD_ROLE_SCREEN_EFFECT_FIRST);
    }
    /* past the range: held at it */
    assert(halo_hdr_quad_begin(2.0f * HDR_RANGE) == 255 && hdr_quad_range);
    halo_hdr_quad_end();
    assert(hdr_effect_roles == SHADER_RECORD_ROLE_SCREEN_EFFECT_FIRST);
    return 0;
}
''')
        cc.build([c_file], output=binary, apple=True, sanitize=True, options=["-O1"],
                 includes=[ROOT / "port/linux/src", ROOT / "port/runtime"])
        subprocess.run([str(binary)], check=True)
