"""GPU time per frame for an OpenGL port whose frames are bounded by its own swap timestamps (`glft.py`).

`metalperftrace` sees no CAMetalLayer for an OpenGL app, and the Metal translation layer under it issues many GPU passes
per game frame, so the per-present matching the Metal ports use does not apply. The method of the published Chupathingy
v0.8.1d rows is a short Instruments Metal System Trace pass beside the window: each frame, bounded by two swaps, costs the
union of the GPU intervals that overlap it (clipped to the frame). `gpu_per_frame` is that rule; running the trace pass and
putting its clock on the swap clock is the runner's job.
"""
from __future__ import annotations


def union_length(intervals: list[tuple[float, float]]) -> float:
    """Total length of the union of (start, end) intervals, in the intervals' unit."""
    total, end = 0.0, None
    for start, stop in sorted(intervals):
        if stop <= start:
            continue
        if end is None or start > end:
            total += stop - start
            end = stop
        elif stop > end:
            total += stop - end
            end = stop
    return total


def gpu_per_frame(swaps_s: list[float], gpu_intervals_s: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """(milliseconds, weight 1.0) per frame between consecutive swaps; the sample shape `results.gpu_metrics` takes.

    Both lists are in seconds on one clock. A frame with no overlapping GPU interval costs 0 and is kept: a GPU-idle frame is a
    real frame. Fewer than two swaps give no frames.
    """
    ordered = sorted(gpu_intervals_s)
    samples, first = [], 0
    for begin, finish in zip(swaps_s, swaps_s[1:]):
        if finish <= begin:
            continue
        while first < len(ordered) and ordered[first][1] <= begin:
            first += 1   # intervals that ended before this frame cannot overlap a later one (swaps ascend)
        clipped = []
        for start, stop in ordered[first:]:
            if start >= finish:
                break
            clipped.append((max(start, begin), min(stop, finish)))
        samples.append((union_length(clipped) * 1000.0, 1.0))
    return samples


def covers(samples: list[tuple[float, float]], span_s: float, minimum_s: float = 10.0) -> bool:
    """A pass long enough to publish: the swaps span at least `minimum_s` seconds (the pass is 14 s) and some frame cost GPU time.
    The span, not a frame count, so a 60 fps port is judged like a 240 fps one."""
    return span_s >= minimum_s and any(ms > 0 for ms, _ in samples)
