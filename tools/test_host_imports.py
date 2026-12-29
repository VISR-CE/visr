"""Catch a host function the guest header declares and the import list lacks: every file compiles, and the guest's link fails."""
from pathlib import Path
import re

from probekit import source as probe_source

RUNTIME = Path(__file__).resolve().parents[1] / "port/runtime"


def test_every_declared_host_function_is_imported():
    header = probe_source.mask(probe_source.read(RUNTIME / "guest/runtime/guest_host.h"))
    declared = {name for name in re.findall(r"\w+", header) if name.startswith("host_")}
    functions = {name for name in declared if re.search(rf"\b{name}\s*\(", header)}
    listed = set((RUNTIME / "host_imports.list").read_text().split())
    assert functions - listed == set()
