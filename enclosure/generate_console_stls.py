"""
Generate watertight, Bambu Studio-ready ALL-IN-ONE Synth Plinth Console STLs
integrating:
  1. Pimoroni Presto Screen Case (#1865904) — rear 38 x 40 mm M3 mount at 18 deg tilt
  2. DuPPa I2C Encoder V2.1 (25 x 25 mm PCB) — right sloped wing with 7.5 mm bushing hole
  3. MIDIMuso picoMIDI V1.1 (99 x 99 mm PCB) — exact CAD mounting holes (79 x 89 mm)
     and 4x 5-pin DIN MIDI cutouts (18 / 39 / 60 / 81 mm from top edge, 21 mm pitch)
"""

import math
from pathlib import Path
import numpy as np
import manifold3d as m3d
import trimesh

OUT_DIR = Path(__file__).parent

# --- Enclosure outer envelope (comfortably houses 99x99 PCB + Presto + DuPPa wing) ---
OUTER_W = 148.0   # X: 10mm left wall/DIN clearance + 99mm PCB + 39mm right encoder bay
OUTER_D = 114.0   # Y: 7.5mm margins around 99mm PCB
FRONT_H = 26.0    # Z: low ergonomic front edge above base (fits DIN barrels + standoffs)
TILT_DEG = 18.0
TILT_RAD = math.radians(TILT_DEG)
WALL = 3.2
CORNER_R = 7.0
BASE_THICK = 3.6

# --- MIDIMuso picoMIDI V1.1 exact drawing specs ---
PCB_W = 99.0
PCB_D = 99.0
PCB_HOLE_DX = 79.0   # 10 mm from left/right PCB edges
PCB_HOLE_DY = 89.0   # 5 mm from top/bottom PCB edges
PCB_STANDOFF_H = 6.0
PCB_ORIGIN_X = -OUTER_W / 2 + WALL + 1.5 + PCB_W / 2  # PCB flush toward left wall for DIN ports
PCB_ORIGIN_Y = 0.0

DIN_OFFSETS_Y = [-31.5, -10.5, 10.5, 31.5]  # 18, 39, 60, 81 mm on 99mm PCB (center = 49.5)
DIN_HOLE_D = 16.5    # Standard 5-pin DIN barrel clearance
DIN_CENTER_Z = BASE_THICK + PCB_STANDOFF_H + 1.6 + 8.0  # ~19.2 mm above Z=0

# --- Presto Screen Case (#1865904) rear M3 mount ---
PRESTO_DX = 38.0
PRESTO_DY = 40.0
M3_CLEAR_D = 3.4
M3_PILOT_D = 2.9     # Self-tapping M3 into PETG/PLA
M3_CB_D = 6.4

# --- DuPPa I2C Encoder V2.1 (right wing) ---
ENC_HOLE_D = 7.5

# --- Rear power/USB cutout ---
REAR_SLOT_W = 28.0
REAR_SLOT_H = 12.0

SEGMENTS = 48


def rounded_rect_2d(w: float, d: float, r: float) -> m3d.CrossSection:
    r = min(r, w / 2 - 0.1, d / 2 - 0.1)
    hw = w / 2 - r
    hd = d / 2 - r
    pts = []
    for cx, cy, start_deg in [
        (hw, hd, 0),
        (-hw, hd, 90),
        (-hw, -hd, 180),
        (hw, -hd, 270),
    ]:
        for i in range(13):
            a = math.radians(start_deg + i * 90 / 12)
            pts.append([cx + r * math.cos(a), cy + r * math.sin(a)])
    return m3d.CrossSection([pts])


def extrude_rounded(w: float, d: float, r: float, h: float) -> m3d.Manifold:
    return rounded_rect_2d(w, d, r).extrude(h)


def cyl(d: float, h: float) -> m3d.Manifold:
    return m3d.Manifold.cylinder(h, d / 2, d / 2, SEGMENTS)


def build_base_tray() -> m3d.Manifold:
    """Flat bottom tray with exact 79 x 89 mm M3 standoffs for picoMIDI V1.1."""
    base = extrude_rounded(OUTER_W, OUTER_D, CORNER_R, BASE_THICK)

    # Subtle alignment rim that nests inside top shell hollow cavity
    rim_outer = extrude_rounded(OUTER_W - 2 * WALL - 0.6, OUTER_D - 2 * WALL - 0.6, CORNER_R - 2.0, 2.5)
    rim_inner = extrude_rounded(OUTER_W - 2 * WALL - 4.6, OUTER_D - 2 * WALL - 4.6, CORNER_R - 3.5, 3.0)
    rim = (rim_outer - rim_inner.translate([0, 0, -0.2])).translate([0, 0, BASE_THICK])

    # 4x M3 standoffs for MIDIMuso picoMIDI V1.1 (exact 79.0 x 89.0 mm spacing!)
    standoffs = []
    pilots = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            px = PCB_ORIGIN_X + sx * (PCB_HOLE_DX / 2)
            py = PCB_ORIGIN_Y + sy * (PCB_HOLE_DY / 2)
            standoffs.append(cyl(7.6, PCB_STANDOFF_H).translate([px, py, BASE_THICK]))
            pilots.append(cyl(M3_PILOT_D, PCB_STANDOFF_H + 1.5).translate([px, py, BASE_THICK - 0.5]))

    # 4x recessed rubber-foot pockets on bottom face (10 mm dia x 1.2 mm deep)
    feet = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            feet.append(
                cyl(10.4, 1.3).translate([
                    sx * (OUTER_W / 2 - 12.0),
                    sy * (OUTER_D / 2 - 12.0),
                    -0.1,
                ])
            )

    # 4x corner base-to-shell M3 mounting holes (through bottom)
    case_holes = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            hx = sx * (OUTER_W / 2 - 6.5)
            hy = sy * (OUTER_D / 2 - 6.5)
            case_holes.append(cyl(M3_CLEAR_D, BASE_THICK + 4.0).translate([hx, hy, -0.5]))
            case_holes.append(cyl(M3_CB_D, 2.2).translate([hx, hy, -0.1]))

    solid = base + rim + m3d.Manifold.batch_boolean(standoffs, m3d.OpType.Add)
    cuts = pilots + feet + case_holes
    return solid - m3d.Manifold.batch_boolean(cuts, m3d.OpType.Add)


def build_top_shell() -> m3d.Manifold:
    """Angled 18 deg shell holding Presto (#1865904), DuPPa V2.1, and 4x left-side DIN ports."""
    back_h = FRONT_H + OUTER_D * math.tan(TILT_RAD)

    front_block = extrude_rounded(OUTER_W, OUTER_D, CORNER_R, FRONT_H)
    back_lip = (
        extrude_rounded(OUTER_W, 10.0, CORNER_R * 0.6, 5.0)
        .rotate([TILT_DEG, 0, 0])
        .translate([0, OUTER_D / 2 - 5.0, back_h - 5.0])
    )
    outer = m3d.Manifold.batch_hull([front_block, back_lip])

    # Hollow interior for 99 x 99 mm picoMIDI V1.1 + Pi Pico WH + Qw/ST wiring
    inner_front = extrude_rounded(OUTER_W - 2 * WALL, OUTER_D - 2 * WALL, CORNER_R - 2.0, FRONT_H - WALL)
    inner_back = (
        extrude_rounded(OUTER_W - 2 * WALL, 8.0, CORNER_R * 0.5, 4.0)
        .rotate([TILT_DEG, 0, 0])
        .translate([0, OUTER_D / 2 - WALL - 4.0, back_h - WALL - 4.0])
    )
    cavity = m3d.Manifold.batch_hull([inner_front, inner_back]).translate([0, 0, -0.2])

    cuts = [cavity]

    # 4x 5-pin DIN MIDI cutouts on the LEFT wall at exact 18 / 39 / 60 / 81 mm spacing
    for dy in DIN_OFFSETS_Y:
        din = (
            cyl(DIN_HOLE_D, WALL + 8.0)
            .rotate([0, 90, 0])
            .translate([-OUTER_W / 2 - 2.0, PCB_ORIGIN_Y + dy, DIN_CENTER_Z - BASE_THICK])
        )
        cuts.append(din)

    # Rear power / USB-C slot (for Presto 5V USB-C + Pico WH / 12V jack access)
    rear_slot = m3d.Manifold.cube([REAR_SLOT_W, WALL + 10.0, REAR_SLOT_H], center=True).translate([
        24.0,
        OUTER_D / 2,
        12.0,
    ])
    cuts.append(rear_slot)

    # Presto Screen Case (#1865904) rear 38 x 40 mm M3 holes on sloped top deck (left-centered)
    presto_cx = -16.0
    z_deck = FRONT_H + (OUTER_D / 2) * math.tan(TILT_RAD)
    for mx in (-PRESTO_DX / 2, PRESTO_DX / 2):
        for my in (-PRESTO_DY / 2, PRESTO_DY / 2):
            hole = cyl(M3_CLEAR_D, 40.0).translate([mx, my, -20.0])
            cuts.append(hole.rotate([TILT_DEG, 0, 0]).translate([presto_cx, 0.0, z_deck]))

    # Center cable relief hole behind Presto Qw/ST & USB-C
    cuts.append(
        extrude_rounded(22.0, 18.0, 4.0, 40.0)
        .translate([0, 0, -20.0])
        .rotate([TILT_DEG, 0, 0])
        .translate([presto_cx, 0.0, z_deck])
    )

    # DuPPa I2C Encoder V2.1 (right sloped wing) — 7.5 mm bushing hole + knob clearance
    enc_cx = OUTER_W / 2 - 24.0
    enc_hole = cyl(ENC_HOLE_D, 40.0).translate([0, 0, -20.0])
    enc_flat = cyl(20.0, 3.0).translate([0, 0, -0.5])
    cuts.append((enc_hole + enc_flat).rotate([TILT_DEG, 0, 0]).translate([enc_cx, -4.0, z_deck]))

    # Trim cleanly flat at Z=0 so shell prints flat on Bambu bed without supports
    trim = m3d.Manifold.cube([OUTER_W + 40, OUTER_D + 40, 200.0], center=True).translate([0, 0, 100.0])
    shell = (outer - m3d.Manifold.batch_boolean(cuts, m3d.OpType.Add)) ^ trim
    return shell


def save_stl(solid: m3d.Manifold, name: str) -> None:
    mesh_data = solid.to_mesh()
    verts = np.asarray(mesh_data.vert_properties)[:, :3]
    faces = np.asarray(mesh_data.tri_verts)
    tm = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    out = OUT_DIR / name
    tm.export(out)
    ext = tm.extents
    print(f"{name}: watertight={tm.is_watertight}, tris={len(tm.faces)}, size={ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.1f} mm")


if __name__ == "__main__":
    save_stl(build_top_shell(), "synth_console_top.stl")
    save_stl(build_base_tray(), "synth_console_base.stl")
