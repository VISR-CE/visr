"""Catch a camera frame looked at, kept, or sent: two-screen play runs the camera only to keep the outer display's scene."""
import re

from probekit import source as probe_source

HOST = "port/ios/host/host_duo_dual.m"


def words(text):
    return set(re.findall(r"\w+", probe_source.mask(text)))


def test_no_frame_is_looked_at():
    body = probe_source.body(HOST, "captureOutput")
    assert words(body) <= {"void", "output", "sample", "connection"}, words(body)


def test_nothing_that_keeps_or_sends_frames_is_used():
    used = words(probe_source.read(HOST))
    banned = re.compile(r"AVCapture(Photo|Movie|Audio|Metadata|File)\w*|AVAsset\w*|CMSampleBufferGet\w*|CVPixel\w*|"
                        r"VTCompress\w*|PHPhoto\w*|NSURLSession\w*|NSFileHandle|UIImage\w*|AVCaptureVideoPreviewLayer")
    assert sorted(word for word in used if banned.fullmatch(word)) == []
