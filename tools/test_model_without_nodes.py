#!/usr/bin/env python3
"""A model with no nodes draws nothing, instead of halting the game.

The class: a map's block that a draw path indexes without the map having to supply anything there. Every part of a
model is drawn relative to a node, and `render_model_parts` stops the game when a part's centroid node is not one of
the model's nodes, which no index is when the model has none. Placement already treats such a model as no model; the
draw path did not. Load validation now empties the regions of a model without nodes, so nothing of it is drawn.

The probe runs the real `model_without_nodes_check` of `port/linux/game/tag_schema_models.c` and then walks the
model the way the draw does, with the draw's own check ending the probe as it ends the game.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SCHEMA = "port/linux/game/tag_schema_models.c"
CHECK = "model_without_nodes_check"

PRELUDE = r"""
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
struct tag_block { long count; void *address; };
struct tag_validation { int corrections; };
struct model { struct tag_block nodes; struct tag_block regions; };
static void tag_validate_correct(struct tag_validation *validation, char const *format, ...)
{
    va_list arguments;
    va_start(arguments, format);
    printf("corrected: ");
    vprintf(format, arguments);
    printf("\n");
    va_end(arguments);
    validation->corrections++;
}
"""

MAIN = r"""
/* (as render_model_parts: each drawn part needs its centroid node, 0 when it names none, among the model's) */
static void draw(struct model const *model)
{
    long region;

    for (region = 0; region < model->regions.count; region++)
    {
        if (!(0 < model->nodes.count)) { puts("halt: a part's node is not one of the model's"); exit(3); }
        printf("drew region %ld\n", region);
    }
}

int main(int argc, char **argv)
{
    char mode = argc > 1 ? argv[1][0] : 'u';
    struct tag_validation validation = { 0 };
    int nodes[2], regions[2];
    struct model model = { { mode == 'n' ? 0 : 2, nodes }, { mode == 'e' ? 0 : 2, regions } };

#ifdef HAVE_CHECK
    model_without_nodes_check(&validation, &model);
#endif
    draw(&model);
    printf("corrections %d\n", validation.corrections);
    return 0;
}
"""


@pytest.fixture(scope="module")
def binary():
    parts = [PRELUDE]
    if probe_source.defined_in(probe_source.read(SCHEMA), CHECK):
        parts += ["#define HAVE_CHECK 1\n", probe_source.function(SCHEMA, CHECK)]
    parts.append(MAIN)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


def run(binary, mode):
    return subprocess.run([str(binary), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


def test_a_model_with_nodes_is_left_alone(binary):
    result = run(binary, "usual")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == ["drew region 0", "drew region 1", "corrections 0"]
    result = run(binary, "empty")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == ["corrections 0"]


def test_a_model_without_nodes_draws_nothing(binary):
    result = run(binary, "nodeless")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "corrected: the model has no nodes, so its 2 regions are not drawn",
        "corrections 1",
    ]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
