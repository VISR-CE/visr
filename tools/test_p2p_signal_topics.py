"""Internet play's signalling asks a broker for one topic for each thing it wants.

The class: a list sized by a count kept by hand beside the enum that indexes it. `broker_sync_topics` kept its
topics in arrays of `NUMBER_OF_TOPICS`, 6, after a seventh topic (the slot of the host being joined) was added: the
seventh was written past the array and never asked for, so a join by link or code never heard the host's listing
("the game ended", "another version", "a newer invite"). The count is now the enum's last member.

The whole of `port/linux/src/p2p_signal.c` is compiled (warnings are errors, with the address sanitizer) against a
fake broker (tools/harness/tests/p2p_signal_topics.c) that reads back every SUBSCRIBE and UNSUBSCRIBE.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from harness import CHECK_FAILED, enum_with, mutated, read  # noqa: E402
import save_test_source as probe_source  # noqa: E402

FIXTURE = ROOT / "tools/harness/tests/p2p_signal_topics.c"
SIGNAL = "port/linux/src/p2p_signal.c"
CASES = ("join-slot", "join-ends", "no-retain", "reconnect", "browsing", "every-topic")

# the count as it was: one short of the topics
SHORT_COUNT = ("\tNUMBER_OF_TOPICS,\n};", "};\nenum { NUMBER_OF_TOPICS = 6 };")
# a fault in p2p_signal.c each case must see: (old, new), case
NEGATIVE_CONTROLS = {
    "slot-not-wanted": (("signalling.joins[0].active ? signalling.join_slot : \"\"", "0 ? signalling.join_slot : \"\""),
                        "join-slot"),
    "slot-kept": (("\t\tif (had[0])\n\t\t\tbroker_topic(broker, had, 0, 0);", "\t\t;"), "join-ends"),
    "slot-without-retain": (("broker->retain_available && signalling.joins[0].active", "signalling.joins[0].active"),
                            "no-retain"),
    "topics-remembered": (("\tmemset(broker->topics, 0, sizeof(broker->topics));", "\t;"), "reconnect"),
    "slot-not-handed-on": (("\t\tp2p_lobby_slot_heard(topic + sizeof(P2P_LOBBY_SLOT_PREFIX) - 1, payload, size, retained);",
                            "\t\t;"), "join-slot"),
}


def build(work, fault=None, relaxed=()):
    assert probe_source.available(), "a C compiler is required for the signalling topics"
    text = read(SIGNAL)
    if fault:
        text = mutated(text, *fault)
    (work / "under_test.inc").write_text(text)
    executable = work / "p2p_signal_topics"
    probe_source.build([FIXTURE], executable, includes=[ROOT / "tools/harness/include", work],
                       relaxed=["unused-function", "unused-variable", *relaxed], compiler="clang",
                       options=["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                "-iquote", str(ROOT / "port/linux/src")])
    return executable


def run(executable, case):
    result = subprocess.run([str(executable), case], capture_output=True, text=True, timeout=60)
    return result.returncode, (result.stdout + result.stderr).strip()


@pytest.fixture(scope="module")
def executable(tmp_path_factory):
    try:
        return build(tmp_path_factory.mktemp("p2p-signal-topics"))
    except RuntimeError as error:
        pytest.fail(f"p2p_signal_topics.c does not compile:\n{error}")


@pytest.mark.parametrize("case", CASES)
def test_case(executable, case):
    status, output = run(executable, case)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control, tmp_path):
    fault, case = NEGATIVE_CONTROLS[control]
    status, output = run(build(tmp_path, fault), case)
    assert status == CHECK_FAILED, f"p2p_signal.c with a fault ({control}) passed '{case}': the test cannot see it"


def test_a_count_short_of_the_topics_does_not_compile(tmp_path):
    """the bug as it was: the compiler sees the write past the list (the builds turn their warnings off)"""
    with pytest.raises(RuntimeError) as error:
        build(tmp_path, SHORT_COUNT)
    assert "-Warray-bounds" in str(error.value), str(error.value)


def test_a_count_short_of_the_topics_is_stopped_at_the_write(tmp_path):
    """and with that warning off, as the builds have it: the sanitizer stops the write past the list"""
    status, output = run(build(tmp_path, SHORT_COUNT, relaxed=["array-bounds"]), "every-topic")
    assert status != 0 and "index 6 out of bounds" in output, output


def test_the_count_is_the_enumeration_s_last_member():
    """so a topic added to the enumeration is counted: the count is not a number written beside it"""
    topics = enum_with(read(SIGNAL), "_topic_join_slot")
    members = [line.split("/*")[0].strip().rstrip(",") for line in topics.splitlines()]
    members = [member for member in members if member and member[0] in "_N"]
    assert members[-1] == "NUMBER_OF_TOPICS", members
    assert all(member.startswith("_topic_") for member in members[:-1]), members
