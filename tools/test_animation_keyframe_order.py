#!/usr/bin/env python3
"""A compressed animation whose keyframes are out of order is refused at load, before a search can halt on it.

The class: a check on a map's data that ends the game when the data is used. `animation_keyframe_search` halts when the
frame indices of a node do not rise to the animation's last frame, so the load must refuse every such animation. The
probe runs the real `compressed_animation_keyframes_problem` of `port/linux/game/tag_schema_models.c`; for each list of
frame indices it accepts, it also runs the real search over every frame, with a failed check ending the probe.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

CHECKS = "port/linux/game/tag_schema_models.c"
ANIMATIONS = "source/models/model_animations.c"

PRELUDE = r'''
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define SHORT_MAX 32767
#define UNSIGNED_SHORT_MAX 65535
#define FLAG(bit) (1 << (bit))
#define long int
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
enum { COMPRESSED_ANIMATION_NODE_HEADER_KEYFRAME_COUNT_BITS = 12 };
struct animation { short frame_count; };
#define match_assert(file, line, condition) \
    do { if (!(condition)) { printf("halt: line %d\n", line); exit(3); } } while (0)
'''

MAIN = r'''
/* probe FRAME_COUNT FRAME_INDEX... */
int main(int argc, char **argv)
{
    struct { unsigned long header; word frames[16]; byte keys[16]; } data;
    struct animation animation = { (short)atoi(argv[1]) };
    short count = (short)(argc - 2);
    char const *problem;
    short index;

    memset(&data, 0, sizeof(data));
    data.header = (unsigned long)count;
    for (index = 0; index < count; index++) data.frames[index] = (word)atoi(argv[index + 2]);
    problem = compressed_animation_keyframes_problem(&animation, (byte const *)&data, sizeof(data), 0, 1,
        sizeof(data.header) + sizeof(data.frames), sizeof(data.header), 1);
    if (problem) { printf("%s\n", problem); return 0; }
    if (count > 1)
    {
        for (index = (short)data.frames[0]; index < (short)data.frames[count - 1]; index++)
            animation_keyframe_search((short const *)data.frames, count, index);
    }
    printf("plays\n");
    return 0;
}
'''


@pytest.fixture(scope="module")
def binary():
    parts = [PRELUDE, probe_source.function(CHECKS, "animation_data_contains"),
             probe_source.function(CHECKS, "compressed_animation_keyframes_problem"),
             probe_source.function(ANIMATIONS, "animation_keyframe_search"), MAIN]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


@pytest.mark.parametrize("frames, verdict", [
    ([2, 3, 6, 9], "plays"),
    ([0, 9], "plays"),
    ([9], "plays"),
    ([], "plays"),
    ([2, 6, 3, 9], "compressed keyframes' order"),
    ([2, 3, 3, 9], "compressed keyframes' order"),
    ([9, 6, 3, 2], "compressed keyframes' order"),
    ([2, 3, 6], "compressed keyframes' last frame"),
    ([2, 3, 60000], "compressed keyframes' last frame"),
])
def test_only_keyframes_the_search_can_use_are_loaded(binary, frames, verdict):
    result = subprocess.run([str(binary), "10", *map(str, frames)], capture_output=True, text=True,
                            timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == verdict


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
