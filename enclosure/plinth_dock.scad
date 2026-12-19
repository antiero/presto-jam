// Synth Plinth Dock & Cockpit Wedge for Pimoroni Presto
// Designed to bolt directly onto Printables #1865904 ("Presto Screen Case")
// using its rear 38 mm (H) x 40 mm (V) M3 mounting pattern.
//
// Export instructions (OpenSCAD):
//   1. Set part = "wedge";       Render (F6) -> Export STL
//   2. Set part = "flush_plate"; Render (F6) -> Export STL
//   Print in PETG or PLA+, 0.2 mm layer height, 3-4 perimeters, 20% gyroid infill.

// ================= SELECT PART =================
part = "both";          // "wedge", "flush_plate", or "both"
with_encoder = true;    // Side-mount cutout for optional Qw/ST I2C rotary encoder

// ================= PARAMETERS ==================
// Presto Screen Case (#1865904) rear M3 hole spacing
mount_dx = 38.0;
mount_dy = 40.0;
m3_d     = 3.4;         // M3 clearance hole
m3_cb_d  = 6.4;         // M3 socket-cap head clearance

// Cockpit wedge geometry
tilt_deg  = 18;         // Ideal viewing angle seated at Nord Stage 3
wedge_w   = 96.0;       // Matches Presto screen case width nicely
wedge_d   = 82.0;       // Front-to-back footprint on MDF plinth
base_h    = 14.0;       // Front lip thickness above magnets
wall      = 3.2;        // Structural wall thickness
corner_r  = 6.0;

// Encoder (Pimoroni RGB illuminated rotary encoder on DuPPa I2C Encoder V2.1, 25x25 mm PCB)
enc_hole_d = 7.5;
enc_ext_w  = 36.0;      // Widened right wing for 25x25 mm DuPPa PCB + JST/header clearance

// Magnets (4x 8mm x 3mm neodymium discs, press-fit with drop of CA glue)
mag_d     = 8.2;
mag_h     = 3.2;
mag_inset_x = 12.0;
mag_inset_y = 12.0;

// MDF Flush Base Plate
plate_w   = wedge_w + (with_encoder ? enc_ext_w : 0);
plate_d   = wedge_d;
plate_h   = 5.0;        // Thin top plate; route a 5mm recess into 18mm MDF
wood_screw_d  = 4.2;    // #6 / M4 wood screw clearance
wood_cb_d     = 8.0;

// Pass-through slot for USB-C + Qw/ST cables
slot_w = 24.0;
slot_d = 16.0;

$fn = 48;

// ================= HELPERS =====================
module rounded_rect_2d(w, d, r) {
    offset(r = r)
        square([w - 2*r, d - 2*r], center = true);
}

module magnet_pockets(w, d, z_pos) {
    for (sx = [-1, 1], sy = [-1, 1]) {
        translate([
            sx * (w/2 - mag_inset_x),
            sy * (d/2 - mag_inset_y),
            z_pos
        ])
        cylinder(d = mag_d, h = mag_h + 0.1);
    }
}

// ================= PART 1: COCKPIT WEDGE =================
module cockpit_wedge() {
    total_w = wedge_w + (with_encoder ? enc_ext_w : 0);
    screen_center_x = with_encoder ? -enc_ext_w/2 : 0;

    // Back plate height derived from tilt angle
    back_h = base_h + wedge_d * tan(tilt_deg);

    difference() {
        // Outer wedge body
        hull() {
            linear_extrude(height = base_h)
                rounded_rect_2d(total_w, wedge_d, corner_r);
            translate([0, wedge_d/2 - 4, back_h - 4])
                rotate([tilt_deg, 0, 0])
                linear_extrude(height = 4)
                rounded_rect_2d(total_w, 8, corner_r * 0.6);
        }

        // Hollow interior cavity for USB-C right-angle plug & Qw/ST wires
        translate([0, -2, -0.1])
            linear_extrude(height = base_h + 18)
            rounded_rect_2d(total_w - 24, wedge_d - 24, 5);

        // Open bottom cable slot aligned with flush_plate
        translate([0, -4, -0.2])
            cube([slot_w + 16, slot_d + 16, 20], center = true);

        // 4x bottom magnet pockets (aligned with flush_plate)
        magnet_pockets(total_w, wedge_d, -0.05);

        // Rear angled face mount holes: 38 x 40 mm M3 pattern for Presto case #1865904
        // Note: positioned along the sloped top deck so the case rests cleanly on top
        translate([screen_center_x, -2, base_h + (wedge_d/2 - 2) * tan(tilt_deg)])
            rotate([tilt_deg, 0, 0]) {
                for (mx = [-mount_dx/2, mount_dx/2], my = [-mount_dy/2, mount_dy/2]) {
                    translate([mx, my, -14]) {
                        cylinder(d = m3_d, h = 28);
                        // Bottom counterbore for inserting M3 screws from inside cavity
                        translate([0, 0, -4])
                            cylinder(d = m3_cb_d, h = 11);
                    }
                }
                // Center cable relief opening behind Presto Qw/ST port
                translate([0, 0, -14])
                    linear_extrude(height = 28)
                    rounded_rect_2d(18, 16, 3);
            }

        // Optional Qw/ST I2C rotary encoder mount on right sloped wing
        // Screen spans [-total_w/2 .. total_w/2 - enc_ext_w]; wing center is +wedge_w/2
        if (with_encoder) {
            translate([wedge_w/2, 0, base_h + (wedge_d/2) * tan(tilt_deg)])
                rotate([tilt_deg, 0, 0]) {
                    translate([0, 0, -16])
                        cylinder(d = enc_hole_d, h = 32);
                    // Anti-rotation recess for EC11 tab / knob clearance
                    translate([0, 0, -1])
                        cylinder(d = 21.0, h = 3);
                }
        }
    }
}

// ================= PART 2: MDF FLUSH BASE PLATE =================
module flush_plate() {
    difference() {
        linear_extrude(height = plate_h)
            rounded_rect_2d(plate_w, plate_d, corner_r);

        // Center cable pass-through hole (USB-C + Qw/ST down into 18mm MDF)
        translate([0, -4, -0.1])
            linear_extrude(height = plate_h + 0.2)
            rounded_rect_2d(slot_w, slot_d, 4);

        // 4x matching top magnet pockets
        magnet_pockets(plate_w, plate_d, plate_h - mag_h + 0.05);

        // 4x countersunk MDF mounting screw holes (inset inside magnet ring)
        for (sx = [-1, 1], sy = [-1, 1]) {
            translate([sx * (plate_w/2 - 28), sy * (plate_d/2 - 14), -0.1]) {
                cylinder(d = wood_screw_d, h = plate_h + 0.2);
                translate([0, 0, plate_h - 2.2])
                    cylinder(d1 = wood_screw_d, d2 = wood_cb_d, h = 2.4);
            }
        }
    }
}

// ================= RENDER =================
if (part == "wedge") {
    cockpit_wedge();
} else if (part == "flush_plate") {
    flush_plate();
} else {
    translate([-plate_w * 0.6, 0, 0]) cockpit_wedge();
    translate([ plate_w * 0.6, 0, 0]) flush_plate();
}
