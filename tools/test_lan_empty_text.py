"""SYSTEM LINK PLAY's empty list says why it is empty, on every input.

The port's LAN status (local network refused, or Apple devices only) replaces
the disc's "looking for servers" text. The text lives in a port hook, and this
guard fails if the hook loses its caller in the widget renderer.
"""
from pathlib import Path

from probekit import source

ROOT = Path(__file__).resolve().parents[1]
PORT = ROOT / 'port/linux/game/menu_functions.c'
WIDGET = ROOT / 'source/interface/ui_widget.c'


def test_lan_empty_text_has_caller():
    source.assert_reaches(PORT, 'ui_widget_port_lan_empty_text', 'halo_lan_empty_text(', depth=0)
    source.assert_reaches(PORT, 'ui_widget_port_lan_empty_text', 'posix_lan_status(', depth=0)
    source.assert_reaches(PORT, 'ui_widget_port_lan_empty_text', 'HALO_LAN_TEXT_REFUSED', depth=0)
    source.assert_reaches(PORT, 'ui_widget_port_lan_empty_text', 'HALO_LAN_TEXT_APPLE_ONLY', depth=0)

    # the text box renderer reaches the hook for the SYSTEM LINK PLAY empty-state list (through `ui_text_box_text_resolve`)
    source.assert_reaches(WIDGET, 'widget_instance_render_text_box', 'ui_widget_port_lan_empty_text(', depth=2)
    source.assert_reaches(WIDGET, 'ui_lan_empty_text', 'server_list\\\\looking_for_servers_message', depth=0)


if __name__ == '__main__':
    test_lan_empty_text_has_caller()
