"""Solid models for the clicker: base housing, keycap, and tolerance tests.

Everything is modeled in "use" orientation (keycap top facing +Z) and
flipped for printing in export.py where needed.
"""

from __future__ import annotations

from manifold3d import CrossSection, Manifold, OpType, set_min_circular_angle, set_min_circular_edge_length

from .dims import Settings, SwitchDims

SW = SwitchDims()

# smooth curves (rounded corners/offsets) without exploding the triangle count
set_min_circular_angle(5)
set_min_circular_edge_length(0.2)


def rounded_square(size: float, radius: float) -> CrossSection:
    radius = min(radius, size / 2 - 0.01)
    if radius <= 0:
        return CrossSection.square((size, size), center=True)
    return CrossSection.square((size - 2 * radius,) * 2, center=True).offset(radius)


# ---------------------------------------------------------------- base


KEYRING_DIRS = {"top": (0.0, 1.0), "bottom": (0.0, -1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}


def below_plate(s: Settings) -> float:
    """Space under the switch plate, measured from the bed.

    Normal: floor + room for the bottom housing *and* its pins.
    Low profile: just the bottom housing; the holder is open at the bottom and
    the switch's pins and center post are clipped off flush.
    """
    if s.low_profile:
        return SW.housing_below_plate
    return s.floor + SW.depth_below_plate


def plate_top(s: Settings) -> float:
    """Height of the switch plate surface (where the switch clips in)."""
    return below_plate(s) + SW.plate_thickness


def rim_height(s: Settings) -> float:
    """Cup rim: level with the top of the switch body.

    The wall hides the switch but stops below the keycap, so the base stays
    short. Fully pressed, the keycap's underside still clears the rim by
    stem_post_h - travel (0.6 mm).
    """
    return plate_top(s) + SW.housing_above_plate + s.rim_above_switch


def switch_box(s: Settings) -> CrossSection:
    """Footprint the switch needs inside the cup (housing clips + a little room)."""
    return rounded_square(SW.cavity + 1.0, 1.0)


def switch_half_width(s: Settings) -> float:
    """How far from the stem the keycap outline must reach to hide the switch box."""
    return (SW.cavity + 1.0) / 2 - s.cup_clearance


def switch_sticks_out(s: Settings, cap_outline: CrossSection, tolerance_mm2: float = 0.3) -> bool:
    return (switch_box(s) - cap_outline.offset(s.cup_clearance)).area() > tolerance_mm2


def cup_inner(s: Settings, cap_outline: CrossSection) -> CrossSection:
    """Inside of the cup: keycap shape plus clearance, never tighter than the switch."""
    return (cap_outline.offset(s.cup_clearance) + switch_box(s)).simplify(0.01)


def _keyring_tab(s: Settings, outline: CrossSection) -> tuple[CrossSection, tuple[float, float]]:
    """Tab sticking out of the outline in the chosen direction; returns (tab, hole center)."""
    dx, dy = KEYRING_DIRS[s.keyring_pos]
    tab_r = s.keyring_hole / 2 + 2.0
    # how far the outline reaches along that direction, within the tab's width
    strip = CrossSection.square((2 * tab_r, 400), center=True)
    if dx:
        strip = strip.rotate(90)
    reach = max((x * dx + y * dy) for poly in (outline ^ strip).to_polygons() for x, y in poly)
    c = reach + tab_r - 1.0
    center = (dx * c, dy * c)
    # bridge back to the switch area so the tab is attached even across a notch in the outline
    anchor = SW.cavity / 2
    bar = CrossSection.square((2 * tab_r, 0.1) if dy else (0.1, 2 * tab_r), center=True)
    tab = CrossSection.batch_hull([CrossSection.circle(tab_r, 64).translate(center),
                                   bar.translate((dx * anchor, dy * anchor))])
    return tab, center


def base(s: Settings, cap_outline: CrossSection | None = None) -> Manifold:
    """Housing that the switch clips into, with an optional keyring tab.

    'cup' (default): a hollow shell in the keycap's shape with a square switch
    holder in the middle; the keycap sits inside the rim and sinks into it
    when pressed. 'square': a compact solid block just around the switch.

    Printed as-is: floor on the bed, switch pushed in from the top. The hole in
    the floor clears the switch's center pole and lets you push the switch out.
    """
    top = plate_top(s)
    holder = rounded_square(SW.cavity + 2 * s.wall, 2.0)
    cup = s.base_shape == "cup" and cap_outline is not None
    if cup:
        inner = cup_inner(s, cap_outline)
        outline = (inner.offset(s.cup_wall) + holder).offset(0.8).offset(-0.8).simplify(0.01)
        height = rim_height(s)
    else:
        outline, height = holder, top

    def clean(cs: CrossSection) -> CrossSection:
        # break single-point contacts (non-manifold in STL) between wall and holder
        return cs.offset(-0.01).offset(0.01).simplify(0.005)

    body = Manifold.extrude(outline, height)
    if cup:
        # hollow moat around the switch holder, and fully open above the plate
        # The moat stays 0.3 mm inside the opening so the two cuts never share a
        # near-identical wall (that leaves slivers that break in STL's float32).
        moat = clean(inner.offset(-0.3) - holder)
        if moat.area() > 0.5:
            body -= Manifold.extrude(moat, height).translate((0, 0, s.floor))
        body -= Manifold.extrude(inner, height).translate((0, 0, top))

    if s.keyring and s.keyring_pos in KEYRING_DIRS:
        tab, (hx, hy) = _keyring_tab(s, outline)
        if cup:
            tab = clean(tab - inner)  # keep the inside of the cup open
        tab_h = min(4.0, height)
        body += Manifold.extrude(tab, tab_h)
        body -= Manifold.extrude(CrossSection.circle(s.keyring_hole / 2, 48), height + 2).translate(
            (hx, hy, -1))

    hole = Manifold.extrude(CrossSection.square((s.hole,) * 2, center=True),
                            SW.plate_thickness + 2).translate((0, 0, top - SW.plate_thickness - 1))
    if s.low_profile:
        # open all the way through the bottom under the switch
        cavity = Manifold.extrude(CrossSection.square((SW.cavity,) * 2, center=True),
                                  below_plate(s) + 1).translate((0, 0, -1))
        return body - cavity - hole
    cavity = Manifold.extrude(CrossSection.square((SW.cavity,) * 2, center=True),
                              SW.depth_below_plate).translate((0, 0, s.floor))
    pole = Manifold.extrude(CrossSection.circle(3.0, 48), s.floor + 2).translate((0, 0, -1))
    return body - cavity - hole - pole


# ---------------------------------------------------------------- keycap


def stem(clearance: float) -> Manifold:
    """Stem post with a cross-shaped socket, from z=0 to z=stem_post_h."""
    post = Manifold.extrude(CrossSection.circle(SW.stem_post_d / 2, 64), SW.stem_post_h)
    L = SW.stem_cross_len + clearance
    A = SW.stem_cross_arm + clearance
    cross = CrossSection.square((L, A), center=True) + CrossSection.square((A, L), center=True)
    # small chamfer at the mouth makes it much easier to push on
    mouth = (Manifold.extrude(cross.offset(0.3), 0.2) + Manifold.extrude(cross.offset(0.15), 0.4)
             ).translate((0, 0, -0.01))
    socket = Manifold.extrude(cross, SW.socket_depth + 0.01).translate((0, 0, -0.01))
    return post - socket - mouth


def cap_outline(s: Settings, subject: CrossSection | None) -> CrossSection:
    """Keycap top shape. subject = the image's filled silhouette in mm (for 'silhouette')."""
    if s.shape == "square":
        return rounded_square(s.size, s.corner_radius)
    if s.shape == "circle":
        return CrossSection.circle(s.size / 2, 128)
    if s.shape == "silhouette":
        if subject is None:
            raise ValueError("silhouette shape needs artwork")
        outline = subject.offset(s.border) + CrossSection.circle(SW.stem_post_d / 2 + 1.5, 64)
        if len(outline.decompose()) > 1:  # pieces not connected -> bridge them
            outline = outline.hull()
        # drop near-duplicate vertices from the offset; STL's float32 would merge them
        return outline.simplify(0.01)
    raise ValueError(f"unknown shape {s.shape!r}")


def art_area(s: Settings) -> float:
    """Width available for the art (square/circle caps)."""
    inner = s.size - 2 * s.art_margin
    return inner * 0.7071 if s.shape == "circle" else inner


def keycap(s: Settings, regions: list[CrossSection], outline: CrossSection,
           socket: bool = True) -> tuple[Manifold, list[Manifold]]:
    """Return (body, inlays): one flush inlay per color region (none in deboss mode).

    regions must not overlap; they are cut art_depth deep into the cap top.
    """
    top_z = SW.stem_post_h + s.cap_thickness
    # Softened top edge: inset in 0.2 mm steps, which is exactly what the printer
    # lays down since the cap prints face down.
    steps = max(0, min(int(round(s.edge_chamfer / 0.2)), 3))
    flat = s.cap_thickness - 0.2 * steps
    plate = Manifold.extrude(outline, flat + 0.01).translate((0, 0, SW.stem_post_h - 0.01))
    for k in range(1, steps + 1):
        plate += Manifold.extrude(outline.offset(-0.2 * k), 0.2).translate(
            (0, 0, SW.stem_post_h + flat + 0.2 * (k - 1)))
    if socket:
        post = stem(s.stem_clearance)
    else:  # visual-only preview: solid post, no working cross socket
        post = Manifold.extrude(CrossSection.circle(SW.stem_post_d / 2, 64), SW.stem_post_h)
    body = post + plate
    regions = [r for r in regions if not r.is_empty()]
    if not regions:
        return body, []

    # Merge in 2D and break single-point contacts between neighboring colors,
    # otherwise the cut leaves non-manifold edges in the STL.
    pocket = CrossSection.batch_boolean(regions, OpType.Add)
    pocket = pocket.offset(-0.01).offset(0.01).simplify(0.005)
    body = body - Manifold.extrude(pocket, s.art_depth + 0.01).translate((0, 0, top_z - s.art_depth))
    if s.mode == "deboss":
        return body, []
    return body, [Manifold.extrude(r, s.art_depth).translate((0, 0, top_z - s.art_depth)) for r in regions]


# ---------------------------------------------------------------- tolerance tests

HOLE_SIZES = [13.8, 13.9, 14.0, 14.1, 14.2]
STEM_CLEARANCES = [0.05, 0.10, 0.15, 0.20, 0.25]


def _dots(n: int, x: float, y: float) -> Manifold:
    """n little bumps in a row = the index label (1 dot = first size)."""
    out = Manifold()
    for i in range(n):
        out += Manifold.extrude(CrossSection.circle(0.7, 24), 0.6).translate((x + (i - (n - 1) / 2) * 2.0, y, 0))
    return out


def hole_test() -> Manifold:
    """A 1.5 mm plate with five switch holes. Dots on the edge count 1..5."""
    pitch = 19.0
    n = len(HOLE_SIZES)
    w, h = pitch * n + 4, 24.0
    plate = Manifold.extrude(rounded_square(1, 0).scale((w, h)), SW.plate_thickness)
    for i, size in enumerate(HOLE_SIZES):
        x = -w / 2 + 2 + pitch * (i + 0.5)
        hole = Manifold.extrude(CrossSection.square((size, size), center=True), 4).translate((x, 1.5, -1))
        plate = plate - hole + _dots(i + 1, x, -h / 2 + 1.6).translate((0, 0, SW.plate_thickness))
    return plate


def stem_test() -> Manifold:
    """Five stem posts on a strip. Print flat side down; dots count 1..5."""
    pitch = 10.0
    n = len(STEM_CLEARANCES)
    w, h = pitch * n + 2, 16.0
    plate = Manifold.extrude(rounded_square(1, 0).scale((w, h)), 1.6)
    for i, c in enumerate(STEM_CLEARANCES):
        x = -w / 2 + 1 + pitch * (i + 0.5)
        # flip so the socket opens upward
        plate += stem(c).rotate((180, 0, 0)).translate((x, 2.0, 1.59 + SW.stem_post_h))
        plate += _dots(i + 1, x, -h / 2 + 1.8).translate((0, 0, 1.59))
    return plate
