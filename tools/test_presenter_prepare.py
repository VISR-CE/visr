"""A presenter's pipelines are built before a frame needs them, by one state machine.

Bug class: a pipeline whose formats are only known in a frame, built by that frame. The stereo presenter and the
theater screen draw into the Compositor's drawables and built their shaders and pipelines at the first present: in
the first frames of play, or in the middle of it when the player enters VR there. Each also carried its own copy of
the build-on-a-worker state. Now `port/ios/host/presenter_prepare.h` holds the one state machine, the launch builds
both for the formats the last drawables had (`host_theater_warm`), and a space's opening builds for its layer's
before the layer renderer is there for a frame to use.
"""
import re
import unittest
from pathlib import Path

from c_probe import run_probe
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "port/ios/host"
PRESENTERS = ("host_stereo.m", "host_theater.m")


def code(name: str) -> str:
    """A host source with its comments blanked."""
    return probe_source.mask(probe_source.read(HOST / name), strings=False)


def body(source: str, name: str) -> str:
    return probe_source.body_in(source, name)


class PresenterPrepareTests(unittest.TestCase):
    def test_steps_and_formats(self):
        run_probe(self, ["port/ios/tests/presenter_prepare_probe.c"])

    def test_each_presenter_uses_the_one_state_machine(self):
        for name in PRESENTERS:
            source = code(name)
            self.assertIn('#include "presenter_prepare.h"', source, name)
            self.assertEqual(source.count(".build = prepare,"), 1, name)
            self.assertIn("presenter_prepare_ready(&presenter,", body(source, "prepare_ready"), name)
            # no second copy of the state, and no build that goes around it: `prepare` is called by name nowhere
            for own in ("_Atomic", "dispatch_get_global_queue", "prepare_failed", "prepare_building"):
                self.assertNotIn(own, body(source, "prepare_ready"), (name, own))
            self.assertNotRegex(source, r"\bprepare_(?:building|failed)\b", name)
            self.assertEqual(re.findall(r"(?<![\w.])prepare\(", source), ["prepare("], name)

    def test_every_present_checks_the_worker_before_it_reads_a_pipeline(self):
        """The helper asks whether a worker is building before it asks whether the pipelines exist, since the worker
        writes what that reads."""
        ready = body(code("presenter_prepare.h"), "presenter_prepare_ready")
        self.assertLess(ready.index("atomic_load(&presenter->state.building)"), ready.index("presenter->built("))

    def test_the_launch_builds_both_presenters(self):
        metal = code("gpu_metal.m")
        warm, start = metal.index("host_theater_warm(device);"), metal.index("host_theater_start(")
        self.assertLess(warm, start, "the build starts before the space can open")
        theater = code("host_theater.m")
        self.assertIn("presenter_formats_at_launch()", body(theater, "host_theater_warm"))
        both = body(theater, "presenters_warm")
        self.assertIn("prepare_ready(warm_device,", both)
        self.assertIn("host_stereo_warm(warm_device,", both)
        self.assertIn("prepare_ready(device, color, depth)", body(code("host_stereo.m"), "host_stereo_warm"))

    def test_a_space_opening_builds_for_its_layers_formats_before_a_frame_can_present(self):
        attach = body(code("host_theater.m"), "host_theater_attach")
        for call in ("cp_layer_renderer_configuration_get_color_format(", "cp_layer_renderer_configuration_get_depth_format(",
                     "presenter_formats_keep(&warm_formats,"):
            self.assertIn(call, attach)
        self.assertLess(attach.index("presenters_warm(color, depth)"), attach.index("layer_renderer = "),
                        "no frame presents without the layer renderer, so the build starts before it is set")


if __name__ == "__main__":
    unittest.main()
