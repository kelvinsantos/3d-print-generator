"""End-to-end check: every generated part is a watertight, printable mesh.

Run: .venv/bin/python -m pytest -q   (or: .venv/bin/python tests/test_pipeline.py)
"""

import tempfile
from pathlib import Path

import trimesh

from clicker.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def _check(folder: Path, expected: set[str]) -> None:
    names = {p.name for p in folder.iterdir()}
    assert expected <= names, names
    for stl in folder.glob("*.stl"):
        m = trimesh.load(stl)
        assert m.is_watertight, stl
        assert m.bounds[0][2] > -0.01, f"{stl} is below the bed"


def test_square_inlay():
    with tempfile.TemporaryDirectory() as d:
        assert main(["make", str(EXAMPLES / "smiley.jpg"), "-o", d]) == 0
        _check(Path(d), {"base.stl", "keycap.stl", "keycap_color1_141414.stl", "keycap_multicolor.3mf", "preview.png"})


def test_silhouette_deboss():
    with tempfile.TemporaryDirectory() as d:
        assert main(["make", str(EXAMPLES / "heart.png"), "--shape", "silhouette",
                     "--mode", "deboss", "-o", d]) == 0
        _check(Path(d), {"base.stl", "keycap.stl", "preview.png"})


def test_tolerance_print():
    with tempfile.TemporaryDirectory() as d:
        assert main(["test-print", "-o", d]) == 0
        _check(Path(d), {"hole_test.stl", "stem_test.stl"})


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
