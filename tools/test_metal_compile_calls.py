"""Every request the app makes of Metal's compiler goes through the compile ledger.

The bug class: a library, function specialization or pipeline made while a level is on screen (a frame that
waits, or a draw that is skipped) by code nobody counted, so "no compiles in play" was checked against a
count that left it out. port/ios/host/metal_compile_calls.h holds the only calls that reach the compiler and
enters each in the ledger (metal_compile_ledger.h); a call anywhere else in port/ios fails here until it goes
through them, or is listed below with why the frame path never reaches it.
"""
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import source as probe_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
APPLE = ROOT / "port/ios"
CALLS = "port/ios/host/metal_compile_calls.h"

# what asks Metal's compiler or driver for something: libraries (from source or precompiled), specializations,
# pipelines and binary archives; [library newFunctionWithName:] alone compiles nothing
REQUESTS = re.compile(
    r"newLibraryWithSource\s*:|newLibraryWithStitchedDescriptor\s*:|"
    r"newRenderPipelineStateWith\w*\s*:|newComputePipelineStateWith\w*\s*:|"
    r"newFunctionWithName\s*:[^;]*?constantValues\s*:|newFunctionWithDescriptor\s*:|"
    r"newLibraryWith(?:URL|Data|File)\s*:|newDefaultLibrary\w*|newDynamicLibrary\w*\s*:|"
    r"newBinaryArchiveWithDescriptor\s*:|add(?:Render|Compute|Tile|Mesh)PipelineFunctionsWithDescriptor\s*:", re.S)

# file -> (requests, why they are outside the ledger)
OUTSIDE = {
    "port/ios/host/texture_refine.m": (
        2, "the texture upscaler's refine kernels, made once on its worker when a generator is created; the "
           "upscaler does not run during gameplay (host_texture_upscale.m), and the file is also built into "
           "tools that have no backend"),
    "port/ios/host/gpu_metal.m": (
        3, "the pipeline archive: two newBinaryArchiveWithDescriptor calls open or start the archive file once at "
           "the backend's start (archive_open), and addRenderPipelineFunctionsWithDescriptor stores a "
           "pipeline just built by metal_compile_render_pipeline, whose request the ledger already holds"),
}

WRAPPERS = {
    "metal_compile_library": "newLibraryWithSource",
    "metal_compile_function": "constantValues",
    "metal_compile_render_pipeline": "newRenderPipelineStateWithDescriptor",
    "metal_compile_render_pipeline_archived": "MTLPipelineOptionFailOnBinaryArchiveMiss",
    "metal_compile_compute_pipeline": "newComputePipelineStateWithFunction",
    "metal_compile_library_file": "newLibraryWithURL",
}


def sources():
    for path in sorted(APPLE.rglob("*")):
        if path.suffix in (".m", ".mm", ".h") and "tests" not in path.relative_to(APPLE).parts:
            yield path.relative_to(ROOT).as_posix(), path.read_text(errors="replace")


def strip_comments(text):
    return re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)


def requests_outside():
    found = {}
    for name, text in sources():
        count = len(REQUESTS.findall(strip_comments(text)))
        if count and name != CALLS:
            found[name] = count
    return found


def test_every_compile_request_goes_through_the_ledger():
    found = requests_outside()
    unlisted = {name: count for name, count in found.items() if name not in OUTSIDE}
    assert not unlisted, (unlisted, f"call {CALLS}'s wrappers, which enter the request in the compile ledger")
    for name, (count, _why) in OUTSIDE.items():
        assert found.get(name) == count, (name, found.get(name), "a new request here needs the ledger or a reason")


def test_each_wrapper_makes_its_request_and_enters_it():
    text = strip_comments((ROOT / CALLS).read_text())
    for wrapper, request in WRAPPERS.items():
        body = probe_source.function(CALLS, wrapper)
        assert request in body, (wrapper, request)
        assert "metal_compile_note" in probe_source.called_names(body), (wrapper, "does not enter its request in the ledger")
    assert len(REQUESTS.findall(text)) == len(WRAPPERS), "a request in the header outside the listed wrappers"


def test_the_scan_sees_a_request():
    """the pattern finds each kind of request, in the forms the code base writes them"""
    samples = [
        "[device newLibraryWithSource:text options:nil error:&error]",
        "[device newRenderPipelineStateWithDescriptor:descriptor error:&error]",
        "[device newRenderPipelineStateWithDescriptor:descriptor\n\toptions:0 reflection:nil error:nil]",
        "[device newComputePipelineStateWithFunction:function error:&error]",
        "[library newFunctionWithName:@\"vertex_main\"\n\tconstantValues:values error:&error]",
        "[device newRenderPipelineStateWithTileDescriptor:tile options:0 reflection:nil error:nil]",
        "[post.smaa newFunctionWithName:names[which] constantValues:values error:&error]",
        "[device newLibraryWithURL:url error:&error]",
        "[device newLibraryWithData:data error:&error]",
        "[device newDefaultLibrary]",
        "[device newDefaultLibraryWithBundle:bundle error:&error]",
        "[device newDynamicLibrary:library error:&error]",
        "[device newBinaryArchiveWithDescriptor:descriptor error:&error]",
        "[archive addRenderPipelineFunctionsWithDescriptor:descriptor error:nil]",
    ]
    for sample in samples:
        assert REQUESTS.search(sample), sample
    assert not REQUESTS.search('[library newFunctionWithName:@"fragment_main"]')
    assert not REQUESTS.search('a = [library newFunctionWithName:@"a"]; b = [values constantValues:c];')


def test_the_backend_reports_play_time_requests():
    """the ledger's phases are driven by the warm-up, the loading screen and the frame context, and counted at each
    frame's end"""
    metal = "port/ios/host/gpu_metal.m"
    for function, call in (("gpu_metal_warm_begin", "metal_ledger_warming"), ("gpu_metal_warm_end", "metal_ledger_warming"),
                           ("warm_formats_check", "metal_ledger_rebuilding"),
                           ("gpu_metal_compile_progress", "metal_ledger_screen"),
                           ("gpu_metal_frame_context", "metal_ledger_context"), ("async_frame_end", "metal_ledger_frame"),
                           ("metal_compile_note", "metal_ledger_note")):
        probe_source.assert_reaches(metal, function, call, depth=1)


def test_a_warm_up_asks_for_no_pipeline_that_is_already_built():
    """the class: a warm-up compiling what an earlier one built. The launch warms the shared lists and every map's
    warm-up reads them again, so a listed pipeline is looked up in the table of built ones before a compile is
    asked for, on the path that waits (gpu_metal_warm_end) and on the workers' (warm_end_background); the table
    is not emptied between warm-ups"""
    backend = ROOT / "port/ios/host/gpu_metal.m"
    waiting = probe_source.body(backend, "gpu_metal_warm_end")
    assert probe_source.calls_in_order(waiting, "metal_compile_lookup", "pipeline_make")
    workers = probe_source.body(backend, "warm_end_background")
    assert probe_source.calls_in_order(workers, "metal_compile_claim", "pipeline_request")
    for name in ("gpu_metal_warm_begin", "gpu_metal_warm_end", "warm_end_background"):
        called = probe_source.called_names(probe_source.body(backend, name))
        assert "metal_compile_table_initialize" not in called, name
