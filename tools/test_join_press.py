"""A join that is ready presses its JOIN row through one helper.

Joining replaces widgets only in event dispatch, so the browser, DIRECT LINK,
and DIRECT IP screens focus their JOIN row and post a synthetic A. The class
of bug is a site that posts A to a controller nobody set (DIRECT LINK opened
from an invite never named one). Every synthetic A in the menu port goes
through `join_press_post`, and the screen that can join without a press of
its own names its controller when it opens.
"""
from pathlib import Path

from probekit import source

ROOT = Path(__file__).resolve().parents[1]
PORT = ROOT / 'port/linux/game/menu_functions.c'
HELPER = 'join_press_post'


def test_synthetic_a_has_one_helper():
    text = PORT.read_text(encoding='latin-1')
    posting = []
    for name, *_ in source.definitions(text, str(PORT)):
        if source.reach_contains(PORT, name, 'ui_widget_port_post_button(', depth=0):
            posting.append(name)
    assert posting == [HELPER], f'synthetic presses outside {HELPER}: {posting}'


def test_join_screens_use_the_helper():
    for name in ('browser_ready_post', 'code_screen_update', 'direct_ip_update'):
        source.assert_reaches(PORT, name, f'{HELPER}(', depth=0)


def test_direct_link_names_its_controller_on_open():
    source.assert_reaches(PORT, 'code_screen_initialize', 'event_controller(', depth=0)


if __name__ == '__main__':
    test_synthetic_a_has_one_helper()
    test_join_screens_use_the_helper()
    test_direct_link_names_its_controller_on_open()
