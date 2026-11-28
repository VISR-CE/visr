"""A finger dragging down a menu list highlights the row under it; the list scrolls in the finger's direction."""
from pathlib import Path
import subprocess

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]
WIDGET = (ROOT / 'source/interface/ui_widget.c').read_text()


def test_host_reports_moves_while_dragging(tmp_path):
    binary = tmp_path / 'probe'
    cc.build([ROOT / 'port/ios/tests/menu_pointer_probe.c'], output=binary, relaxed=['unused-function'], port_stubs=True,
             includes=[ROOT / 'port/ios/host', ROOT / 'port/linux/src', ROOT / 'port/runtime/include'])
    # the probe's drag case asserts the pointer follows the finger and that a drag is not a tap
    subprocess.run([str(binary)], check=True)


def test_guest_follows_the_finger():
    start = WIDGET.index('if (pointer.wheel_steps && ui_mouse_menu())')
    block = WIDGET[start:start + 1600]
    # rows and horizontal lists share one direction rule with the dropdown (halo_ui_list_wheel_steps, probed in menu_drag_probe)
    assert 'halo_ui_list_wheel_steps(pointer.wheel_steps, finger, over_row)' in block
    assert '_ui_mouse_target_item' in block
    # carousels keep drag scrolling: slot hover is skipped while a finger drags
    assert 'if (ui_mouse_hover_dragging)' in WIDGET


def test_list_rule_probe(tmp_path):
    binary = tmp_path / 'drag'
    cc.build([ROOT / 'port/ios/tests/menu_drag_probe.c'], output=binary, relaxed=['unused-function'], port_stubs=True,
             includes=[ROOT / 'port/ios/host', ROOT / 'port/linux/src', ROOT / 'port/runtime/include'])
    subprocess.run([str(binary)], check=True)
