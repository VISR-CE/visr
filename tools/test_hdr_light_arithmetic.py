"""HDR light sources' arithmetic (hdr_light.h) and the present limit at today's white.

The classes: an encode that does not give exactly 1.0 for SDR white, so a limit of 1.0 is not today's clamp; a gain
that applies where the display has no headroom, so a gate opened at limit 1.0 still changes the picture; and a
present pass that changes a picture with no HDR in it. With a limit of 1.0 the present limit must leave every value an
8-, 10- or 16-bit picture holds exactly as it is.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source as probe_source  # noqa: E402

METAL = ROOT / "port/ios/host/gpu_metal.m"


def test_white_encodes_to_exactly_one_and_the_gain_needs_room():
    with tempfile.TemporaryDirectory() as directory:
        c_file, binary = Path(directory) / "arithmetic.c", Path(directory) / "arithmetic"
        c_file.write_text(r'''
#include <assert.h>
#include "hdr_light.h"
int main(void) {
    float value, last = -1.0f;
    assert(hdr_srgb_encode(1.0f) == 1.0f && hdr_srgb_encode(0.0f) == 0.0f);
    /* rising everywhere, and no step at white */
    for (value = 0.0f; value <= HDR_CEILING; value += 0.001f) {
        float encoded = hdr_srgb_encode(value);
        assert(encoded > last);
        last = encoded;
    }
    assert(hdr_srgb_encode(0.9999f) < 1.0f && hdr_srgb_encode(1.0001f) > 1.0f);
    assert(hdr_srgb_encode(1.0001f) - hdr_srgb_encode(0.9999f) < 0.001f);
    /* the gain: none without room, never more than the limit, the whole gain with room for it */
    assert(hdr_gain_in_room(HDR_GAIN, 1.0f) == 1.0f && hdr_gain_in_room(HDR_GAIN, 0.5f) == 1.0f);
    assert(hdr_gain_in_room(HDR_GAIN, 1.2f) == 1.2f);
    assert(hdr_gain_in_room(HDR_GAIN, HDR_GAIN) == HDR_GAIN && hdr_gain_in_room(HDR_GAIN, HDR_CEILING) == HDR_GAIN);
    assert(hdr_gain_in_room(1.0f, HDR_CEILING) == 1.0f);
    return 0;
}
''')
        cc.build([c_file], output=binary, apple=True, sanitize=True, options=["-O1"], includes=[ROOT / "port/linux/src"])
        subprocess.run([str(binary)], check=True)
    probe_source.assert_reaches(ROOT / "port/linux/src/d3d8_device.c", "hdr_settings_read", "hdr_gain_in_room", depth=1)
    probe_source.assert_reaches(METAL, "hdr_cap_parameters", "hdr_srgb_encode", depth=1)
    probe_source.assert_reaches(ROOT / "port/linux/src/d3d8_device.c", "halo_hdr_encode", "hdr_srgb_encode", depth=1)


class Parameters:
    def __init__(self, x, z):
        self.x, self.z = x, z


def test_the_present_limit_at_white_leaves_8_10_and_16_bit_pictures_as_they_are():
    region = probe_source.region(METAL, "picture-fragments")
    found = re.search(r'hdr_limit\(float3 (\w+), float4 (\w+)\)\\n"\s*"\{\\n"\s*"\\treturn (.+?);\\n"', region)
    assert found, "the present limit's expression is not in the picture fragments"
    color, parameters, expression = found.groups()
    # the shader's own expression, one channel at a time (min and max are per channel)
    limit = eval(compile(f"lambda {color}, {parameters}: {expression}", "hdr_limit", "eval"), {"min": min, "max": max})
    white = Parameters(1.0, 1.0)   # hdr_cap_parameters at a limit of 1.0 (hdr_srgb_encode(1.0) is 1.0) and no scale
    for bits in (8, 10, 16):
        levels = (1 << bits) - 1
        for level in range(levels + 1):
            value = level / levels
            assert limit(value, white) == value, (bits, level)
