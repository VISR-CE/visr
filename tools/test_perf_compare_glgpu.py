import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "perf_compare"))

from glgpu import covers, gpu_per_frame, union_length  # noqa: E402
from results import gpu_metrics  # noqa: E402


def test_union_counts_overlap_once():
    assert round(union_length([(0.0, 0.004), (0.002, 0.006), (0.010, 0.011)]), 9) == 0.007


def test_each_frame_costs_the_union_of_gpu_work_inside_it():
    swaps = [0.0, 0.010, 0.020, 0.030]
    gpu = [(0.001, 0.003), (0.002, 0.004), (0.012, 0.013), (0.018, 0.025)]   # the last one crosses a swap
    ms = [round(m, 3) for m, _ in gpu_per_frame(swaps, gpu)]
    assert ms == [3.0, 3.0, 5.0]   # 1-4 ms union; 12-13 ms plus 18-20 ms; 20-25 ms


def test_an_idle_frame_is_kept_and_too_few_swaps_give_no_frames():
    assert gpu_per_frame([0.0, 0.01], []) == [(0.0, 1.0)]
    assert gpu_per_frame([0.0], [(0.0, 1.0)]) == []


def test_feeds_the_same_percentiles_as_the_metal_ports():
    swaps = [i * 0.01 for i in range(101)]
    gpu = [(i * 0.01, i * 0.01 + 0.002) for i in range(100)]
    assert round(gpu_metrics(gpu_per_frame(swaps, gpu))["gpu_p50_ms"], 3) == 2.0


def test_a_short_or_empty_pass_is_not_publishable():
    assert not covers([(0.0, 1.0)] * 2000, 14.0)
    assert not covers([(2.0, 1.0)] * 10, 3.0)
    assert covers([(2.0, 1.0)] * 840, 14.0)  # a 60 fps port's pass
