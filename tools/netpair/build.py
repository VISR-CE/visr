#!/usr/bin/env python3
"""netpair: a two-machine network harness without a network.

The real host and joiner netcode functions, taken from the sources by name, are compiled over a small fake world into
one library (`peer.c`), which `driver.c` loads twice, a host and a client, each with its own statics, as two processes
would have. The two are joined by a simulated link (delay, loss, reordering, repeats), so a run is seeded and replays.
It needs clang and Python: no game assets, sockets, simulator or 32-bit C library.

    python3 tools/netpair/build.py                      # build and run every scenario on every network version
    python3 tools/netpair/build.py --only npc-revert    # one scenario (see main() in driver.c)
    python3 tools/netpair/build.py --only sweep         # the timing window of a revert, for each link delay
    python3 tools/netpair/build.py --released client    # the client as it was before the fixes in RELEASED
    python3 tools/netpair/build.py --host-tree OLDER    # the host from another source tree, the client from this one
    python3 tools/netpair/build.py --keep DIRECTORY     # save both libraries, for --host-library and --client-library
    python3 tools/netpair/build.py --verbose            # the real code's own error() lines, per machine and tick

The exit status is the number of cases that did not do what was expected. A case of a bug still open (`bugs` in
driver.c) prints REPRODUCED and counts as expected; the change that fixes the bug closes it there, and from then on
the case has to pass. tools/test_netpair.py is the pytest entry.

To pair a release with this tree, extract it (`git archive visr-v0.6.25 | tar --extract --directory OLDER`) and give it
as `--host-tree` or `--client-tree`. The names it does not have yet are stand-ins (ABSENT in peer.c).

What is real and what is a stand-in is listed at the top of peer.c.
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc, source  # noqa: E402

# ---------- what is taken from the sources, by name

DISTRIBUTED_C = "port/linux/game/network_distributed.c"
DISTRIBUTED_H = "port/linux/game/network_distributed.h"
OBJECTS_C = "port/linux/game/network_objects.c"
ACTORS_C = "port/linux/game/network_actors.c"
COOP_C = "port/linux/game/network_coop.c"
MAIN_C = "source/main/main.c"
PLAYERS_C = "source/game/players.c"
GAME_C = "source/game/game.c"
DATA_C = "source/memory/data.c"
NETWORK_GAME_C = "source/networking/network_game_manager.c"
VERSION_H = "port/linux/include/halo_network_version.h"
MESSAGE_H = "source/bungie_net/common/message_header.h"
MESSAGE_C = "source/bungie_net/common/message_header.c"
DELETED_PROCS_C = "source/objects/object_deleted_procs.c"

FUNCTIONS = [
    (MESSAGE_C, ["build_message_header"]),
    (DELETED_PROCS_C, ["object_deleted_procs_call"]),
    (DISTRIBUTED_C, [
        "network_distributed_wire_epoch_size", "network_distributed_wire_copy",
        "distributed_real_valid", "distributed_point_valid", "distributed_object_index_valid",
        "distributed_axes_make_valid", "distributed_vector_pack", "distributed_vector_unpack",
        "distributed_vitality_pack", "distributed_vitality_unpack", "distributed_angle_pack", "distributed_angle_unpack",
        "distributed_batch_flush", "distributed_batch_room", "distributed_batch_append", "distributed_batch_add",
        "distributed_batches_flush", "distributed_fill_header", "distributed_entry_size", "distributed_send",
        "distributed_send_to_machine", "distributed_send_to_machine_reliably",
        "distributed_player_to_byte", "distributed_player_from_byte",
        "distributed_advance_checkpoint", "distributed_restore_checkpoint", "network_distributed_reverted",
        "distributed_reset_checkpoint_state", "distributed_checkpoint_to_machine", "distributed_checkpoint_ready",
        "network_distributed_tick", "distributed_message_stale", "distributed_message_epoch_valid",
        "distributed_strip_epoch", "distributed_batch_next", "network_distributed_machine_takes_stamp",
        "network_distributed_handle_message", "distributed_handle_message_in_epoch",
        "network_distributed_handle_stream_message", "network_distributed_client_object_deleted",
    ]),
    (OBJECTS_C, [
        "network_objects_new_object_index", "network_objects_may_delete", "distributed_object_networked",
        "network_objects_client_has", "network_objects_entry_size",
        "distributed_vector_valid", "distributed_transform_valid",
        "distributed_object_state_unpack", "distributed_state_from_object",
        "distributed_change_from_object", "distributed_host_update_objects",
        "network_objects_coop_reverting", "host_revert_delete", "host_revert_deletes",
        "host_revert_deletes_parent", "network_objects_coop_reverted",
        "distributed_object_send_rank", "network_objects_client_asked",
        "distributed_host_placed_object", "distributed_host_rest_state_due", "distributed_host_send_states",
        "distributed_inventory_from_unit", "distributed_checksum", "distributed_host_send_inventories",
        "network_objects_host_tick",
        "network_client_object_deleted", "distributed_client_release_item", "distributed_client_delete", "distributed_client_create_failed",
        "distributed_client_change_valid", "distributed_client_apply_change", "distributed_client_create",
        "network_objects_handle_changes", "network_objects_handle_synchronized",
        "distributed_client_dead_biped", "distributed_client_dead_vehicle", "network_objects_handle_states",
        "distributed_client_note_own_inventory", "distributed_client_own_settled",
        "distributed_client_apply_inventory", "network_objects_handle_inventories",
        "distributed_client_note_own_inventories",
        "network_objects_client_tick", "network_objects_client_resynchronize", "network_objects_host_reverted",
        "network_objects_new_game",
    ]),
    (ACTORS_C, [
        "angles_pack", "angles_unpack", "host_actor_for", "client_actor_for", "actor_unit_valid",
        "actor_state_from_unit", "actor_state_apply", "network_actors_new_game", "network_actors_note_control",
        "network_actors_host_tick", "network_actors_entry_size", "network_actors_handle_states",
        "network_actors_client_object_deleted", "network_actors_drive",
    ]),
    (COOP_C, [
        "coop_player_present", "coop_player_count", "coop_player_has_living_unit", "network_coop_checkpoint_saved",
        "checkpoint_players_match", "coop_respawn_if_no_living_players",
        "coop_seats_of_slot", "coop_reconcile_departures",
        "coop_seats_have_players", "network_coop_reverting", "coop_restore_local_players", "coop_reseat_players",
        "network_coop_reverted",
        # its scripts' attachments, an event a client applies
        "event_new", "send_to_clients", "host_send_events", "host_resend_update", "object_find", "send_attach",
        "host_attachments_restore", "host_attachment_find", "host_send_attachments", "network_coop_note_attach",
        "network_coop_note_detach", "client_apply_attach", "network_coop_handle_events",
        "network_coop_event_entry_size",
    ]),
    (DATA_C, ["datum_initialize", "datum_new", "datum_new_at_index", "datum_delete"]),
    (PLAYERS_C, ["machine_add_player", "machine_remove_player", "player_new", "player_delete", "player_died",
                 "local_player_get_player_index", "local_player_set_player_index"]),
    (GAME_C, ["remove_quitting_players_from_game"]),
    (NETWORK_GAME_C, ["network_game_player_slot_reusable", "network_game_player_slot_held", "network_game_player_forget",
                      "network_game_player_give_way", "network_game_spawn_player"]),
    (MAIN_C, ["main_coop_host_revert"]),
]

# functions defined more than once in a file: which one (a string only that definition holds)
WHICH = {
    (COOP_C, "coop_player_present"): "machine_get_player_list",
    (DISTRIBUTED_C, "distributed_handle_message_in_epoch"): "struct distributed_message_header header;",
}

STRUCTURES = [
    (DISTRIBUTED_H, ["distributed_message_header", "distributed_vector"]),
    (DISTRIBUTED_C, ["distributed_client_identity", "distributed_unit_state", "distributed_relayed_action",
                     "distributed_pickup", "distributed_player_statistics", "distributed_player_ping",
                     "distributed_batch", "distributed_packer", "distributed_structure_bsp"]),
    (OBJECTS_C, ["distributed_object_change", "distributed_object_state", "distributed_inventory",
                 "distributed_object_change_message", "distributed_object_state_message",
                 "distributed_inventory_message", "distributed_damage_animation"]),
    (ACTORS_C, ["distributed_actor_state", "distributed_actor_state_message", "host_actor", "client_actor"]),
    (COOP_C, ["coop_checkpoint_players", "distributed_coop_event", "distributed_coop_events_message"]),
]

# the enum that holds the member
ENUMERATIONS = [
    ("source/game/player_queues_new.h", ["DISTRIBUTED_INPUT_HISTORY"]),
    ("source/scenario/scenario.h", ["MAXIMUM_OBJECT_NAMES_PER_SCENARIO"]),
    (MESSAGE_H, ["MAXIMUM_MESSAGE_SIZE"]),
    (DISTRIBUTED_C, ["STATISTICS_INTERVAL_TICKS", "_distributed_pose_facing",
                     "DISTRIBUTED_UNIT_STATE_MINIMUM_SIZE"]),
    (DISTRIBUTED_H, ["_distributed_message_batch", "_distributed_to_clients", "MAXIMUM_TRACKED_OBJECTS"]),
    (OBJECTS_C, ["INVENTORY_INTERVAL_TICKS", "_object_change_create", "_distributed_object_carried_bit",
                 "_send_rank_player_unit", "_host_state_moving", "_host_inventory_to_all",
                 "MAXIMUM_QUEUED_DAMAGE_ANIMATIONS"]),
    (COOP_C, ["MAXIMUM_QUEUED_EVENTS", "_coop_event_attach", "_coop_attach"]),
    (ACTORS_C, ["CONTROL_HELD_TICKS", "_angle_yaw", "_distributed_actor_rides_bit"]),
]

MACROS = [
    (MESSAGE_H, ["GET_MESSAGE_FLAGS", "GET_MESSAGE_TYPE", "GET_MESSAGE_SIZE"]),
    (VERSION_H, ["HALO_NETWORK_VERSION_SHARED_CONTRACT", "HALO_NETWORK_STAMP_WINDOW_TICKS"]),
    (DISTRIBUTED_H, ["DATAGRAM_ENTRIES", "RELIABLE_ENTRIES", "REMOTE_BLEND_DISTANCE", "REMOTE_CORRECTION_TOLERANCE",
                     "UNIT_WORLD_BOUND", "REMOTE_VEHICLE_BLEND_DISTANCE", "DISTRIBUTED_UNIT_SCALE",
                     "DISTRIBUTED_VELOCITY_SCALE", "DISTRIBUTED_ANGULAR_VELOCITY_SCALE"]),
    (DISTRIBUTED_C, ["DISCORD_ID_SIZE", "DISCORD_NAME_SIZE", "BATCH_MESSAGE_OVERHEAD", "BATCH_EMPTY_SIZE", "VITALITY_SCALE", "MAXIMUM_NOTICE_LENGTH"]),
    (COOP_C, ["OBJECT_REFRESH_TICKS"]),
    (OBJECTS_C, ["AGE_SCALE", "REMOTE_OBJECT_TOLERANCE", "REMOTE_OBJECT_ANGLE_TOLERANCE", "OBJECT_WORLD_BOUND",
                 "LOCAL_VEHICLE_TOLERANCE", "CTF_FLAG_TEAMS", "ODDBALL_TEAMS"]),
]

INLINES = [
    (VERSION_H, ["halo_network_version_has_checkpoint_epoch", "halo_network_stamp_in_window",
                 "halo_network_stamp_accepts"]),
]

RELAXED = ["unused-function", "unused-variable", "unused-but-set-variable", "unused-value", "comment",
           "missing-braces", "format"]

# network_objects.c and network_actors.c each set this to the same value in their own enum; one translation unit
# takes it once
DUPLICATE_ENUMERATOR = "\tMAXIMUM_ENTRIES_PER_MESSAGE = 64,\n"
# and network_coop.c repeats network_objects.c's list of the types it syncs
DUPLICATE_TYPES = ("\tNETWORKED_OBJECT_TYPES = _object_mask_biped | _object_mask_vehicle | _object_mask_weapon | "
                   "_object_mask_equipment,\n")

# file-scope variables, between the sources' probe-region markers
REGIONS = [
    (DISTRIBUTED_C, "distributed tables"),
    (OBJECTS_C, "network object tables"),
    (OBJECTS_C, "damage animation tables"),
    (ACTORS_C, "network actor tables"),
    (COOP_C, "checkpoint roster"),
    (COOP_C, "coop events"),
    (COOP_C, "coop resend"),
    (COOP_C, "coop attachments"),
]

# A client's tables that hold an object's ID, which network_client_object_deleted clears. tools/test_netpair.py checks
# that the list is complete, and the object-lifetime scenario that each is empty of an object once it is deleted.
CLIENT_OBJECT_TABLES = [
    "objects_client_has", "objects_client_dead", "objects_client_unsteered_path", "objects_client_new_objects",
    "objects_client_own_vehicles", "objects_client_own_inventories", "objects_client_picked_up_weapons",
    "client_damage_animations", "client_actors", "distributed_own_positions",
]

# The fixes, taken out again: what a machine running a build from before them does. Each is applied to the extracted
# text (never to the tree), and fails if the text it replaces is not there exactly once.
RELEASED = {
    "network_client_object_deleted": [
        ("if (object_index == NONE || !network_game_distributed_client())", "if (TRUE)"),
    ],
    "host_revert_deletes": [
        ("return absolute_index < MAXIMUM_TRACKED_OBJECTS &&", "return FALSE &&"),
    ],
    "host_attachments_restore": [
        ("if (checkpoint_attachment_count == NONE)", "if (TRUE)"),
    ],
    "coop_reseat_players": [
        ("if (!roster_before_load.valid)", "if (TRUE)"),
    ],
    "coop_seats_have_players": [
        ("if (!player_try_and_get(players[local_player_index]))", "if (!checkpoint_players_match())"),
    ],
    "coop_reconcile_departures": [
        ("if (!coop_seats_of_slot(NONE))", "if (!checkpoint_players_match())"),
    ],
}


def region_of(tree, path, name):
    """A probe region of `path` in `tree`. A tree older than the markers has none: there the region is every file-scope
    declaration that shares a line with this tree's region."""
    text = source.read(tree / path)
    if tree == ROOT:
        return source.region_in(text, name, path)
    lines = {line for line in source.region_in(source.read(ROOT / path), name, path).split("\n")
             if re.match(r"\S.{13}", line)}   # (longer than `static struct`, which many share)
    found = [declaration for declaration in re.split(r"\n\n(?=[\w/#])", text)
             if lines.intersection(declaration.split("\n"))]
    if not found:
        raise LookupError(f"{path} has nothing of the region {name!r}")
    return "\n\n".join(found) + "\n"


def generate(directory, released=False, tree=ROOT):
    """Write the code extracted from `tree` to `directory`; returns the names that `tree` does not have. This tree has
    them all. For another version's, peer.c sees ABSENT_name for each one and supplies what that version did there."""
    absent = []

    def text(path):
        return source.read(tree / path)

    def taken(name, take):
        try:
            return [take()]
        except LookupError:
            if tree == ROOT:
                raise
            absent.append(name)
            return []

    types, prototypes, bodies = [], [], []
    patches = dict(RELEASED) if released else {}
    for path, members in ENUMERATIONS:
        for member in members:
            code = source.enumeration_in(text(path), member, path)
            if path == ACTORS_C and member == "CONTROL_HELD_TICKS":
                source.mutated(text(OBJECTS_C), DUPLICATE_ENUMERATOR, "")   # (still there, with the same value)
                code = source.mutated(code, DUPLICATE_ENUMERATOR, "")
            if path == COOP_C and member == "MAXIMUM_QUEUED_EVENTS":
                code = source.mutated(code, DUPLICATE_TYPES, "")
            types.append(f"/* {path}: enum with {member} */\n" + code)
    for path, names in MACROS:
        types += [source.macro_in(text(path), name, path) for name in names]
    types.append("typedef word message_header;")
    for path, names in STRUCTURES:
        for name in names:
            types += taken(name, lambda: f"/* {path} */\n" + source.structure_in(text(path), name, path))
    for path, names in INLINES:
        types += [source.inline_in(text(path), name, path) for name in names]
    globals_ = []
    for path, name in REGIONS:
        globals_ += taken(name.replace(" ", "_"), lambda: f"/* {path} */\n" + region_of(tree, path, name))
    globals_.append(source.block_in(text(DELETED_PROCS_C), "object_deleted_proc object_deleted_procs[", DELETED_PROCS_C) + ";")
    globals_.append("#define CLIENT_OBJECT_TABLES(X) " + " ".join(f"X({name})" for name in CLIENT_OBJECT_TABLES))
    for path, names in FUNCTIONS:
        for name in names:
            found = taken(name, lambda: source.function_in(text(path), name, path, which=WHICH.get((path, name))))
            if not found:
                continue
            code = found[0]
            for before, after in patches.pop(name, []):
                code = source.mutated(code, before, after)
            prototypes.append(code[:code.index("{")].rstrip() + ";")
            bodies.append(f"/* {path} */\n#line 1 \"{name}\"\n{code}")
    assert not patches, f"RELEASED names a function that is not extracted: {sorted(patches)}"
    # a tree that lacks something the harness names is an earlier version's: none of the fixes since is in it
    build = "BUILD_EARLIER" if absent else "BUILD_RELEASED" if released else "BUILD_CURRENT"
    types[:0] = [f"#define PEER_BUILD {build}", *(f"#define ABSENT_{name} 1" for name in absent)]
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "real_types.inc").write_text("\n\n".join(types) + "\n")
    (directory / "real_globals.inc").write_text("\n\n".join(globals_) + "\n")
    (directory / "real_prototypes.inc").write_text("\n".join(prototypes) + "\n")
    (directory / "real_functions.inc").write_text("\n\n".join(bodies) + "\n")
    return absent


def build_peer(directory, released=False, tree=ROOT):
    """One machine's library: from this tree, as it was before the fixes (`released`), or from another version's tree."""
    name = "tree" if tree != ROOT else "released" if released else "current"
    library = directory / f"{name}.lib"
    code = directory / name
    generate(code, released, tree)
    cc.build([HERE / "peer.c"], output=library, product="shared", includes=[code], relaxed=RELAXED,
             options=["-O1", "-g", "-fvisibility=hidden"])
    return library


def build_driver(directory):
    return cc.build([HERE / "driver.c"], output=directory / "netpair", options=["-O1", "-g"],
                    libs=[] if sys.platform == "darwin" else ["dl"])


ROLES = ("host", "client")


def run(directory, driver, host, client, arguments=()):
    """Run the driver on two peer libraries; each machine gets a copy, so the loader gives each its own statics."""
    copies = [directory / f"{driver.name}-{role}.lib" for role in ROLES]
    for peer, copy in zip((host, client), copies):
        shutil.copyfile(peer, copy)
    return subprocess.run([str(driver), *map(str, copies), *arguments], stdout=subprocess.PIPE, text=True,
                          timeout=PROBE_RUN_SECONDS)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--released", action="append", default=[], choices=ROLES,
                        help="build this machine as it was before the fixes")
    for role in ROLES:
        parser.add_argument(f"--{role}-tree", type=Path, metavar="DIRECTORY",
                            help=f"take the {role}'s code from this source tree (an older release's, by git archive)")
        parser.add_argument(f"--{role}-library", type=Path, metavar="FILE",
                            help=f"use this library, one --keep saved, as the {role}")
    parser.add_argument("--keep", type=Path, metavar="DIRECTORY", help="save the two peer libraries here")
    parser.add_argument("--only", action="append", default=[], metavar="SCENARIO")
    parser.add_argument("--verbose", action="store_true")
    options = parser.parse_args()
    trees = {role: getattr(options, f"{role}_tree") for role in ROLES}
    libraries = {role: getattr(options, f"{role}_library") for role in ROLES}
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder)
        driver = build_driver(directory)
        peers = [libraries[role] or build_peer(directory / role, role in options.released, trees[role] or ROOT)
                 for role in ROLES]
        if options.keep:
            options.keep.mkdir(parents=True, exist_ok=True)
            for role, peer in zip(ROLES, peers):
                shutil.copyfile(peer, options.keep / f"{role}.lib")
        arguments = [*(["--verbose"] if options.verbose else []), *options.only]
        result = run(directory, driver, *peers, arguments)
    print(result.stdout, end="")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
