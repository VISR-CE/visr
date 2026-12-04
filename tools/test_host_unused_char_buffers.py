"""A host function must not declare a local `char name[N]` buffer that nothing else in the function mentions.

Class: converting a string read (`host_config_string(key, def, buf, size)`) to a typed read (`host_config_boolean`)
leaves the buffer declared and unused, which `-Wunused-variable -Werror` rejects only in the build gates
(`ios_test.py`), after a host round trip. This scan finds it on any Mac in about a second.
"""
import re
import unittest

from probekit import source

LOCAL = re.compile(r"(?m)^[ \t]+(?:const[ \t]+)?char[ \t]+([^;(=\n]*);")


def unused_buffers(text):
    found = []
    for name, start, brace, end in source.definitions(text):
        body = source.mask(text[brace:end])
        for declaration in LOCAL.finditer(body):
            for buffer in re.findall(r"(\w+)\[[^\]]*\]", declaration.group(1)):
                if len(re.findall(r"\b" + buffer + r"\b", body)) < 2:
                    found.append((name, buffer))
    return found


class HostUnusedCharBuffers(unittest.TestCase):
    def test_scan_finds_a_leftover_buffer(self):
        text = "static int f(void)\n{\n\tchar value[32], debug[32];\n\tg(\"k\", debug, 32);\n\treturn debug[0];\n}\n"
        self.assertEqual(unused_buffers(text), [("f", "value")])

    def test_host_sources_have_none(self):
        problems = []
        for path in sorted((source.ROOT / "port/ios/host").glob("*.[cm]")):
            for function, buffer in unused_buffers(source.read(path)):
                problems.append(f"{path.name}: {function}: `{buffer}` is never used")
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
