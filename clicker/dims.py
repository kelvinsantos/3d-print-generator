"""Physical dimensions (mm) for a Cherry MX-style keychain clicker.

Values marked "spec" come from Cherry's published plate/keycap specs; the
rest are practical choices for FDM printing. Anything printer-dependent
(hole size, stem clearance) is a setting you tune with the test print.
"""

from dataclasses import dataclass


@dataclass
class SwitchDims:
    plate_hole: float = 14.0        # spec: 14.0 x 14.0 square plate cutout
    plate_thickness: float = 1.5    # spec-ish: clips are designed for 1.5 mm plates
    cavity: float = 15.6            # room under the plate for the clips to flex
    depth_below_plate: float = 8.6  # bottom housing (~5 mm) + pins (~3.3 mm) + margin
    housing_above_plate: float = 6.6  # top housing height above the plate (approx.)
    housing_below_plate: float = 5.0  # bottom housing under the plate, pins excluded (low profile)
    clipped_stub: float = 0.3         # room for what's left of clipped pins (low profile)
    stem_cross_len: float = 4.1     # spec: keycap cross slot length
    stem_cross_arm: float = 1.17    # spec: keycap cross slot arm width
    stem_post_d: float = 5.6        # keycap stem outer diameter
    stem_post_h: float = 4.6        # >= 4 mm travel so the cap never hits the housing
    socket_depth: float = 4.0       # MX stem sticks out ~3.6 mm


@dataclass
class Settings:
    # Printer tuning (pick from the tolerance test print)
    hole: float = 14.0              # base plate hole size
    stem_clearance: float = 0.15    # added to the keycap cross slot

    # Keycap
    shape: str = "square"           # square | circle | silhouette
    size: float = 18.0              # cap width (square/circle) or art width (silhouette)
    corner_radius: float = 2.0
    cap_thickness: float = 4.0
    edge_chamfer: float = 0.4       # softened top edge, in 0.2 mm layer steps
    art_margin: float = 1.2         # gap between art and cap edge
    border: float = 1.5             # silhouette: cap extends this far past the art
    mode: str = "color"             # color (one flush part per image color) | deboss (one color, engraved)
    art_depth: float = 0.6          # inlay/deboss depth (3 layers at 0.2 mm)
    min_feature: float = 0.4        # drop details thinner than one nozzle width

    # Base
    wall: float = 1.7
    floor: float = 1.2
    low_profile: bool = True        # ~4 mm shorter holder; the switch pins must be clipped flush
    base_shape: str = "cup"         # cup (hollow, keycap shape, cap nests inside) | square (compact)
    cup_wall: float = 1.6
    cup_clearance: float = 0.5      # gap between keycap edge and cup wall
    rim_above_switch: float = 0.0   # cup rim height above the top of the switch body
    keyring: bool = True
    keyring_pos: str = "top"        # top | bottom | left | right
    keyring_hole: float = 4.0
