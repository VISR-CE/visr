"""A caller of `xgpu_texture_get` picks its shader's sampler by the type it is given, so every way out of the function
has to set the type and the description, the failed allocations too (port/linux/src/xbox_textures.c)."""
import re

from probekit import source

TEXTURES = 'port/linux/src/xbox_textures.c'


def exits_without_outputs(body):
    """The number of `return 0` statements, and the lines of those whose own block does not set both outputs first."""
    count, missing = 0, []
    for match in re.finditer(r'\breturn 0;', body):
        count += 1
        depth, start = 0, match.start()
        while start and depth >= 0:
            start -= 1
            depth += {'}': 1, '{': -1}.get(body[start], 0)
        block = body[start:match.start()]
        described = re.search(r'\*description = |xgpu_texture_describe\([^;]*\bdescription\);', block)
        if not re.search(r'\*type = ', block) or not described:
            missing.append(body.count('\n', 0, match.start()) + 1)
    return count, missing


def test_every_failure_sets_the_type_and_the_description():
    count, missing = exits_without_outputs(source.function(TEXTURES, 'xgpu_texture_get'))
    assert count >= 2
    assert missing == []


def test_the_check_finds_a_missing_output():
    assert exits_without_outputs('{\n\tif (bad)\n\t{\n\t\t*type = 1;\n\t\treturn 0;\n\t}\n}') == (1, [5])
