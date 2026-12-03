"""Image in, printable files out (in memory). Shared by the CLI and the web app."""

from __future__ import annotations

import io
import zipfile
import math
from dataclasses import dataclass, field, replace
from typing import BinaryIO, Union
from pathlib import Path

from manifold3d import CrossSection

from . import export, image, parts
from .dims import Settings, SwitchDims

ImageSource = Union[str, Path, BinaryIO]


class ArtworkError(ValueError):
    """The image could not be turned into usable artwork (message is user-facing)."""


@dataclass
class Result:
    files: dict[str, bytes] = field(default_factory=dict)  # name -> file bytes
    parts: list[dict] = field(default_factory=list)        # keycap parts with display colors
    cap_size: tuple[float, float] = (0.0, 0.0)
    base_height: float = 0.0
    plate_top: float = 0.0
    size: float = 0.0
    cap_height: float = 0.0

    def zip(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in self.files.items():
                z.writestr(name, data)
        return buf.getvalue()


@dataclass
class Region:
    swatch: image.Swatch
    section: object  # CrossSection in mm


@dataclass
class Artwork:
    outline: object              # CrossSection of the keycap top
    cap: image.Swatch            # keycap body color
    regions: list[Region]        # inlaid color areas, darkest first, non-overlapping
    palette: list[image.Swatch]  # every color found (+ an added plain cap color, if any)
    settings: Settings           # settings actually used (size may have been enlarged)
    size_adjusted: bool = False  # True if size was raised so the switch fits inside

    def preview_png(self) -> bytes:
        return export.preview_bytes(self.outline, self.cap.rgb, [(r.swatch.rgb, r.section) for r in self.regions])


def artwork(src: ImageSource, s: Settings, colors: int = 0, cap_color: str | None = None) -> Artwork:
    """Image -> keycap outline + flat color regions in mm (fast; no 3D yet)."""
    try:
        an = image.analyze(src, colors)
    except ValueError as e:
        raise ArtworkError(str(e)) from e
    cap_i = image.nearest_swatch(an.palette, cap_color, an.default_cap)

    subject_px = image.trace(an.subject)
    center = image.best_center(an.subject) if s.shape == "silhouette" else None

    def layout(s: Settings):
        if s.shape == "silhouette":
            place = image.placement(subject_px, s.size)
            place.cx, place.cy = center[0], center[1]  # switch under the solid middle
        else:
            side = parts.art_area(s)
            place = image.placement(subject_px, side, side)
        subject = image.fix_pinches(place.apply(subject_px))
        return place, parts.cap_outline(s, subject)

    # With a cup base the switch holder must hide inside the image's shape, or
    # its square corners poke out. Start from the size that should just fit,
    # then grow until it really does.
    requested = s.size
    if s.base_shape == "cup" and s.shape == "silhouette":
        x0, y0, x1, y1 = subject_px.bounds()
        need = parts.switch_half_width(s) - s.border  # mm the image itself must cover
        fit = max(x1 - x0, y1 - y0) * need / max(center[2] - 0.5, 1.0)
        if s.size < fit:
            s = replace(s, size=min(MAX_SIZE, math.ceil(fit * 2) / 2))
    place, outline = layout(s)
    while s.base_shape == "cup" and s.size < MAX_SIZE and parts.switch_sticks_out(s, outline):
        s = replace(s, size=min(MAX_SIZE, s.size + 1.0))
        place, outline = layout(s)
    clip = outline.offset(-s.art_margin / 2)  # never cut through the rim

    # Dark colors first: they are usually thin outlines and should win over fills.
    order = sorted((i for i, sw in enumerate(an.palette) if i != cap_i and sw.from_image),
                   key=lambda i: an.palette[i].luma)
    regions: list[Region] = []
    taken = CrossSection()
    for i in order:
        sec = image.printable(place.apply(image.trace(an.labels == i)), s.min_feature)
        sec = (sec ^ clip) - taken
        sec = image.fix_pinches(sec.offset(-0.05).offset(0.05))  # trim slivers left by the cut
        if sec.is_empty() or sec.area() < s.min_feature ** 2:
            continue
        regions.append(Region(an.palette[i], sec))
        taken = taken + sec

    if not regions:
        raise ArtworkError("Nothing to show on the keycap: the keycap color is the only color left. "
                           "Pick a different keycap color or allow more colors.")
    return Artwork(outline, an.palette[cap_i], regions, an.palette, s, s.size != requested)


MAX_SIZE = 40.0
PREVIEW_HOLE = 12.0  # deliberately too small for a switch


def generate(src: ImageSource, s: Settings, colors: int = 0, cap_color: str | None = None,
             preview: bool = False) -> Result:
    """Build all printable files.

    preview=True builds look-alike meshes for the 3D viewer only: the keycap has
    no stem socket and the base's switch hole is too small, so they can't be
    printed into a working clicker. Real files come from preview=False.
    """
    aw = artwork(src, s, colors, cap_color)
    s = aw.settings
    body, inlays = parts.keycap(s, [r.section for r in aw.regions], aw.outline, socket=not preview)
    base = export.on_bed(parts.base(replace(s, hole=PREVIEW_HOLE) if preview else s, aw.outline))

    # Print orientation: keycap face down. Body and inlays move together so they
    # stay aligned in the 3MF.
    lo = export.flip_for_print(body).bounding_box()[2]
    place = lambda m: export.flip_for_print(m).translate((0, 0, -lo))  # noqa: E731

    r = Result()
    r.files["base.stl"] = export.stl_bytes(base)
    body_p = place(body)
    r.files["keycap.stl"] = export.stl_bytes(body_p)
    r.parts.append({"file": "keycap.stl", "color": aw.cap.hex, "label": "Keycap"})
    mm_parts = {f"keycap {aw.cap.hex}": (body_p, aw.cap.rgb)}
    for n, (reg, inl) in enumerate(zip(aw.regions, inlays), 1):
        name = f"keycap_color{n}_{reg.swatch.hex.lstrip('#')}.stl"
        m = place(inl)
        r.files[name] = export.stl_bytes(m)
        r.parts.append({"file": name, "color": reg.swatch.hex, "label": f"Color {n}"})
        mm_parts[f"color{n} {reg.swatch.hex}"] = (m, reg.swatch.rgb)
    if inlays:
        r.files["keycap_multicolor.3mf"] = export.threemf_bytes(mm_parts)
    r.files["preview.png"] = aw.preview_png()

    x0, y0, x1, y1 = aw.outline.bounds()
    r.cap_size = (x1 - x0, y1 - y0)
    r.base_height = base.bounding_box()[5]
    r.plate_top = parts.plate_top(s)
    r.size = s.size
    r.cap_height = SwitchDims().stem_post_h + s.cap_thickness
    return r


def tolerance_test() -> Result:
    r = Result()
    r.files["hole_test.stl"] = export.stl_bytes(export.on_bed(parts.hole_test()))
    r.files["stem_test.stl"] = export.stl_bytes(export.on_bed(parts.stem_test()))
    r.files["README.txt"] = (
        "Hole test (1-5 dots): " + ", ".join(f"{v} mm" for v in parts.HOLE_SIZES) + "\n"
        "Stem test (1-5 dots): " + ", ".join(f"{v} mm" for v in parts.STEM_CLEARANCES) + "\n\n"
        "Pick the hole where the switch clicks in firmly, and the socket that pushes onto the\n"
        "switch stem snugly. Enter those values in the generator's printer settings.\n"
    ).encode()
    return r
