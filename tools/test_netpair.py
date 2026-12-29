"""Two machines, a host and a client, stay in step across a lossy link, a revert and a changed roster.

tools/netpair compiles the real netcode functions of both sides and joins them with a simulated link, on every network
version a game can have. A bug still open there is an expected failure of its cases (`bugs` in driver.c). The same
cases run with either machine as it was before the fixes, and with either one built from the last release's sources, as a
mixed game has it. The release's hosted games are also listed on this build's server browser, and the other way around.

The source check below them keeps the client's object-lifetime hook complete: a table that holds an object's ID and is
not cleared when the object is deleted is taken for the next object made with that ID.
"""
import collections
import io
import re
import subprocess
import tarfile

import pytest

from netpair import build, listing
from probekit import source

LINE = re.compile(r"^(ok|REPRODUCED|BY-DESIGN|UNEXPECTED) +(\S+) +(v\d+) (.*)$", re.M)
SCENARIOS = {"baseline", "npc-revert", "stale-death", "object-lifetime", "lost-child", "loose-ammo", "departed-slot",
             "roster", "two-reverts", "rejoin"}
# the release whose players meet the current build's
RELEASE = "visr-v0.6.25"
VERSIONS = {f"v{number}" for number in range(38, 45)}


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    """run(released, *arguments): the driver's result, the machines named in `released` built without the fixes."""
    directory = tmp_path_factory.mktemp("netpair")
    driver = build.build_driver(directory)
    peers = {released: build.build_peer(directory, released) for released in (False, True)}

    def run(released, *arguments):
        return build.run(directory, driver, peers["host" in released], peers["client" in released], arguments)
    return run


def every_case_ran_as_expected(result):
    cases = LINE.findall(result.stdout)
    assert result.returncode == 0 and cases, result.stdout + result.stderr
    # every scenario ran on every version, so none was dropped from the driver's lists
    versions = collections.defaultdict(set)
    for _, scenario, version, _ in cases:
        versions[scenario].add(version)
    assert set(versions) == SCENARIOS
    assert all(found == VERSIONS for found in versions.values()), versions


@pytest.mark.parametrize("released", [(), ("host",), ("client",), ("host", "client")],
                         ids=lambda roles: "released-" + "-".join(roles) if roles else "current")
def test_every_case_does_what_is_expected(pair, released):
    every_case_ran_as_expected(pair(released))


@pytest.fixture(scope="module")
def release_tree(tmp_path_factory):
    """The release's own sources."""
    archive = subprocess.run(["git", "-C", str(build.ROOT), "archive", RELEASE, "source", "port", "tools"],
                             capture_output=True)
    if archive.returncode:
        pytest.skip(f"{RELEASE} is not in this clone")
    tree = tmp_path_factory.mktemp("release") / "tree"
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as files:
        files.extractall(tree, filter="data")
    return tree


@pytest.fixture(scope="module")
def release_pair(release_tree, tmp_path_factory):
    """The driver, and a machine built from the release's own sources beside one built from these."""
    directory = tmp_path_factory.mktemp("netpair-release")
    return (directory, build.build_driver(directory), build.build_peer(directory / "release", tree=release_tree),
            build.build_peer(directory / "current"))


@pytest.mark.parametrize("role", ["host", "client"])
def test_the_release_plays_with_this_build(release_pair, role):
    directory, driver, release, current = release_pair
    host, client = (release, current) if role == "host" else (current, release)
    result = build.run(directory, driver, host, client, ())
    every_case_ran_as_expected(result)
    assert "wire" in result.stdout, "the two builds' message sizes were not compared"


# ---------- a game hosted by one build is listed, and can be chosen, on the other

@pytest.fixture(scope="module")
def listing_programs(release_tree, tmp_path_factory):
    """{(build, place): program}, for the Internet directory and the LAN."""
    directory = tmp_path_factory.mktemp("netpair-listing")
    return {(name, place): make(directory / name / place, tree)
            for name, tree in (("release", release_tree), ("current", build.ROOT))
            for place, make in (("directory", listing.build_directory), ("lan", listing.build_advertise))}


def shown(programs, place, host, player, *hosted):
    """What `player` shows of the game `host` announces, as {field: value}."""
    def run(name, *arguments):
        return subprocess.run([str(programs[name, place]), *arguments], check=True, capture_output=True,
                              text=True).stdout
    line = run(player, "read", run(host, "write", *map(str, hosted)).strip())
    return {name: int(value) for name, value in re.findall(r"\b(\w+)=(\d+)", line)}


# the arguments after the version: whether the game is in progress and, on the LAN, whether Delta's port is open
@pytest.mark.parametrize("place, states", [("directory", [(0,), (1,)]), ("lan", [(0, 0), (0, 1), (1, 0), (1, 1)])],
                         ids=["directory", "lan"])
@pytest.mark.parametrize("host, player", [("release", "current"), ("current", "release")],
                         ids=["release-hosts", "release-joins"])
def test_the_release_and_this_build_can_choose_each_others_games(listing_programs, place, states, host, player):
    for version in (38, 43, 44):   # (the only versions a host announces)
        for state in states:
            game = shown(listing_programs, place, host, player, version, *state)
            assert (game["listed"], game["join"], game["version"], game["kind"]) == (1, 1, version, 0), (version, state,
                                                                                                          game)
    # a version neither build has is not offered, so the cases above can fail
    for state in states:
        assert shown(listing_programs, place, host, player, 45, *state)["join"] == 0


# ---------- every client table that holds an object's ID is cleared by the lifetime hook

HOOK = {build.OBJECTS_C: "network_client_object_deleted", build.ACTORS_C: "network_actors_client_object_deleted",
        build.DISTRIBUTED_C: "network_distributed_client_object_deleted"}
SOURCES = [build.OBJECTS_C, build.ACTORS_C, build.DISTRIBUTED_C, build.COOP_C, "port/linux/game/network_damage.c",
           "port/linux/game/network_aim_assist.c", "port/linux/game/network_away.c", "port/linux/game/coop_enemies.c"]
HOST = "the host's"
SCRATCH = "filled and used within one call"
# the tables with an object's ID that the hook leaves alone, and why
NOT_CLEARED = {
    "objects_host_told": HOST, "objects_host_revert_alive": HOST, "objects_host_rest_times": HOST,
    "objects_host_viewers": HOST, "objects_host_vehicle_predictions": HOST, "host_damage_animations": HOST,
    "host_actors": HOST, "host_sent_devices": HOST, "host_sent_transforms": HOST, "host_sent_looks": HOST,
    "host_attachments": HOST, "checkpoint_attachments": HOST, "objects_host_revert_told": HOST,
    "host_looping_sounds": HOST, "host_devices": HOST, "coop_events": HOST,
    "coop_enemies": HOST, "damage_history": HOST, "damage_explosions": HOST, "damage_events": HOST,
    "distributed_predictions": HOST, "distributed_accepted": HOST, "distributed_host_speeds": HOST,
    "distributed_sent_units": HOST, "distributed_host_states": HOST,
    "damage_reports": "this tick's hits, on their way to the host, whose object it may still be",
    "coop_presentation": "the host's messages, buffered as they came and looked up as they are played",
    "states": SCRATCH, "inventories": SCRATCH,
}
OBJECT_WORDS = "object|unit|vehicle|weapon|item|parent|child|elevator|target"
OBJECT_MEMBER = re.compile(rf"(?:\w*_)?(?:{OBJECT_WORDS})s?_ind(?:ex|ices)")


def object_tables(text, structures):
    """The static variables in `text` that can hold objects' IDs: an array of longs indexed by object or named for
    objects, or anything of a structure with a member named for an object's index."""
    found = set()
    for name, dimensions, tag, body in source.static_variables_in(text):
        if tag or body:
            holds = holds_object(body or structures.get(tag, ""), structures, set())
        else:
            holds = "OBJECTS" in dimensions or dimensions and re.search(OBJECT_WORDS, name)
        if holds:
            found.add(name)
    return found


def holds_object(kind, structures, seen):
    if any(OBJECT_MEMBER.fullmatch(name) for name in source.members_in(kind, "long")):
        return True
    inner = set(re.findall(r"\w+", kind)) & set(structures) - seen
    return any(holds_object(structures[tag], structures, seen | inner) for tag in inner)


def uncleared(texts):
    """The tables that hold objects' IDs and are neither cleared by the hook nor listed with a reason."""
    structures = {}
    for text in [source.read(build.ROOT / build.DISTRIBUTED_H), *texts.values()]:
        structures.update(source.structures_in(text))
    hooks = "\n".join(source.body_in(texts[path], name, path) for path, name in HOOK.items())
    tables = set().union(*(object_tables(text, structures) for text in texts.values()))
    return {table for table in tables - set(NOT_CLEARED) if not re.search(rf"\b{table}\b", hooks)}, tables


@pytest.fixture(scope="module")
def texts():
    return {path: source.read(build.ROOT / path) for path in SOURCES}


def test_the_lifetime_hook_clears_every_client_table_of_objects(texts):
    missing, tables = uncleared(texts)
    assert not missing, ("clear these when their object is deleted (network_client_object_deleted) and add them to "
                         f"CLIENT_OBJECT_TABLES in tools/netpair/build.py, or give the reason in NOT_CLEARED: {missing}")
    assert not set(NOT_CLEARED) - tables, "NOT_CLEARED names tables that are gone"
    assert tables - set(NOT_CLEARED) == set(build.CLIENT_OBJECT_TABLES), "the run-time check misses a table"


@pytest.mark.parametrize("path, table", [
    (build.OBJECTS_C, "static long objects_client_newest[MAXIMUM_TRACKED_OBJECTS];"),
    (build.ACTORS_C, "static struct\n{\n\tlong time;\n\tlong unit_index;\n} client_newest[4];"),
    (build.DISTRIBUTED_C, "static struct distributed_newest\n{\n\tlong vehicle_index;\n} distributed_newest_ones[4];"),
    ("port/linux/game/network_damage.c", "static struct client_actor damage_newest[4];"),
])
def test_a_new_table_of_objects_has_to_be_in_the_hook(texts, path, table):
    missing, _ = uncleared({**texts, path: texts[path] + "\n" + table + "\n"})
    assert missing == {re.search(r"(\w+)\[\w+\];$", table)[1]}
