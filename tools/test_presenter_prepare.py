"""A presenter's pipelines are built before a frame needs them, by one state machine.

Bug class: a pipeline whose formats are only known in a frame, built by that frame. The stereo presenter and the
theater screen draw into the Compositor's drawables and built their shaders and pipelines at the first present: in
the first frames of play, or in the middle of it when the player enters VR there. Each also carried its own copy of
the build-on-a-worker state. Now `port/ios/host/presenter_prepare.h` holds the one state machine, the launch builds
both for the formats the app asks the layer for (`host_theater_warm`, `host_theater_layer_formats`), and a space's
opening builds for its layer's own before the layer renderer is there for a frame to use.
"""
import unittest
from pathlib import Path

from c_probe import run_probe
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "port/ios/host"
BACKEND = "port/ios/host/gpu_metal.m"


def presenters():
    """Every file outside the backend that asks Metal's compiler through the ledger's wrappers
    (metal_compile_calls.h): found by the scan that tools/test_metal_compile_calls.py keeps the wrappers by, so a
    new one is held to the presenters' rules without being listed here."""
    import test_metal_compile_calls as calls
    found = {}
    for name, text in calls.sources():
        if name in (BACKEND, calls.CALLS):
            continue
        asked = [called for called in probe_source.called_names(calls.strip_comments(text)) if called in calls.WRAPPERS]
        if asked:
            found[name] = len(asked)
    return found
HEADER = HOST / "presenter_prepare.h"


class PresenterPrepareTests(unittest.TestCase):
    def test_steps_and_formats(self):
        run_probe(self, ["port/ios/tests/presenter_prepare_probe.c"])

    def test_every_file_that_compiles_outside_the_backend_builds_in_its_presenters_build_alone(self):
        """the class: a compile outside the backend that a present, or anything else in play, could wait on. Each
        such file has one function that asks the compiler, nothing in the file calls it (it is the presenter's
        `build`, which only presenter_prepare.h runs, under the building mark), and its presents ask
        presenter_prepare_ready"""
        import test_metal_compile_calls as calls
        found = presenters()
        self.assertGreaterEqual(len(found), 2, found)
        for name, asked in found.items():
            text = calls.strip_comments(probe_source.read(ROOT / name))
            # (bodies by their place in the text: a name can be defined more than once, in #if variants)
            bodies = [(item[0], text[item[2]:item[3]]) for item in probe_source.definitions(text, name)]
            builders = {}
            for function, body in bodies:
                count = sum(called in calls.WRAPPERS for called in probe_source.called_names(body))
                if count:
                    builders[function] = count
            self.assertEqual(len(builders), 1, (name, builders, "one build function asks Metal's compiler"))
            builder, count = next(iter(builders.items()))
            self.assertEqual(count, asked, (name, "a wrapper call outside every function"))
            callers = [function for function, body in bodies if builder in probe_source.called_names(body)]
            self.assertEqual(callers, [], (name, f"{builder} is run by presenter_prepare.h alone"))
            self.assertIn("presenter_prepare_ready", probe_source.called_names(text), name)
            self.assertIn("presenter_prepare_warm", probe_source.called_names(text), name)

    def test_each_presenter_uses_the_one_state_machine(self):
        for name in presenters():
            path = ROOT / name
            # a present goes through the shared state machine, and only it reaches the build
            probe_source.assert_reaches(path, "prepare_ready", "presenter_prepare_ready", depth=1)
            # (and nothing in it builds by itself: no worker of its own)
            self.assertFalse(probe_source.reach_contains(path, "prepare_ready", "dispatch_async", depth=1), name)
        # every build, on a worker or not, runs under the building mark, and a present checks the mark before it
        # reads a pipeline, since a build writes what that reads
        for caller in ("presenter_prepare_start", "presenter_prepare_ready"):
            probe_source.assert_reaches(HEADER, caller, "atomic_exchange", depth=1)
            probe_source.assert_reaches(HEADER, caller, "presenter_prepare_build_marked", depth=1)
        ready = probe_source.body(HEADER, "presenter_prepare_ready")
        self.assertTrue(probe_source.calls_in_order(ready, "atomic_load", "presenter_prepare_step"))
        self.assertEqual(probe_source.called_names(ready).count("build"), 0, "a present builds only under the mark")

    def test_the_launch_builds_both_presenters_for_the_layers_formats(self):
        probe_source.assert_reaches(HOST / "host_theater.m", "host_theater_warm", "PRESENTER_BUILD_FOR_LAUNCH", depth=1)
        probe_source.assert_reaches(HOST / "host_theater.m", "host_theater_warm", "presenter_prepare_warm", depth=2)
        probe_source.assert_reaches(HOST / "host_theater.m", "host_theater_warm", "host_stereo_warm", depth=2)
        probe_source.assert_reaches(HOST / "host_stereo.m", "host_stereo_warm", "presenter_prepare_warm", depth=1)
        # the launch's build is always a worker's, at a lower priority than a waiting present's, and is the launch's
        # in the compile ledger whenever it ends
        probe_source.assert_reaches(HEADER, "presenter_prepare_warm", "presenter_prepare_start", depth=1)
        probe_source.assert_reaches(HEADER, "presenter_prepare_start", "QOS_CLASS_USER_INITIATED", depth=1)
        probe_source.assert_reaches(HEADER, "presenter_prepare_build_marked", "metal_compile_launch_work", depth=1)
        probe_source.assert_reaches(HOST / "gpu_metal.m", "metal_compile_note", "METAL_LEDGER_LAUNCH", depth=1)
        # the formats are the app's, asked of the layer and built for at launch from the same two constants
        probe_source.assert_reaches(HOST / "host_theater.m", "host_theater_layer_formats", "PRESENTER_COLOR_FORMAT", depth=1)
        probe_source.assert_reaches(HEADER, "presenter_formats_at_launch", "PRESENTER_COLOR_FORMAT", depth=1)
        self.assertTrue(probe_source.calls_in_order(probe_source.read(HOST / "Theater.swift"),
                                                    "host_theater_layer_formats", "MTLPixelFormat", "contains"))

    def test_a_space_opening_builds_for_its_layers_formats_before_a_frame_can_present(self):
        attach = probe_source.body(HOST / "host_theater.m", "host_theater_attach")
        # (enter_ornament_shown is the first call after the layer renderer is set: no frame presents without the
        # renderer, so the build starts before it is there)
        self.assertTrue(probe_source.calls_in_order(attach, "cp_layer_renderer_configuration_get_color_format",
                                                    "presenter_formats_keep", "presenters_warm", "enter_ornament_shown"))


if __name__ == "__main__":
    unittest.main()
