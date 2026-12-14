"""The real save of an edited player profile and the real write of a level reached: a setting saved from the menus reaches
the record of each local player on that profile, so the next write of that record keeps it instead of putting the old
controller settings back on disk. A level reached or finished while the menus are open keeps its progress through
that save."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harness import CHECK_FAILED, build, function, mutated, read, run  # noqa: E402

CASES = ["record-follows-save", "level-keeps-saved-settings", "other-players-untouched",
         "progress-during-settings", "progress-of-other-profile-untouched"]

UPDATE = ("player_ui_update_active_player_profile_record(local_player_index,\n"
          "\t\t\t\t\t\t\tplayer_ui_globals.edit_profile_index, &player_ui_globals.edit_profile.current.player);")

# a fault in player_ui.c and the cases that must catch it
NEGATIVE_CONTROLS = {
    # the record left as it was activated (the bug: a level reached wrote the old controller settings back)
    "record-not-updated": ((UPDATE, ""), ["record-follows-save", "level-keeps-saved-settings"]),
    # the edited copy saved as it was read when the editor opened (the bug: a level reached or finished while the
    # menus were open in a game that does not pause was lost when the profile was saved)
    "progress-not-merged": (("player_ui_merge_profile_progress();", ""), ["progress-during-settings"]),
}


def generated(fault=None):
    player_ui = read("source/interface/player_ui.c")
    save = function(player_ui, "player_ui_save_profile")
    if fault:
        save = mutated(save, *NEGATIVE_CONTROLS[fault][0])
    profile = read("source/saved games/player_profile.c")
    code = "\n".join([
        function(player_ui, "player_ui_update_active_player_profile_record"),
        function(player_ui, "player_ui_merge_profile_progress"),
        save,
        function(profile, "player_profile_save_last_level_played"),
        function(profile, "player_profile_save_level_completed"),
    ])
    return (("under_test.inc", code + "\n"),)


@pytest.mark.parametrize("case", CASES)
def test_profile_save_record(case):
    status, output = run(build("profile_save_record", generated()), case)
    assert status == 0, output


@pytest.mark.parametrize("fault,case", [(fault, case) for fault, (_, cases) in NEGATIVE_CONTROLS.items()
                                        for case in cases])
def test_fault_detected(fault, case):
    status, output = run(build("profile_save_record", generated(fault)), case)
    assert status == CHECK_FAILED, output
