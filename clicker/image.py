"""Turn a raster image into color regions (manifold3d CrossSections, in mm).

Pipeline:
  1. load + downscale
  2. find the subject: alpha channel if present, otherwise everything that isn't
     the background color (the color that dominates the image border)
  3. reduce the subject to a few flat colors (k-means), merging near-duplicates
     and anti-aliasing fringes
  4. trace each color into polygons, all with one shared mm transform
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from manifold3d import CrossSection, FillRule
from PIL import Image, ImageOps
from scipy import ndimage
from skimage import measure

MAX_PIXELS = 800          # longest side after downscaling; plenty for a ~20-40 mm cap
MAX_COLORS = 6
MERGE_DIST = 48.0         # RGB distance under which two colors count as the same
MIN_SHARE = 0.004         # colors covering less of the subject are folded into neighbors
BLEND_DIST = 40.0         # how close to a line between two colors counts as a blend
BLEND_MAX_SHARE = 0.06    # only small clusters can be blends
PAPER = (244, 241, 234)   # keycap color used when the image has no light color of its own


# ---------------------------------------------------------------- data


@dataclass
class Swatch:
    rgb: tuple[int, int, int]
    share: float              # fraction of the subject area (0 for the added background)
    from_image: bool = True

    @property
    def hex(self) -> str:
        return "#%02x%02x%02x" % self.rgb

    @property
    def luma(self) -> float:
        r, g, b = self.rgb
        return 0.299 * r + 0.587 * g + 0.114 * b


@dataclass
class Analysis:
    labels: np.ndarray        # HxW palette index per pixel, -1 outside the subject
    subject: np.ndarray       # HxW bool, the subject's filled silhouette
    palette: list[Swatch]
    default_cap: int          # palette index suggested as the keycap color


# ---------------------------------------------------------------- loading


def _load(src) -> Image.Image:
    try:
        img = ImageOps.exif_transpose(Image.open(src))
        img.load()
    except (OSError, Image.DecompressionBombError) as e:
        raise ValueError("Could not read the image. Use a PNG, JPG, or WebP file.") from e
    img.thumbnail((MAX_PIXELS, MAX_PIXELS), Image.LANCZOS)
    return img


def _kmeans(px: np.ndarray, k: int, seed: int = 7, iters: int = 20) -> np.ndarray:
    """Plain k-means++ on RGB rows; returns centers (k x 3)."""
    rng = np.random.default_rng(seed)
    sample = px if len(px) <= 40000 else px[rng.choice(len(px), 40000, replace=False)]
    centers = [sample[rng.integers(len(sample))]]
    for _ in range(1, k):
        d = np.min(((sample[:, None, :] - np.array(centers)[None]) ** 2).sum(-1), axis=1)
        if d.sum() == 0:
            break
        centers.append(sample[rng.choice(len(sample), p=d / d.sum())])
    c = np.array(centers, dtype=np.float64)
    for _ in range(iters):
        lab = np.argmin(((sample[:, None, :] - c[None]) ** 2).sum(-1), axis=1)
        new = np.array([sample[lab == i].mean(0) if np.any(lab == i) else c[i] for i in range(len(c))])
        if np.allclose(new, c, atol=0.5):
            break
        c = new
    return c


def _assign(px: np.ndarray, centers: np.ndarray) -> np.ndarray:
    out = np.empty(len(px), dtype=np.int32)
    for i in range(0, len(px), 200000):  # chunk to keep memory flat
        chunk = px[i:i + 200000]
        out[i:i + 200000] = np.argmin(((chunk[:, None, :] - centers[None]) ** 2).sum(-1), axis=1)
    return out


def _palette(px: np.ndarray, colors: int) -> np.ndarray:
    """Pick representative colors for subject pixels. colors=0 -> automatic."""
    if colors:
        return _kmeans(px, colors)
    c = _kmeans(px, MAX_COLORS)
    while True:  # merge near-duplicates and drop tiny clusters (usually anti-aliasing)
        lab = _assign(px, c)
        share = np.bincount(lab, minlength=len(c)) / len(px)
        d = np.sqrt(((c[:, None] - c[None]) ** 2).sum(-1)) + np.eye(len(c)) * 1e9
        i, j = np.unravel_index(np.argmin(d), d.shape)
        if len(c) > 1 and d[i, j] < MERGE_DIST:
            w = share[i] / (share[i] + share[j])
            c[i] = c[i] * w + c[j] * (1 - w)
            c = np.delete(c, j, 0)
            continue
        small = int(np.argmin(share))
        if len(c) > 1 and share[small] < MIN_SHARE:
            c = np.delete(c, small, 0)
            continue
        blend = _blend_cluster(c, share)
        if blend is not None:
            c = np.delete(c, blend, 0)
            continue
        return c


def _blend_cluster(c: np.ndarray, share: np.ndarray) -> int | None:
    """A small cluster lying on the line between two others is an anti-aliasing
    fringe (e.g. pink between red and white), not a real color."""
    best, best_d = None, BLEND_DIST
    for k in range(len(c)):
        if share[k] > BLEND_MAX_SHARE:
            continue
        for a in range(len(c)):
            for b in range(a + 1, len(c)):
                if k in (a, b):
                    continue
                ab = c[b] - c[a]
                t = np.clip(np.dot(c[k] - c[a], ab) / max(np.dot(ab, ab), 1e-9), 0.1, 0.9)
                d = np.linalg.norm(c[a] + t * ab - c[k])
                if d < best_d:
                    best, best_d = k, d
    return best


def analyze(src, colors: int = 0) -> Analysis:
    img = _load(src)
    rgba = np.asarray(img.convert("RGBA")).astype(np.float64)
    rgb, alpha = rgba[..., :3], rgba[..., 3]
    has_alpha = alpha.min() < 250

    if has_alpha:
        subject = alpha > 128
        if not subject.any():
            raise ValueError("The image is fully transparent.")
        bg_rgb = None
    else:
        # background = the color that dominates the image border
        border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
        bg_rgb = np.median(border, axis=0)
        dist = np.sqrt(((rgb - bg_rgb) ** 2).sum(-1))
        subject = ndimage.binary_fill_holes(dist > MERGE_DIST)
        if subject.mean() < 0.002:
            raise ValueError("Couldn't find anything in the image besides the background.")

    px = rgb[subject]
    centers = _palette(px, max(0, min(colors, MAX_COLORS)))
    lab = _assign(px, centers)
    labels = np.full(subject.shape, -1, dtype=np.int32)
    labels[subject] = lab
    shares = np.bincount(lab, minlength=len(centers)) / len(lab)
    palette = [Swatch(tuple(int(round(v)) for v in c), float(s)) for c, s in zip(centers, shares)]

    # Suggested keycap color:
    #  - transparent image with several colors: its main (largest) color
    #  - image on a background: the background color, if it also appears inside
    #  - otherwise a plain light cap added to the palette
    default_cap = None
    if len(palette) > 1:
        if bg_rgb is None:
            default_cap = int(np.argmax([s.share for s in palette]))
        else:
            dists = [np.sqrt(((np.array(s.rgb) - bg_rgb) ** 2).sum()) for s in palette]
            if min(dists) < 70:
                default_cap = int(np.argmin(dists))
    if default_cap is None:
        palette.append(Swatch(tuple(int(v) for v in (bg_rgb if bg_rgb is not None else PAPER)), 0.0, False))
        default_cap = len(palette) - 1

    return Analysis(labels, ndimage.binary_fill_holes(subject), palette, default_cap)


def nearest_swatch(palette: list[Swatch], hex_color: str | None, default: int) -> int:
    if not hex_color:
        return default
    try:
        h = hex_color.lstrip("#")
        rgb = np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)])
    except ValueError:
        return default
    return int(np.argmin([((np.array(s.rgb) - rgb) ** 2).sum() for s in palette]))


# ---------------------------------------------------------------- tracing


SMOOTH_SIGMA = 1.0  # px; turns pixel staircases into smooth curves


def trace(mask: np.ndarray, sigma: float = SMOOTH_SIGMA) -> CrossSection:
    """Mask -> polygons in pixel units (x right, y up).

    The mask is blurred slightly first and traced at the 50% level, which gives
    smooth, sub-pixel edges instead of jagged pixel steps.
    """
    if not mask.any():
        return CrossSection()
    padded = np.pad(mask.astype(np.float32), 1)
    if sigma > 0:
        padded = ndimage.gaussian_filter(padded, sigma)
    contours = measure.find_contours(padded, 0.5)
    polys = [np.column_stack([c[:, 1], -c[:, 0]]) for c in contours if len(c) >= 4]
    return CrossSection(polys, FillRule.EvenOdd)


@dataclass
class Placement:
    """Shared pixel -> mm transform so all colors line up."""
    cx: float
    cy: float
    scale: float

    def apply(self, s: CrossSection) -> CrossSection:
        return s.translate((-self.cx, -self.cy)).scale((self.scale, self.scale)).simplify(0.01)


def best_center(subject: np.ndarray) -> tuple[float, float, float]:
    """Where the biggest axis-aligned square fits inside the subject.

    Returns (x, y, half_size) in trace() pixel coordinates. Among equally good
    spots, the one nearest the subject's center of mass wins, so the switch
    sits under the visual middle of the image.
    """
    padded = np.pad(subject, 1)
    dist = ndimage.distance_transform_cdt(padded, metric="chessboard").astype(np.float32)
    best = dist.max()
    rows, cols = np.nonzero(dist >= best - 0.5)
    cr, cc = ndimage.center_of_mass(padded)
    k = int(np.argmin((rows - cr) ** 2 + (cols - cc) ** 2))
    return float(cols[k]), -float(rows[k]), float(best)


def placement(subject: CrossSection, width_mm: float, height_mm: float | None = None) -> Placement:
    x0, y0, x1, y1 = subject.bounds()
    w, h = x1 - x0, y1 - y0
    scale = width_mm / max(w, h) if height_mm is None else min(width_mm / w, height_mm / h)
    return Placement((x0 + x1) / 2, (y0 + y1) / 2, scale)


def printable(section: CrossSection, min_feature: float) -> CrossSection:
    """Make a color region printable with a nozzle of width min_feature.

    Thin lines (like logo outlines) are thickened rather than deleted, since
    they usually carry the look of the image.
    """
    if min_feature > 0 and not section.is_empty():
        # drop specks first (stray anti-aliased pixels), so they don't get thickened
        keep = [p for p in section.decompose() if p.area() > min_feature ** 2]
        section = CrossSection.compose(keep) if keep else CrossSection()
        r = min_feature / 2
        core = section.offset(-r).offset(r)
        # thin parts = real thin lines, not the hairline slivers along thick shapes' edges
        thin = section - core.offset(0.05)
        bits = [p for p in thin.decompose() if p.area() > (min_feature * 0.5) ** 2]
        thin = CrossSection.compose(bits) if bits else CrossSection()
        section = section + thin.offset(r * 0.6)
        # drop leftover specks smaller than about one nozzle dot
        keep = [p for p in section.decompose() if p.area() > min_feature ** 2 * 0.6]
        section = CrossSection.compose(keep) if keep else CrossSection()
    return fix_pinches(section)


def fix_pinches(section: CrossSection) -> CrossSection:
    # Break "pinch points" where two contours touch at a single vertex; they are
    # valid in the solid model but turn into non-manifold edges once saved as STL.
    eps = 0.01
    return section.offset(-eps).offset(eps).simplify(0.005)
