"""Every generated settings row persists on change: each spinner with `setting=` on every menu screen, stepped once
through the production load, change and save code (port/ios/tests/settings_rows_persist_probe.c), reads back changed
at the next launch, and every screen showing a profile row opens with a profile being edited. Bug class: a row that
shows a new value while nothing reaches config.toml or the profile file (Dec 6: the CONTROLS screen's changes did not
stick; a row whose value never read dropped its changes without a word). The disc's own profile rows
(`widget_profile_spinner_save`) are not generated rows and are not covered here.
"""
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET

import pytest

from probekit import cc, menu_screens, source

ROOT = Path(__file__).resolve().parents[1]
MENU = ROOT / 'port/linux/game/menu_functions.c'
CONFIG = ROOT / 'port/linux/src/port_config.c'
PROBE = ROOT / 'port/ios/tests/settings_rows_persist_probe.c'
CHANGE_EVENTS = ('left', 'right', 'stick_left', 'stick_right')


def c_string(text):
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'


def settings_rows():
    """(screen, widget, saves on close, setting, values) of every spinner with a setting on every menu screen."""
    rows = []
    for path in sorted((ROOT / 'port/assets/menus').rglob('*.xml')):
        root = ET.parse(path).getroot()
        screen = root.find('widget')
        screen_name = screen.get('name', '').replace('\\', '/').rsplit('/', 1)[-1] if screen is not None else ''
        for widget in root.iter('widget'):
            if widget.get('type') != 'spinner' or not widget.get('setting'):
                continue
            runs = {on.get('event'): on.get('run') for on in widget.iterfind('on')}
            assert runs.get('created') == 'port setting load', f'{path.name} {widget.get("name")} does not read its value'
            changes = {runs.get(event) for event in CHANGE_EVENTS}
            saves_on_close = runs.get('deleted') == 'port setting save'
            assert changes == {'port setting changed'} or saves_on_close, \
                f'{path.name} {widget.get("name")}: a change neither saves at once nor when the screen closes'
            rows.append((screen_name, widget.get('name'), saves_on_close, widget.get('setting'),
                         widget.get('values', widget.get('strings', '')).split('|')))
    return rows


def config_keys():
    """port_config.c's table: each key and its default as config.toml's text gives it (strings unquoted)."""
    text = CONFIG.read_text()
    # (a default named by a macro: the Apple build's, its first definition, under #ifdef HALO_IOS)
    macros = {}
    for name, value in re.findall(r'\b(DEFAULT_\w+)[ \t]+("(?:[^"\\]|\\.)*")', text):
        macros.setdefault(name, value)
    keys = []
    for name, default in re.findall(r'\{\s*"([a-z0-9_]+\.[a-z0-9_.]+)",\s*_config_\w+,\s*("(?:[^"\\]|\\.)*"|DEFAULT_\w+)',
                                    text):
        default = macros.get(default, default)[1:-1].encode().decode('unicode_escape')
        if len(default) >= 2 and default[0] == default[-1] == '"':
            default = default[1:-1]
        keys.append((name, default))
    return keys


def program():
    menu = '\n'.join((source.span(MENU, 'text_is_number', 'setting_save'),
                      *(source.function(MENU, name) for name in (
                          'screen_of', 'setting_changed_save', 'profile_save_now', 'setting_apply_now'))))
    keys = ''.join(f'\t{{ {c_string(name)}, {c_string(default)} }},\n' for name, default in config_keys())
    rows = ''.join(
        f'\t{{ {c_string(screen)}, {c_string(widget)}, {int(on_close)}, '
        f'{{ 0, {c_string(setting)}, {len(values)}, {{ {", ".join(c_string(v) for v in values)} }}, -1 }} }},\n'
        for screen, widget, on_close, setting, values in settings_rows())
    return (PROBE.read_text().replace('/* CONFIG_KEYS */', keys).replace('/* ROWS */', rows)
            .replace('/* MENU */', menu))


def run(tmp_path, name='probe'):
    if not cc.available():
        pytest.skip('A C compiler is required for the settings rows probe')
    probe, binary = tmp_path / f'{name}.c', tmp_path / name
    probe.write_text(program())
    cc.build([probe, ROOT / 'port/linux/game/player_input_profile.c'], output=binary, std='gnu11',
             includes=[ROOT / 'port/linux/game'], relaxed=['unused-function'], sanitize=True, port_stubs=True)
    return subprocess.run([str(binary)], capture_output=True, text=True)


def test_rows_cover_every_kind_of_setting():
    settings = {row[3] for row in settings_rows()}
    assert any(s.startswith('profile.mouse') for s in settings)  # (player_input_profile.c's)
    assert 'profile.look_sensitivity' in settings and 'audio.volume' in settings
    assert any(row[2] for row in settings_rows())  # (the browser's filters save when they close)


def test_every_settings_row_persists_on_change(tmp_path):
    result = run(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


# negative controls: each breaks one link of the chain, and the probe must catch it
MUTATIONS = {
    'no profile save after a change': ('if (!strncmp(setting->setting, "profile.", 8) && !profile_save_now())',
                                       'if (0)'),
    'a row that never read drops its change silently': (
        'platform_log("menus: %s not saved: its row never read its value", setting->setting);\n'
        '\t\tspinner->parameters.list.selected_index = 0;\n\t\treturn FALSE;',
        'return TRUE;'),
    'a refused change still shows on its row': ('spinner->parameters.list.selected_index = 0;\n\t\treturn FALSE;',
                                                'return FALSE;'),
    'a profile setting the table lost': ('{ "profile.autocenter", 3, FALSE },', ''),
    'a config write that goes nowhere': ('return config_write(name, value);', 'return TRUE;'),
}


@pytest.mark.parametrize('mutation', sorted(MUTATIONS))
def test_negative_controls_fail(tmp_path, mutation):
    before, after = MUTATIONS[mutation]
    with source.mutating(MENU, before, after):
        result = run(tmp_path, 'mutant')
    assert result.returncode == 1 and 'FAIL' in result.stdout, (mutation, result.stdout + result.stderr)


# The rows above assume a profile is being edited. The main menu's SETTINGS opens the hub in the profile picker's
# place and begins no editing, and neither does BACK from the hub's PROFILES picker (Dec 6, the second cause): every
# settings screen begins editing as it opens, through the one entry point the pause menu and the debug screens use.
TAGS = ROOT / 'port/linux/game/menu_tags.c'
OPENED_PROBE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef char boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
/* PREFIX */
struct player_profile { int progress; };
/* fakes: a profile file per index (its campaign progress), the edit copy, player 1's profile when there is one */
static int disk_progress[8], player_one = 2, have_profile = 1, dirty, begins, logs, unreadable = -1;
static long edit_index = NONE;
static struct player_profile edit_copy;
static long player_ui_get_edit_profile_index(void) { return edit_index; }
static struct player_profile *player_ui_get_edit_player_profile(void) { return edit_index == NONE ? NULL : &edit_copy; }
static boolean player_ui_edit_profile_is_dirty(void) { return (boolean)dirty; }
/* fake: a profile whose file cannot be read leaves nothing being edited, as player_ui.c's does */
static void player_ui_begin_editing_profile(long index)
{
    begins++; dirty = 0;
    edit_index = index == unreadable ? NONE : index;
    edit_copy.progress = disk_progress[index];
}
/* fakes: the players here and their profiles (NONE: none chosen), who opened SETTINGS, and where the game is */
#define MAXIMUM_LOCAL_PLAYERS 4
static long player_profiles[MAXIMUM_LOCAL_PLAYERS] = { 2, NONE, NONE, NONE };
static short settings_player;
/* fakes: what pc_menu_split_players counts. Co-op here spawns two (player_spawn_count); a split-screen network game
spawns one and has its players in the port's count; a player being added in the lobby is lobby_join's */
static short player_spawn_count = 1, lobby_players, port_players = 1;
static struct { short controller; } lobby_join = { NONE };
static short lobby_local_player_count(void) { return lobby_players; }
static short players_port_local_player_count(void) { return port_players; }
unsigned char pc_menu_split_players(void);
/* fakes: the controller the one player here plays on, and the one the profile was last put on */
static short single_controller = NONE, profile_controller = NONE;
static short player_ui_get_single_player_local_player_controller(short local_player) { return single_controller; }
static int at_main_menu;
static boolean main_menu_is_active(void) { return (boolean)at_main_menu; }
static void *global_network_game_client_get(void) { return &lobby_players; }
static long player_ui_get_active_player_profile_index(short local_player) { return player_profiles[local_player]; }
static boolean campaign_profile(short controller, struct player_profile *profile)
{
    profile_controller = controller;
    return (boolean)have_profile;
}
/* fake: counts the refusals logged */
void platform_log(const char *format, ...) { logs++; }
/* fakes: whether the screen edits the profile (menu_tags.c's walk of its widgets), and the name keyboard, which
records the screen it was asked for */
static int edits_profile, prompts;
static char prompted[128];
static boolean pc_menu_screen_edits_profile(long tag_index) { return (boolean)edits_profile; }
static boolean pc_menu_profile_prompt_begin(char const *name) { prompts++; snprintf(prompted, sizeof(prompted), "%s", name); return TRUE; }
/* FUNCTIONS */
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(void)
{
    menu_settings_screen_opened(0, "pc\\xbox\\settings\\settings_screen");
    CHECK(edit_index == player_one && begins == 1);
    menu_settings_screen_opened(0, "ui\\shell\\main_menu\\main_menu");
    CHECK(begins == 1);
    /* the PROFILES picker's choice stays, read again from its file: a level finished since wrote progress there */
    edit_index = 5; disk_progress[5] = 1; edit_copy.progress = 0;
    menu_settings_screen_opened(0, "pc\\xbox\\settings\\gamepad_setup\\gamepad_setup_screen");
    CHECK(edit_index == 5 && edit_copy.progress == 1 && begins == 2);
    /* a copy with changes not yet saved is kept as it is */
    dirty = 1; disk_progress[5] = 2;
    menu_settings_screen_opened(0, "pc\\xbox\\settings\\settings_screen");
    CHECK(edit_index == 5 && edit_copy.progress == 1 && begins == 2);
    /* the pause menu's and the debug screens': player 1's, whatever was being edited */
    dirty = 0;
    CHECK(pc_menu_profile_edit_begin(FALSE) && edit_index == player_one && begins == 3);
    /* the kept profile's file cannot be read again: player 1's, not settings with nothing to edit */
    edit_index = 5; unreadable = 5; logs = 0;
    menu_settings_screen_opened(0, "pc\\xbox\\settings\\settings_screen");
    CHECK(edit_index == player_one && begins == 5 && logs == 1);
    unreadable = -1;
    /* no profile: a screen whose rows are the device's opens, logged */
    edit_index = NONE; have_profile = 0; logs = 0;
    CHECK(menu_settings_screen_opened(0, "pc\\xbox\\settings\\settings_screen"));
    CHECK(edit_index == NONE && logs == 1 && prompts == 0);
    /* no profile: a screen that edits the profile does not open; the name of a new one is asked for it */
    edits_profile = 1;
    CHECK(!menu_settings_screen_opened(0, "pc\\xbox\\settings\\gamepad_setup\\gamepad_setup_screen"));
    CHECK(prompts == 1 && !strcmp(prompted, "pc\\xbox\\settings\\gamepad_setup\\gamepad_setup_screen"));
    /* with a profile, it opens on it and asks nothing */
    have_profile = 1;
    CHECK(menu_settings_screen_opened(0, "pc\\xbox\\settings\\gamepad_setup\\gamepad_setup_screen"));
    CHECK(prompts == 1 && edit_index == player_one);
    /* several players here: SETTINGS edits the profile of the player who opened it, never player 1's for another */
    {
        short player;

        /* a campaign begun on the second controller keeps it when its SETTINGS opens; none set yet: controller 0 */
        CHECK(profile_controller == 0);
        single_controller = 1;
        CHECK(pc_menu_profile_edit_begin(FALSE) && edit_index == player_one && profile_controller == 1);
        single_controller = NONE;
        /* a split-screen network game: one spawned, the players are the port's */
        port_players = 4;
        for (player = 1; player < MAXIMUM_LOCAL_PLAYERS; player++)
        {
            player_profiles[player] = 3 + player; settings_player = player;
            CHECK(pc_menu_profile_edit_begin(FALSE) && edit_index == 3 + player);
            /* a settings screen opened next keeps it */
            CHECK(menu_settings_screen_opened(0, "pc\\xbox\\settings\\gamepad_setup\\gamepad_setup_screen"));
            CHECK(edit_index == 3 + player);
        }
        /* player 1 opening it afterward gets player 1's, not the one left from the last player (even unsaved) */
        settings_player = 0; dirty = 1;
        CHECK(pc_menu_profile_edit_begin(FALSE) && edit_index == player_one);
        /* a profile left being edited by another player is not kept for the player who opens a screen now */
        edit_index = player_one; dirty = 0; settings_player = 2;
        CHECK(menu_settings_screen_opened(0, "pc\\xbox\\settings\\gamepad_setup\\gamepad_setup_screen"));
        CHECK(edit_index == 5);
        /* a player with no profile, one player here, and the main menu: player 1's, as before */
        player_profiles[2] = NONE;
        CHECK(pc_menu_profile_edit_begin(FALSE) && edit_index == player_one);
        player_profiles[2] = 5; port_players = 1;
        CHECK(pc_menu_profile_edit_begin(FALSE) && edit_index == player_one);
        /* each way a game has several players here: co-op, the lobby's players, one being added */
        player_spawn_count = 2;
        CHECK(pc_menu_profile_edit_begin(FALSE) && edit_index == 5);
        player_spawn_count = 1; lobby_players = 2;
        CHECK(pc_menu_profile_edit_begin(FALSE) && edit_index == 5);
        lobby_players = 0; port_players = 2; at_main_menu = 1;
        CHECK(pc_menu_profile_edit_begin(FALSE) && edit_index == player_one);
        at_main_menu = 0;
        /* the opening player's file cannot be read: player 1's, logged */
        unreadable = 5; logs = 0;
        CHECK(pc_menu_profile_edit_begin(FALSE) && edit_index == player_one && logs == 1);
    }
    return 0;
}
"""


def opened_probe(tmp_path, name='opened'):
    if not cc.available():
        pytest.skip('A C compiler is required for the settings screen probe')
    functions = '\n'.join((source.function(MENU, 'lobby_joining_controller'),
                           source.function(MENU, 'pc_menu_split_players'),
                           source.function(MENU, 'settings_player_profile'),
                           source.function(MENU, 'pc_menu_profile_edit_begin'),
                           *(source.function(TAGS, f) for f in ('menu_screen_is_settings', 'menu_settings_screen_opened'))))
    probe, binary = tmp_path / f'{name}.c', tmp_path / name
    probe.write_text(OPENED_PROBE.replace('/* PREFIX */', source.macro(TAGS, 'PC_MENU_TAG_PREFIX'))
                     .replace('/* FUNCTIONS */', functions))
    cc.build([probe], output=binary, std='gnu11', relaxed=['unused-function', 'unused-parameter'], sanitize=True)
    return binary


def run_opened(tmp_path, name='opened'):
    return subprocess.run([str(opened_probe(tmp_path, name))], capture_output=True, text=True)


def test_settings_screens_open_with_a_profile_being_edited(tmp_path):
    source.assert_reaches(TAGS, 'pc_menu_screen_open', 'menu_settings_screen_opened')
    result = run_opened(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


def test_settings_screen_negative_controls_fail(tmp_path):
    for before, after in (('player_ui_begin_editing_profile(index);\n\t\tif (player_ui_get_edit_player_profile())',
                           'if (player_ui_get_edit_player_profile())'),
                          ('if (keep_picked && ', 'if (0 && '),
                          ('if (player_ui_get_edit_player_profile())\n\t\t\treturn TRUE;', 'return TRUE;'),
                          # the opening player's profile: never asked, asked for player 1 only, or a stale one kept
                          ('long players = settings_player_profile();', 'long players = NONE;'),
                          ('return player_ui_get_active_player_profile_index(settings_player);',
                           'return player_ui_get_active_player_profile_index(0);'),
                          (' && (players == NONE || players == index))', ')'),
                          ('main_menu_is_active() ||\n\t\t!pc_menu_split_players())', 'main_menu_is_active())'),
                          # several players here counted by co-op's spawn count alone (a split-screen network game has 1)
                          ('main_menu_is_active() ||\n\t\t!pc_menu_split_players())',
                           'main_menu_is_active() ||\n\t\tplayer_spawn_count < 2)'),
                          # the profile put on controller 0 whatever the one player here plays on
                          ('controller == NONE ? 0 : controller, &profile)', 'controller == NONE ? 0 : 0, &profile)'),
                          ('if (player_ui_get_edit_profile_index() == players)\n\t\t\treturn TRUE;', 'return TRUE;')):
        with source.mutating(MENU, before, after):
            result = run_opened(tmp_path, 'mutant')
        assert result.returncode == 1 and 'FAIL' in result.stdout, (before, result.stdout + result.stderr)
    # a screen that edits the profile opened with none: asked nothing, or opened anyway
    for before, after in (('if (pc_menu_screen_edits_profile(tag_index))', 'if (0)'),
                          ('\t\t\tplatform_log("menus: %s edits the profile and the name of a new one could not be asked", name);\n\t\treturn FALSE;',
                           '\t\t\tplatform_log("menus: %s edits the profile and the name of a new one could not be asked", name);\n\t\treturn TRUE;')):
        with source.mutating(TAGS, before, after):
            result = run_opened(tmp_path, 'mutant')
        assert result.returncode == 1 and 'FAIL' in result.stdout, (before, result.stdout + result.stderr)
    with source.mutating(TAGS, 'return menu_settings_screen_opened(replacement, target) ? replacement : NONE;',
                         'return replacement;'):
        with source.mutating(TAGS, 'return menu_settings_screen_opened(tag_index, name) ? tag_index : NONE;',
                             'return tag_index;'):
            with pytest.raises(AssertionError):
                source.assert_reaches(TAGS, 'pc_menu_screen_open', 'menu_settings_screen_opened')


# Every screen showing a profile row must open with a profile being edited: the settings screens begin it as they
# open; a screen of the disc's that shows one of our rows (patches.xml) gets its editing elsewhere, said here.
EDITING_BEGUN_ELSEWHERE = {
    'ui\\shell\\main_menu\\settings_select\\player_setup\\player_profile_edit\\advanced_controls\\advanced_controls_screen':
        'the disc profile editor: the profile picker begins editing the profile before it opens',
}


def profile_row_screens():
    """{tag name of a screen: profile rows it shows} for every spinner with a `profile.*` setting in the menu assets,
    found up the children (and patches.xml's rows, which put our widgets on the disc's screens) to the screens."""
    parents, settings = {}, {}
    for path in sorted((ROOT / 'port/assets/menus').rglob('*.xml')):
        root = ET.parse(path).getroot()
        for widget in root.iter('widget'):
            for child in widget.iterfind('child'):
                parents.setdefault(child.get('widget'), set()).add(widget.get('name'))
            if (widget.get('setting') or '').startswith('profile.'):
                settings[widget.get('name')] = widget.get('setting')
        for patch in root.iter('patch'):
            for row in patch.iter('row'):
                if row.get('widget'):
                    parents.setdefault(row.get('widget'), set()).add(patch.get('screen'))
    screens = {}
    for spinner, setting in settings.items():
        seen, pending = set(), [spinner]
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            if name in parents:
                pending.extend(parents[name])
            else:
                tag = name if '\\' in name else 'pc\\' + name.replace('/', '\\')
                screens.setdefault(tag, set()).add(setting)
    return screens


def test_every_screen_with_a_profile_row_begins_editing(tmp_path):
    screens = profile_row_screens()
    assert len(screens) >= 3 and set(EDITING_BEGUN_ELSEWHERE) <= set(screens), sorted(screens)
    if not cc.available():
        pytest.skip('A C compiler is required for the settings screen predicate')
    covered = menu_screens.screen_predicate(tmp_path, 'settings', sorted(screens))
    missing = [s for s in screens if not covered[s] and s not in EDITING_BEGUN_ELSEWHERE]
    assert not missing, f'screens showing profile rows that begin no editing: {missing}'


def test_a_settings_prefix_that_moved_fails(tmp_path):
    with source.mutating(TAGS, 'PC_MENU_TAG_PREFIX "xbox\\\\settings\\\\"', 'PC_MENU_TAG_PREFIX "xbox\\\\setup\\\\"'):
        with pytest.raises(AssertionError):
            test_every_screen_with_a_profile_row_begins_editing(tmp_path)
