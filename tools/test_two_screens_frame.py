"""Class: a screen-size decision that reads the game's state before the game has any. `screen_mode_choose` first runs
as the rasterizer starts, before the game's globals exist, so it asks only the frame's latched answer
(`halo_view_display`, which is `halo_views_separate`), and the latch counts the game's views only once the host says it
shows two displays (the simulator crashed at launch reading the cinematic globals;
tools/test_duo_views_separate.py runs the latch and checks the count is not read before)."""
from probekit import source


def test_window_count_is_asked_only_while_two_views_are_presenting():
    body = source.body("port/linux/src/d3d8_device.c", "screen_mode_choose")
    assert source.calls_in_order(body, "halo_view_display(", "progress_bar_is_active(")
    assert "main_get_window_count" not in source.called_names(body)
