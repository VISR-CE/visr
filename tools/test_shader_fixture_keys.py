"""tools/shader_fixture_keys.py: synthetic pixel shader keys"""
import struct

from tools import shader_fixture_keys


def test_every_key_has_the_guest_layout_and_one_combiner_stage():
    keys = shader_fixture_keys.keys()
    assert all(len(data) == (shader_fixture_keys.FULL_SIZE if name.startswith("ps_hdr_") else shader_fixture_keys.KEY_SIZE)
               for name, data in keys.items())
    assert all(struct.unpack_from("<I", data, 4 * shader_fixture_keys.COMBINER_COUNT)[0] == 1 for data in keys.values())


def test_every_texture_mode_reaches_stage_three():
    keys = shader_fixture_keys.keys()
    for mode in shader_fixture_keys.MODES:
        (texture_modes,) = struct.unpack_from("<I", keys[f"ps_mode{mode:02x}"], 4 * shader_fixture_keys.PS_MAX)
        assert (texture_modes >> 15) & 0x1f == mode


def test_alpha_tests_use_the_xbox_compare_values():
    keys = shader_fixture_keys.keys()
    (never,) = struct.unpack_from("<I", keys["ps_alpha0"], 244)
    (always,) = struct.unpack_from("<I", keys["ps_alpha7"], 244)
    assert (never, always) == (0x200, 0x207)


def test_combiner_state_words_land_at_their_indices():
    keys = shader_fixture_keys.keys()
    (dot_mapping,) = struct.unpack_from("<I", keys["ps_dot_gl"], 4 * shader_fixture_keys.DOT_MAPPING)
    (input_texture,) = struct.unpack_from("<I", keys["ps_bump_input"], 4 * shader_fixture_keys.INPUT_TEXTURE)
    (rgb_outputs,) = struct.unpack_from("<I", keys["ps_mux_lsb"], 4 * shader_fixture_keys.RGB_OUTPUTS)
    assert (dot_mapping, input_texture, rgb_outputs) == (0x222, 1 << 20, 0x4c00)


def test_every_hdr_flag_has_a_full_size_key():
    """the HDR flags live in the extended hdr field, so their keys are the full key's size; replay reads that size"""
    keys = shader_fixture_keys.keys()
    flags = {struct.unpack_from("<I", data, shader_fixture_keys.HDR_OFFSET)[0]
             for name, data in keys.items() if name.startswith("ps_hdr_")}
    union = 0
    for value in flags:
        union |= value
    assert union == (shader_fixture_keys.HDR_GAIN | shader_fixture_keys.HDR_RANGE_IN | shader_fixture_keys.HDR_RANGE_OUT
                     | shader_fixture_keys.HDR_LAMP | shader_fixture_keys.hdr_stage_scene(0)
                     | shader_fixture_keys.hdr_stage_scene(1))
