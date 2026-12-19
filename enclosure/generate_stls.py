"""Generate watertight, Bambu-ready STL meshes matching plinth_dock.scad."""

import math
from pathlib import Path
import numpy as np
import manifold3d as m3d
import trimesh

OUT_DIR = Path(__file__).parent

# Exact shared parameters from plinth_dock.scad
MOUNT_DX = 38.0
MOUNT_DY = 40.0
M3_D = 3.4
M3_CB_D = 6.4

TILT_DEG = 18.0
TILT_RAD = math.radians(TILT_DEG)
WEDGE_W = 96.0
WEDGE_D = 82.0
BASE_H = 14.0
CORNER_R = 6.0

ENC_HOLE_D = 7.5
ENC_EXT_W = 36.0  # Widened for 25x25 mm DuPPa I2C Encoder V2.1 PCB + connector clearance

MAG_D = 8.2
MAG_H = 3.2
MAG_INSET_X = 12.0
MAG_INSET_Y = 12.0

PLATE_H = 5.0
WOOD_SCREW_D = 4.2
WOOD_CB_D = 8.0

SLOT_W = 24.0
SLOT_D = 16.0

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


def cyl(d: float, h: float, d_top: float | None = None) -> m3d.Manifold:
    r1 = d / 2
    r2 = r1 if d_top is None else d_top / 2
    return m3d.Manifold.cylinder(h, r1, r2, SEGMENTS)


def magnet_pockets(w: float, d: float, z_pos: float) -> m3d.Manifold:
    pockets = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            p = cyl(MAG_D, MAG_H + 0.1).translate([
                sx * (w / 2 - MAG_INSET_X),
                sy * (d / 2 - MAG_INSET_Y),
                z_pos,
            ])
            pockets.append(p)
    return m3d.Manifold.batch_boolean(pockets, m3d.OpType.Add)


def build_wedge(with_encoder: bool) -> m3d.Manifold:
    total_w = WEDGE_W + (ENC_EXT_W if with_encoder else 0.0)
    screen_cx = (-ENC_EXT_W / 2) if with_encoder else 0.0
    back_h = BASE_H + WEDGE_D * math.tan(TILT_RAD)

    # Outer wedge hull: front base slab + raised back edge tilted at 18 deg
    front_block = extrude_rounded(total_w, WEDGE_D, CORNER_R, BASE_H)
    back_lip = (
        extrude_rounded(total_w, 8.0, CORNER_R * 0.6, 4.0)
        .rotate([TILT_DEG, 0, 0])
        .translate([0, WEDGE_D / 2 - 4.0, back_h - 4.0])
    )
    body = m3d.Manifold.batch_hull([front_block, back_lip])

    cuts = []
    # Hollow interior cavity for USB-C right-angle plug & Qw/ST wires
    cavity = extrude_rounded(total_w - 24.0, WEDGE_D - 24.0, 5.0, BASE_H + 18.0).translate([0, -2.0, -0.1])
    cuts.append(cavity)

    # Open bottom cable slot aligned with flush_plate
    slot = m3d.Manifold.cube([SLOT_W + 16.0, SLOT_D + 16.0, 20.0], center=True).translate([0, -4.0, 0.0])
    cuts.append(slot)

    # 4x bottom magnet pockets
    cuts.append(magnet_pockets(total_w, WEDGE_D, -0.05))

    # Rear angled 38 x 40 mm M3 mounting holes + counterbores + center cable relief
    z_mount = BASE_H + (WEDGE_D / 2 - 2.0) * math.tan(TILT_RAD)
    for mx in (-MOUNT_DX / 2, MOUNT_DX / 2):
        for my in (-MOUNT_DY / 2, MOUNT_DY / 2):
            hole = cyl(M3_D, 40.0).translate([mx, my, -20.0])
            cb = cyl(M3_CB_D, 14.0).translate([mx, my, -16.0])
            placed = (hole + cb).rotate([TILT_DEG, 0, 0]).translate([screen_cx, -2.0, z_mount])
            cuts.append(placed)

    relief = (
        extrude_rounded(18.0, 16.0, 3.0, 36.0)
        .translate([0, 0, -18.0])
        .rotate([TILT_DEG, 0, 0])
        .translate([screen_cx, -2.0, z_mount])
    )
    cuts.append(relief)

    # Optional side-mount EC11 Qw/ST rotary encoder cutout centered on right wing (+WEDGE_W/2)
    if with_encoder:
        z_enc = BASE_H + (WEDGE_D / 2) * math.tan(TILT_RAD)
        enc_hole = cyl(ENC_HOLE_D, 40.0).translate([0, 0, -20.0])
        knob_clear = cyl(21.0, 4.0).translate([0, 0, -1.0])
        cuts.append((enc_hole + knob_clear).rotate([TILT_DEG, 0, 0]).translate([WEDGE_W / 2, 0, z_enc]))

    result = body - m3d.Manifold.batch_boolean(cuts, m3d.OpType.Add)
    # Trim cleanly flat at Z=0 so bottom face sits 100% flat on the Bambu build plate
    trim = m3d.Manifold.cube([total_w + 20, WEDGE_D + 20, 200.0], center=True).translate([0, 0, 100.0])
    return result ^ trim


def build_flush_plate(with_encoder: bool) -> m3d.Manifold:
    plate_w = WEDGE_W + (ENC_EXT_W if with_encoder else 0.0)
    body = extrude_rounded(plate_w, WEDGE_D, CORNER_R, PLATE_H)

    cuts = []
    # Center cable pass-through slot
    cuts.append(extrude_rounded(SLOT_W, SLOT_D, 4.0, PLATE_H + 0.4).translate([0, -4.0, -0.2]))
    # 4x top magnet pockets
    cuts.append(magnet_pockets(plate_w, WEDGE_D, PLATE_H - MAG_H + 0.05))
    # 4x countersunk MDF wood screw holes
    for sx in (-1, 1):
        for sy in (-1, 1):
            tx = sx * (plate_w / 2 - 28.0)
            ty = sy * (WEDGE_D / 2 - 14.0)
            cuts.append(cyl(WOOD_SCREW_D, PLATE_H + 0.4).translate([tx, ty, -0.2]))
            cuts.append(cyl(WOOD_SCREW_D, 2.4, d_top=WOOD_CB_D).translate([tx, ty, PLATE_H - 2.2]))

    return body - m3d.Manifold.batch_boolean(cuts, m3d.OpType.Add)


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
    save_stl(build_wedge(with_encoder=True), "plinth_cockpit_wedge.stl")
    save_stl(build_flush_plate(with_encoder=True), "plinth_flush_plate.stl")
    save_stl(build_wedge(with_encoder=False), "plinth_cockpit_wedge_no_encoder.stl")
    save_stl(build_flush_plate(with_encoder=False), "plinth_flush_plate_no_encoder.stl")
