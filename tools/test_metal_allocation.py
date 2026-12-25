"""A Metal buffer the device has no memory for is asked for again after a wait and never used as a buffer
(port/ios/host/metal_allocation.h, with an allocator that fails on demand).

The class: `newBufferWithLength:` returning nil and the result used anyway. A nil buffer's `contents` is NULL and its
`length` 0, so `gpu_metal_buffer_write` copied through address 0 when it renamed a buffer in use."""
import unittest

from c_probe import run_probe
from probekit import source

BACKEND = "port/ios/host/gpu_metal.m"


class MetalAllocationTests(unittest.TestCase):
    def test_a_failed_allocation_is_retried_and_never_used(self):
        run_probe(self, ["port/ios/tests/metal_allocation_probe.c"], sanitize=True)

    def test_the_buffer_write_takes_its_storage_from_the_patient_allocator(self):
        write = source.body(BACKEND, "gpu_metal_buffer_write")
        self.assertTrue(source.calls_in_order(write, "shared_buffer(", "metal_write_plan(", "memcpy(renamed.contents",
                                              "buffer_wait_unused("),
                        "the rename asks shared_buffer, and copies into it only when the plan says it was made")
        self.assertTrue(source.calls_in_order(source.body(BACKEND, "shared_buffer"), "metal_allocate_patiently("))
        self.assertTrue(source.calls_in_order(source.body(BACKEND, "buffer_wait_unused"), "commit(NO)", "busy(",
                                              "waitUntilCompleted"),
                        "a write that cannot rename waits for the commands that read the buffer")

    def test_a_transient_chunk_is_filed_only_with_its_buffer(self):
        """A chunk record filed with a nil buffer was skipped on every later frame, and enough of them ended in a
        crash that blamed the frame's size."""
        room = source.body(BACKEND, "transient_room")
        self.assertTrue(source.calls_in_order(room, "metal_chunk_length(", "shared_buffer(", "if (!made)", "host_crash(",
                                              "[MetalBuffer new]", "[buffers add:record]"),
                        "the chunk's buffer is made, and checked, before its record is filed")

    def test_a_scaler_without_its_output_is_not_kept(self):
        """MetalFX's scaler was kept when its output texture could not be made; it matched every later frame, so
        the texture was never asked for again and each frame was scaled into nil."""
        upscale = source.body(BACKEND, "upscale_into")
        self.assertTrue(source.calls_in_order(upscale, "upscaled = [device newTextureWithDescriptor:output]",
                                              "if (!upscaled)", "upscaler = nil", "return back_buffer",
                                              "scene_scaler_encode("),
                        "a nil output drops the scaler and the frame falls back before anything is encoded")

    def test_a_commit_without_a_command_buffer_still_pays_what_its_handler_owes(self):
        """The class: something the completion handler does that a commit with no handler leaves undone. A nil
        command buffer never returned its frame slot, so the third such frame waited in `frame_begin` forever."""
        commit = source.body(BACKEND, "commit")
        self.assertTrue(source.calls_in_order(commit, "[committed commit]", "if (!committed)", "commit_nothing(",
                                              "last_committed = committed"))
        nothing = source.body(BACKEND, "commit_nothing")
        self.assertTrue(source.calls_in_order(nothing, "[last_committed waitUntilCompleted]",
                                              "host_perf_hooks_gpu_complete(perf_frame", "visibility_answers[",
                                              "visibility_ring_release(", "completed_serial",
                                              "dispatch_semaphore_signal(frame_slots)", "return last_committed"),
                        "after the earlier buffers: the answers, the ring, the serial and the frame's slot")
        # everything the handler signals, releases or reports, the stand-in does too (the pacer's report is made
        # by `frame_gpu_count` for the handler)
        handler = commit[commit.index("addCompletedHandler"):commit.index("[committed commit]")]
        handler += source.body(BACKEND, "frame_gpu_count")
        for owed in ("visibility_ring_release(", "dispatch_semaphore_signal(frame_slots)",
                     "atomic_compare_exchange_weak(&completed_serial", "host_perf_hooks_gpu_complete(perf_frame",
                     "frame_pacer_gpu_take(", "frame_pacer_frame_finished("):
            self.assertTrue(source.calls_in_order(handler, owed) and source.calls_in_order(nothing, owed), owed)
        self.assertTrue(source.calls_in_order(commit, "commit_nothing(", "frame_end, perf_frame, gpu_frame",
                                              "gpu_frame_waited)"))

    def test_every_frame_ending_commit_retires_the_constants_snapshot(self):
        """The class: `commit(YES)` moves to the next frame slot, and the constants' snapshot is valid only for the
        frame number it was made in. A function that ends a frame without counting it (an output change in the
        middle of a frame) has to retire the snapshot itself, or draws bind the last slot's memory."""
        text = source.read(BACKEND)
        ending = []
        for name, start, _, end in source.definitions(text, BACKEND):
            if name == "commit":
                continue
            definition = text[start:end]
            if not source.calls_in_order(definition, "commit(YES)"):
                continue
            ending.append(name)
            self.assertTrue(source.calls_in_order(definition, "commit(YES)", "frames++")
                            or source.calls_in_order(definition, "commit(YES)", "snapshot.valid = NO"),
                            f"{name} ends a frame and neither counts it nor retires the snapshot")
        self.assertIn("output_change", ending)
        self.assertIn("present_frame", ending)

    def test_the_output_layer_changes_on_the_main_thread(self):
        """`layer` is read on the main thread (the HDR headroom poll, `hdr_layer_configure`); a store from the
        drawing thread could release the old layer under one of those reads."""
        change = source.body(BACKEND, "output_change")
        self.assertTrue(source.calls_in_order(change, "host_main_sync(^{", "layer=(__bridge CAMetalLayer *)new_layer",
                                              "layer.device=device"))
        before = change[:change.index("host_main_sync(^{")]
        self.assertFalse(source.calls_in_order(before, "layer=(__bridge CAMetalLayer *)new_layer"))


if __name__ == "__main__":
    unittest.main()
