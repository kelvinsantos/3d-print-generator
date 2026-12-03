"""Write meshes (STL/3MF) and a quick 2D preview image."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import trimesh
from manifold3d import CrossSection, Manifold
from PIL import Image, ImageDraw


def to_trimesh(m: Manifold) -> trimesh.Trimesh:
    mesh = m.to_mesh()
    return trimesh.Trimesh(vertices=np.asarray(mesh.vert_properties)[:, :3],
                           faces=np.asarray(mesh.tri_verts), process=False)


def on_bed(m: Manifold) -> Manifold:
    """Move so the lowest point sits at z=0."""
    lo = m.bounding_box()[2]
    return m.translate((0, 0, -lo))


def flip_for_print(m: Manifold) -> Manifold:
    """Keycap top face down on the bed (a rotation, so the art still reads correctly)."""
    return m.rotate((180, 0, 0))


def stl_bytes(m: Manifold) -> bytes:
    return to_trimesh(m).export(file_type="stl")


def threemf_bytes(parts: dict[str, tuple[Manifold, tuple[int, int, int]]]) -> bytes:
    """One object per part, named with its color, so slicers can map filaments."""
    scene = trimesh.Scene()
    for name, (m, rgb) in parts.items():
        tm = to_trimesh(m)
        tm.visual.face_colors = [*rgb, 255]
        scene.add_geometry(tm, node_name=name, geom_name=name)
    return scene.export(file_type="3mf")


def preview_bytes(outline: CrossSection, cap_rgb, regions) -> bytes:
    buf = io.BytesIO()
    preview(outline, cap_rgb, regions, buf)
    return buf.getvalue()


def _mask(section: CrossSection, size, px) -> Image.Image:
    """Rasterize a CrossSection (holes respected) into an L-mode mask."""
    out = Image.new("L", size, 0)
    for piece in section.decompose():
        m = Image.new("L", size, 0)
        d = ImageDraw.Draw(m)
        polys = piece.to_polygons()
        for p in polys:
            if _signed_area(p) > 0:
                d.polygon(px(p), fill=255)
        for p in polys:
            if _signed_area(p) <= 0:
                d.polygon(px(p), fill=0)
        out.paste(255, mask=m)
    return out


def preview(outline: CrossSection, cap_rgb, regions, path, px_per_mm: int = 30) -> None:
    """Top-down picture of the keycap in its real colors (transparent background)."""
    x0, y0, x1, y1 = outline.bounds()
    pad = 1
    size = (int((x1 - x0 + 2 * pad) * px_per_mm), int((y1 - y0 + 2 * pad) * px_per_mm))

    def px(poly):
        return [((x - x0 + pad) * px_per_mm, (y1 - y + pad) * px_per_mm) for x, y in poly]

    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img.paste((*cap_rgb, 255), mask=_mask(outline, size, px))
    for rgb, section in regions:
        img.paste((*rgb, 255), mask=_mask(section, size, px))
    img.save(path, format="PNG")


def _signed_area(p) -> float:
    p = np.asarray(p)
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))
