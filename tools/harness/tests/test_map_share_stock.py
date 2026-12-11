"""Map sharing's stock-map check (map_share_files.c, map_share_map_stock_check): a map file's content is hashed on a
thread of its own, the answer is pending until it is done, and it is kept for the file's path, size and time
written."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harness import CHECK_FAILED, build, constant, function, mutated, read, run  # noqa: E402

CASES = ["pending-then-verdict", "not-stock", "unreadable", "known-content", "changed-file", "one-at-a-time",
         "no-thread"]

# a fault in map_share_files.c, the function it is in, and the case that must catch it
NEGATIVE_CONTROLS = {
    "answers-while-hashing": (("return _map_share_stock_pending;\n\t\tdispose_thread",
                               "return _map_share_stock_no;\n\t\tdispose_thread"),
                              "map_share_map_stock_check", "pending-then-verdict"),
    "never-kept": (("globals->stock_modified == modified &&", "0 &&"), "map_share_map_stock_check", "unreadable"),
    "stamp-ignored": (("globals->stock_modified == modified &&", ""), "map_share_map_stock_check", "changed-file"),
    "path-ignored": (("&&\n\t\t!csstrcasecmp(globals->stock_path, path)", ""), "map_share_map_stock_check",
                     "one-at-a-time"),
    "known-ignored": (("if (known && known->content_known)", "if (0)"), "map_share_map_stock_check",
                      "known-content"),
    "failure-not-kept": (("else if (job->failed && file_stamp(job->path, &size, &modified))", "else if (0)"),
                         "map_share_map_stock_check", "unreadable"),
    "every-map-stock": (("==\n\t\t_map_share_policy_stock_map ?", "!=\n\t\t99 ?"), "stock_answer_keep", "not-stock"),
    "content-not-kept": (("known->content_known = job->campaign >= 0;", "(void)0;"), "map_share_map_stock_check",
                         "pending-then-verdict"),
    "thread-kept-on-failure": (("\t\tglobals->stock_thread = NULL;\n\t\treturn _map_share_stock_no;",
                                "\t\treturn _map_share_stock_no;"), "map_share_map_stock_check", "no-thread"),
}


def generated(fault=None, faulty_function=None):
    header = read("port/linux/game/map_share.h")
    policy = read("port/linux/game/map_share_policy.h")
    source = read("port/linux/game/map_share_files.c")
    config = ""
    for name in ("MAP_SHARE_PATH_SIZE", "MAP_SHARE_HASH_BYTES"):
        config += f"#define {name} {constant(header, name)}\n"
    config += f"#define MAP_SHARE_POLICY_CONTENT_BYTES {constant(policy, 'MAP_SHARE_POLICY_CONTENT_BYTES')}\n"
    config += f"#define MAXIMUM_FILE_BYTES {constant(source, 'MAXIMUM_FILE_BYTES')}\n"
    text = ""
    for name in ("stock_answer_keep", "map_share_map_stock_check"):
        code = function(source, name)
        if fault and name == faulty_function:
            code = mutated(code, *fault)
        text += code + "\n"
    return (("config.inc", config), ("under_test.inc", text))


@pytest.mark.parametrize("case", CASES)
def test_case(case):
    status, output = run(build("map_share_stock", generated()), case)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control):
    fault, faulty_function, case = NEGATIVE_CONTROLS[control]
    status, output = run(build("map_share_stock", generated(fault, faulty_function)), case)
    assert status == CHECK_FAILED, f"map_share_files.c with a fault ({control}) passed '{case}': the test cannot see it"
