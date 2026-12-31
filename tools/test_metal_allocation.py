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


if __name__ == "__main__":
    unittest.main()
