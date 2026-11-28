"""Exercise Apple's real SF Symbol rasterizer without launching an app."""
from pathlib import Path
import subprocess
import tempfile
from probekit import cc
ROOT = Path(__file__).resolve().parents[1]
def test_native_glyph_coverage(tmp_path):
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    source = ROOT / 'port/ios/host/host_controller_glyphs.m'
    binary = tmp_path / 'glyph-raster'
    cc.build([source, ROOT / 'port/ios/tests/controller_glyph_raster_probe.m'], output=binary, apple=True,
             defines=['HALO_NATIVE_MAC=1'],
             options=['-fobjc-arc', '-iquote', str(ROOT / 'port/linux/include'), '-framework', 'AppKit',
                      '-framework', 'Foundation', '-framework', 'GameController'], host_stubs=True)
    subprocess.run([str(binary)], check=True)
if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as directory:
        test_native_glyph_coverage(Path(directory))
