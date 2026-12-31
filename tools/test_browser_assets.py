"""tools/browser_assets.py draws the committed menu art, and a drawing that fails leaves that art alone."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import browser_assets  # noqa: E402

GENERATORS = {
    "browser": (lambda output: browser_assets.generate(output, browser_assets.ART / "icons"), browser_assets.ART, "*.png"),
    "chips": (browser_assets.generate_chips, browser_assets.CHIP_ART, "chip_*.png"),
    "lobby": (browser_assets.generate_lobby, browser_assets.LOBBY_ART, "*.png"),
}


def write_document(output, name, width, height, document, scale=browser_assets.SCALE):
    # Stands in for rsvg-convert, which the job hosts do not all have.
    (output / f"{name}.png").write_text(document)


@pytest.mark.parametrize("name", GENERATORS)
def test_generators_draw_exactly_the_committed_pictures(name, tmp_path, monkeypatch):
    generate, committed, pattern = GENERATORS[name]
    monkeypatch.setattr(browser_assets, "render", write_document)
    first = sorted(committed.glob(pattern))[0].name
    (tmp_path / first).write_text("old")
    (tmp_path / "chip_stale.png").write_text("no longer drawn")
    (tmp_path / "README.md").write_text("not a picture")
    generate(tmp_path)
    assert {p.name for p in tmp_path.glob("*.png")} == {p.name for p in committed.glob(pattern)}
    assert (tmp_path / first).read_text().startswith("<svg")
    assert (tmp_path / "README.md").exists()


@pytest.mark.parametrize("name", GENERATORS)
def test_a_failed_drawing_leaves_the_pictures_alone(name, tmp_path, monkeypatch):
    generate, committed, pattern = GENERATORS[name]
    names = {p.name for p in committed.glob(pattern)}
    for picture in names:
        (tmp_path / picture).write_text("committed")
    drawn = []

    def fail_on_the_last(output, picture, *args, **kwargs):
        write_document(output, picture, *args, **kwargs)
        drawn.append(picture)
        if len(drawn) == len(names):
            raise RuntimeError("the drawing failed")

    monkeypatch.setattr(browser_assets, "render", fail_on_the_last)
    with pytest.raises(RuntimeError):
        generate(tmp_path)
    assert {p.name: p.read_text() for p in tmp_path.iterdir()} == dict.fromkeys(names, "committed")
