"""Command line: `python -m clicker make photo.png` / `python -m clicker test-print`."""

from __future__ import annotations

import argparse
import sys
from dataclasses import fields
from pathlib import Path

from . import parts, pipeline
from .dims import Settings


def _write(r: pipeline.Result, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, data in r.files.items():
        (out / name).write_bytes(data)
    print(f"Wrote {', '.join(sorted(r.files))} to {out}/")


def cmd_make(a: argparse.Namespace) -> int:
    s = Settings(**{f.name: getattr(a, f.name) for f in fields(Settings) if hasattr(a, f.name)})
    try:
        r = pipeline.generate(Path(a.image), s, a.colors, a.cap_color)
    except pipeline.ArtworkError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"Keycap {r.cap_size[0]:.1f} x {r.cap_size[1]:.1f} mm, mode={s.mode}, shape={s.shape}")
    _write(r, Path(a.out or Path("output") / Path(a.image).stem))
    return 0


def cmd_test(a: argparse.Namespace) -> int:
    r = pipeline.tolerance_test()
    print("Hole sizes (1..5 dots):     ", ", ".join(f"{v}" for v in parts.HOLE_SIZES))
    print("Stem clearance (1..5 dots): ", ", ".join(f"{v}" for v in parts.STEM_CLEARANCES))
    _write(r, Path(a.out or "output/tolerance-test"))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="clicker", description="Image -> 3D printable MX-switch keychain clicker")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = Settings()

    m = sub.add_parser("make", help="build base + keycap from an image")
    m.add_argument("image")
    m.add_argument("-o", "--out", help="output folder (default output/<image name>)")
    m.add_argument("--shape", choices=["square", "circle", "silhouette"], default=d.shape)
    m.add_argument("--size", type=float, default=d.size, help="cap width in mm (silhouette: art width)")
    m.add_argument("--mode", choices=["color", "deboss"], default=d.mode,
                   help="color = one flush part per image color; deboss = one color, engraved")
    m.add_argument("--colors", type=int, default=0, help="number of colors (default: automatic)")
    m.add_argument("--cap-color", dest="cap_color", help="hex color to use for the keycap body (default: automatic)")
    m.add_argument("--art-depth", dest="art_depth", type=float, default=d.art_depth)
    m.add_argument("--border", type=float, default=d.border, help="silhouette rim width (mm)")
    m.add_argument("--min-feature", dest="min_feature", type=float, default=d.min_feature)
    m.add_argument("--hole", type=float, default=d.hole, help="base switch hole (from hole test)")
    m.add_argument("--stem-clearance", dest="stem_clearance", type=float, default=d.stem_clearance,
                   help="keycap cross slot clearance (from stem test)")
    m.add_argument("--no-keyring", dest="keyring", action="store_false")
    m.add_argument("--no-low-profile", dest="low_profile", action="store_false",
                   help="taller closed-bottom base that fits an unmodified switch "
                        "(default is low profile: clip the switch pins flush before assembly)")
    m.add_argument("--keyring-pos", dest="keyring_pos", choices=["top", "bottom", "left", "right"], default=d.keyring_pos)
    m.add_argument("--base-shape", dest="base_shape", choices=["cup", "square"], default=d.base_shape,
                   help="cup = hollow base in the keycap's shape, cap nests inside; square = compact")
    m.set_defaults(func=cmd_make)

    t = sub.add_parser("test-print", help="tolerance test pieces for hole size and stem fit")
    t.add_argument("-o", "--out")
    t.set_defaults(func=cmd_test)

    a = p.parse_args(argv)
    return a.func(a)
