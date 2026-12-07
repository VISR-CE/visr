"""Guard: `debug.lobby_fake_players` (made-up roster players for layout captures) applies only to development builds.

Bug class: a debug override that a release build honors would put made-up players in a real game's roster. The
override's one reader checks `host_development_hooks` before it reads the setting."""

from probekit import source as probe_source

MENU_FUNCTIONS = 'port/linux/game/menu_functions.c'


def test_a_release_build_ignores_the_fake_roster():
    body = probe_source.body(MENU_FUNCTIONS, 'lobby_fake_players_fill')
    assert body.index('host_development_hooks') < body.index('debug.lobby_fake_players')
    probe_source.assert_reaches(MENU_FUNCTIONS, 'lobby_update', 'lobby_fake_players_fill')


def test_the_setting_is_off_by_default_and_documented_as_development_only():
    config = (probe_source.ROOT / 'port/linux/src/port_config.c').read_text(encoding='utf-8')
    start = config.index('"debug.lobby_fake_players"')
    entry = config[start:config.index('},', start)]
    assert '"0"' in entry and 'Development builds only' in entry and 'App Store packages ignore' in entry
