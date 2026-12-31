"""How long a test waits for a probe program it started.

A probe waits on its own threads with port/ios/tests/test_wait.h (a wall-clock cap of TEST_WAIT_CAP_SECONDS, 120 s);
the process that runs it gets a minute longer, so on a hang the probe reaches its own cap first, says which wait
failed and cleans up its children, and the wrapper never kills it mid-report (tools/test_probe_waits.py checks the
order). A probe that is an app starts its own cap only once UIKit is up, so its wrapper also allows for the start. A
loaded job host starves a program for far longer than an idle machine needs, so a short number here is a flake.
tools/test_probe_waits.py refuses a literal short timeout in a wrapper that runs a probe, and a wrapper of a UIKit app
that leaves out the start."""

import time

WRAPPER_MARGIN_SECONDS = 60   # how much longer the wrapper waits than a probe's own cap
PROBE_RUN_SECONDS = 120 + WRAPPER_MARGIN_SECONDS   # test_wait.h's TEST_WAIT_CAP_SECONDS plus the margin
APP_START_SECONDS = 240   # UIKit's own start, before the probe's first line runs
APP_PROBE_RUN_SECONDS = PROBE_RUN_SECONDS + APP_START_SECONDS
OUTLIVES_THE_TEST_SECONDS = 3600   # the sleep of a child that a test stops: it must never end by itself


def wait_for(ready, what="the condition", seconds=PROBE_RUN_SECONDS):
    """wait until ready() is true and return what it returned; the cap is only for a hang"""
    end = time.monotonic() + seconds
    while not (result := ready()):
        assert time.monotonic() < end, f"{what} did not come within {seconds} seconds"
        time.sleep(0.05)
    return result
