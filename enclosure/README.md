# 3D-Printable Plinth Dock & Cockpit Wedge

Pairs directly with Alex McIntyre's **Presto Screen Case** (`https://www.printables.com/model/1865904-presto-screen-case/files`) using its rear **`38 mm (H) × 40 mm (V)` M3 mounting pattern**.

## Recommended Print Order
1. **From Printables #1865904:** Print the **multi-material transparent light-pipe** variant so the Presto's 7 rear SK6812 RGB LEDs glow around the perimeter on every beat.
2. **From `plinth_dock.scad`:**
   - Open in OpenSCAD (free) -> set `part = "wedge"` -> Render (`F6`) -> Export STL.
   - Set `part = "flush_plate"` -> Render (`F6`) -> Export STL.
   - Set `with_encoder = false` if you don't want the right-side Qw/ST EC11 rotary encoder hole.

## Print Settings
- **Material:** Matte black PETG or PLA+
- **Layer height:** 0.20 mm
- **Walls:** 3–4 perimeters
- **Infill:** 20% gyroid
- **Supports:** None needed if oriented flat on the bottom face (check overhang inside the M3 counterbores before slicing).

## Hardware Checklist
- 4× **M3 × 10 mm** socket-cap screws (mount Presto case `#1865904` to the wedge's `38 × 40 mm` holes)
- 8× **8 × 3 mm neodymium disc magnets** (4 in wedge bottom, 4 in flush plate — **check polarity before gluing!**)
- 4× **#6 / M4 × 20 mm** countersunk wood screws (anchor flush plate to the 18 mm MDF tabletop)
- 1× **Right-angle USB-C cable** (feeds 5V from the plinth's 12V→5V buck converter into the Presto)
- Optional: 1× **Pimoroni RGB Encoder Breakout (Qw/ST)** or EC11 I²C rotary encoder + short Qw/ST cable
