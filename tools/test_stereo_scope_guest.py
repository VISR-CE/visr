"""Exercise the production guest reticle handoff to the live scope plane."""

import subprocess
import tempfile
from pathlib import Path

from harness import function, read
from probekit import cc


root = Path(__file__).resolve().parents[1]
guest = function(read("port/linux/src/d3d8_device.c"), "stereo_reticle_aimed")
with tempfile.TemporaryDirectory(prefix="visr-scope-guest-") as folder:
    temporary = Path(folder)
    (temporary / "stereo_reticle_aimed.inc").write_text(guest)
    binary = temporary / "scope-guest-probe"
    cc.build(["port/ios/tests/stereo_scope_guest_probe.c"], output=binary, apple=True, options=["-O2"],
             includes=[temporary], sanitize=True, cwd=root)
    subprocess.run([str(binary)], cwd=root, check=True)
