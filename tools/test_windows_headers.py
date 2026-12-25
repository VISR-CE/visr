"""The Windows build's list of renamed functions (port/windows/include/halo_windows_api_names.h).

Bug class: the platform layer gains a function that Windows has too, the list leaves it out, and the Windows build finds
it twice and does not link. No Mac or iOS build shows it. (main's file of this name has the checks of its other headers.)"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
# the platform layer's functions that only the Xbox SDK has: no Windows library the game links with defines them
XBOX_ONLY = re.compile(r"X[A-Z]|I?Direct(3D|Sound)|D3D|Bink|RAD|Dm[A-Z]|halo_linux_")
API_DEFINITION = re.compile(r"^[A-Za-z_][\w *]*\bWINAPI\s+(\w+)\([^;{]*\)\s*\{", re.M)


def unnamed_windows_functions(sources, names):
    """The Windows functions the sources define under Windows' own names: the linker finds each twice."""
    renamed = set(re.findall(r"^#define (\w+) halo_xbox_\1$", names, re.M))
    return sorted({name for text in sources for name in API_DEFINITION.findall(text)
                   if not XBOX_ONLY.match(name)} - renamed)


def test_a_windows_function_the_platform_layer_defines_has_another_name_there():
    names = (ROOT / "port/windows/include/halo_windows_api_names.h").read_text(encoding="utf-8")
    sources = [path.read_text(encoding="latin-1") for path in sorted((ROOT / "port/linux/src").glob("*.c"))]
    assert unnamed_windows_functions(sources, "").count("MoveFileA") == 1  # (the search finds them)
    assert unnamed_windows_functions(sources, names.replace("#define MoveFileExA halo_xbox_MoveFileExA\n", "")) == [
        "MoveFileExA"]
    assert not unnamed_windows_functions(sources, names), "add them to halo_windows_api_names.h"
