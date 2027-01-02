#!/usr/bin/env python3
"""A compressed animation whose first keyframe sits at frame zero plays, instead of halting the game.

The class: a check on a map's data that only the development build made, which ends the game over data the shipping
game played. The map's own tools keep frame zero of a compressed animation for the default pose, so the first keyframe
of a node comes later; the keyframe search stopped the game when it did not, although the search itself handles a
keyframe at frame zero like any other.

The probe runs the real `animation_keyframe_search` of `source/models/model_animations.c` with every failed check
ending the probe as it ends the game.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SOURCE = "source/models/model_animations.c"

PRELUDE = r'''
#include <stdio.h>
#include <stdlib.h>
#define TRUE 1
#define match_assert(file, line, condition) \
    do { if (!(condition)) { printf("halt: line %d\n", line); exit(3); } } while (0)
'''

MAIN = r'''
static void search_all(char const *name, short const *frame_indices, short count)
{
    short frame;
    printf("%s:", name);
    for (frame = 0; frame < frame_indices[count - 1]; frame++)
    {
        if (frame < frame_indices[0]) { printf(" -"); continue; }
        printf(" %d", animation_keyframe_search(frame_indices, count, frame));
    }
    printf("\n");
    fflush(stdout);
}

int main(int argc, char **argv)
{
    static short const usual[] = { 2, 3, 6, 8 };
    static short const from_zero[] = { 0, 3, 4, 8 };
    static short const two_from_zero[] = { 0, 5 };

    if (argc > 1 && argv[1][0] == 'z')
    {
        search_all("from zero", from_zero, 4);
        search_all("two from zero", two_from_zero, 2);
    }
    else
    {
        search_all("usual", usual, 4);
    }
    return 0;
}
'''


@pytest.fixture(scope="module")
def binary():
    parts = [PRELUDE, probe_source.function(SOURCE, "animation_keyframe_search"), MAIN]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


def run(binary, mode):
    return subprocess.run([str(binary), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


def test_keyframes_that_start_after_frame_zero_are_found_as_before(binary):
    result = run(binary, "usual")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == ["usual: - - 0 1 1 1 2 2"]


def test_a_first_keyframe_at_frame_zero_is_found_like_any_other(binary):
    result = run(binary, "zero")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == ["from zero: 0 0 0 1 2 2 2 2", "two from zero: 0 0 0 0 0"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
