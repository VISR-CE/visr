#!/usr/bin/env python3
"""HDR light sources' shader-key flags stay out of shader lists and packs. The flags once sat in coverage_alpha and
alpha_kill, two bytes of the base key whose ranges the record contract checks (port/runtime/shader_record.h: 0..3 and
0..1), so every HDR key was refused from shader packs and compiled at first use. They now live in the key's own
extended field, hdr, which no list holds: the warm-up derives HDR variants from the base key. These checks fail if
the flags creep back into a base-key byte, if the field stops being extended, or if a key with it set is listed."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import source  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def text(path):
    return (ROOT / path).read_text(errors="replace")


def test_the_hdr_field_is_extended_and_past_the_base_key():
    rows = text("port/runtime/shader_record.h")
    row = re.search(r"X\(hdr, (\d+), 4, 1, 0, 0, (SHADER_RECORD_\w+)", rows)
    assert row, "shader_record.h has no hdr row"
    base = int(re.search(r"SHADER_RECORD_KEY_BASE_SIZE (\d+)", rows)[1])
    assert row[2] == "SHADER_RECORD_EXTENDED" and int(row[1]) >= base


def test_no_hdr_flag_is_written_into_a_base_key_byte():
    for path in ("port/linux/src/d3d8_device.c", "port/linux/src/nv2a_psh.c"):
        code = text(path)
        assert not re.search(r"(coverage_alpha|alpha_kill\[[^]]*\])\s*[|&]=?[^;\n]*XGPU_HDR", code), path
        assert not re.search(r"XGPU_HDR[^;\n]*(coverage_alpha|alpha_kill)", code), path


def test_a_key_with_hdr_flags_is_never_listed():
    # a key with HDR flags is a derived form (draw_form_derived, whose class test is in test_draw_roles.py), and the
    # recorder skips forms
    source.assert_reaches(ROOT / "port/linux/src/d3d8_device.c", "shader_list_pixel_made", "draw_form_derived", depth=1)
    assert re.search(r"\bX\(hdr\)", source.macro(ROOT / "port/linux/src/d3d8_device.c", "DRAW_FORM_KEY_FIELDS")), \
        "hdr is not among the key fields that make a form (DRAW_FORM_KEY_FIELDS)"
    source.assert_reaches(ROOT / "port/linux/src/d3d8_device.c", "draw_form_derived", "DRAW_FORM_KEY_FIELDS", depth=1)


if __name__ == "__main__":
    test_the_hdr_field_is_extended_and_past_the_base_key()
    test_no_hdr_flag_is_written_into_a_base_key_byte()
    test_a_key_with_hdr_flags_is_never_listed()
    print("PASS: HDR flags stay in the extended hdr field and out of shader lists")
