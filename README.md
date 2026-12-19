# Presto Jam (Pimoroni Presto + MIDIMuso picoMIDI V1.1)

Complete software, hardware, wiring, and 3D-printable enclosure kit to turn a **Pimoroni Presto (no-stand)**, **DuPPa I2C Encoder V2.1**, and **MIDIMuso picoMIDI V1.1 (Pi Pico WH)** into a router-free generative MIDI song-starter and clock hub for hardware synths.

## Render Mockups

![All-in-One Synth Console Render](docs/renders/01-all-in-one-console.jpg)

| Presto + Clear Frosted RGB Encoder Dock | Early Cockpit Wedge + LED Plinth Concept |
| :---: | :---: |
| ![Presto RGB Encoder Dock](docs/renders/02-presto-rgb-encoder-dock.jpg) | ![Cockpit Wedge Concept](docs/renders/03-cockpit-wedge-concept.jpg) |

## Architecture

```mermaid
flowchart LR
    MIDI["Hardware Synths\n(Nord Stage 3 / Korg Minilogue / Osmose)"] -->|"5-pin DIN MIDI\n(24 PPQN Clock)"| OPTO["6N137 / H11L1\nOpto-Isolator"]
    OPTO -->|"3.3V UART\n(GPIO 16)"| ESP["ESP32 Bridge\n(C++ / FastLED)"]
    ESP -->|"3.3V→5V Shifter\n(GPIO 4)"| LEDS["10×10 WS2811\n12V LED Grid"]
    ESP <-->|"Wi-Fi UDP\nPort 8888"| PRESTO["Pimoroni Presto\n(480×480 Touch + 7× RGB Halo)"]
    PSU["12V 5–6A PSU"] --> LEDS
    PSU --> BUCK["12V→5V Buck\n(3A+)"]
    BUCK --> ESP
    BUCK -->|"Right-Angle USB-C"| PRESTO
```

### Why This Split Works
- **ESP32 (C++):** Handles hard real-time 24 PPQN MIDI timing (zero garbage-collection jitter) and 60 FPS refresh on the 100 WS2811 LEDs.
- **Presto (MicroPython):** Renders the crisp 480×480 capacitive touch UI (`CLOCK`, `GRID`, `CARD`), pulses the 7 rear SK6812 RGB LEDs on every beat, loads setlist cards from microSD, and syncs live state over UDP.

---

## Project Files

| File | Purpose |
| :--- | :--- |
| `jam_companion.py` | Presto MicroPython app (`CLOCK`, `GRID` + brightness slider, `CARD` + SD loader, non-blocking UDP bridge) |
| `jam_cards.json` | Starter song/patch cheat-cards (drop onto `/sd/jam_cards.json` on a FAT32 microSD card) |
| `auto_boot_main.py` | Optional auto-boot launcher (rename to `main.py` on Presto when ready) |
| `esp32_plinth_bridge/esp32_plinth_bridge.ino` | ESP32 Arduino sketch (DIN MIDI IN, FastLED 10×10 matrix, bidirectional UDP bridge) |
| `enclosure/plinth_dock.scad` | Parametric OpenSCAD **18° magnetic cockpit wedge** + **MDF flush plate** for Printables case `#1865904` |
| `enclosure/README.md` | Print settings & fastener checklist |

---

## Bill of Materials (Core Upgrade)

- **Pimoroni Presto (no-stand)** + **Printables #1865904** case (multi-material transparent light-pipe variant recommended)
- **ESP32 dev board** (ESP32-WROOM / DevKit V1)
- **100× 12V WS2811 diffused bullet pixels** (12 mm diameter, serpentine 10×10 grid)
- **12V 5A–6A DC power supply** (with inline fuse) + **12V→5V 3A+ buck converter**
- **74AHCT125** (or similar 3.3V→5V logic level shifter) + **330 Ω** data resistor
- **6N137** (or **H11L1**) opto-isolator + **220 Ω** resistor + **1N4148** diode + **5-pin DIN MIDI IN** jack *(optional: second DIN jack for MIDI THRU)*
- **8× neodymium disc magnets (8 × 3 mm)**, **4× M3 × 10 mm screws**, **4× M4 × 20 mm wood screws**
- **Right-angle USB-C power cable** (feeds Presto through the MDF cutout)
- Optional: **microSD card** formatted **FAT32 (MBR)** + **Qw/ST I²C RGB rotary encoder**

---

## Wiring Notes

### Opto-Isolated DIN MIDI IN (5-pin DIN)
- DIN Pin 4 → **220 Ω resistor** → Opto-isolator LED Anode
- DIN Pin 5 → Opto-isolator LED Cathode (with **1N4148** diode reverse-parallel across pins for protection)
- DIN Pin 2 → Shield/GND **only** (never tie MIDI source ground directly to ESP32 GND)
- Opto-isolator output → **ESP32 GPIO 16 (`Serial2 RX`)** with 10k pull-up to 3.3V (if open-collector)

### 10×10 WS2811 12V Grid
- Drill **12 mm holes** in an even 10×10 layout across the play zone, leaving a **~12–14 cm front margin** for the Presto dock and wrist rest.
- Wire in a **serpentine** pattern (set `SERPENTINE = true` in `esp32_plinth_bridge.ino`).
- Inject 12V power at **both ends** (pixel 0 and pixel 99) if you notice yellowing at high brightness.
- **Common GND** between the 12V PSU, buck converter, ESP32, and level shifter.

---

## Software Setup

### 1. Presto Wi-Fi / UDP (optional — works offline too!)
In the Presto's existing `secrets.py`, you can optionally add:
```python
PLINTH_IP = "255.255.255.255"  # or your ESP32's static IP
PLINTH_PORT = 8888
```
Top-bar clock badge status:
- **`MIDI`** (green) — locked to live 5-pin DIN MIDI clock from ESP32
- **`SYNC`** (cyan) — connected to ESP32 running internal fallback clock
- **`INT`** (white/amber) — standalone Presto mode

### 2. SD Card Jam Cards
Format your microSD card as **FAT32 (MBR)**, copy `jam_cards.json` to the root (`/sd/jam_cards.json`), and edit your song names, BPMs, keys, synth patch notes, and default grid modes freely! The **`CARD`** tab badge turns **`SD`** (green) once loaded.

### 3. ESP32 Sketch
1. Open `esp32_plinth_bridge/esp32_plinth_bridge.ino` in Arduino IDE.
2. Install **FastLED** and **ArduinoJson (v7)** from Library Manager.
3. Fill in `WIFI_SSID` and `WIFI_PASSWORD`, select your ESP32 board, and upload.

---

## Bench-Test Checklist (Before Cutting MDF)
1. Power the ESP32 + 10-pixel test strip via 12V + buck converter; verify clean boot and Serial Monitor IP address.
2. Send MIDI clock from **Korg Minilogue** or **Nord Stage 3** into the opto-isolated DIN IN; verify BPM locks smoothly.
3. Power the **Presto** over Wi-Fi; confirm top-bar badge switches to **`MIDI`**, rear RGBs flash in sync, and **`GRID`** mode/brightness buttons update the ESP32 LEDs live.
4. Dry-fit the printed **#1865904** case + **`plinth_dock.scad`** wedge with magnets (double-check polarity before gluing!).
5. Drill the 80 × 80 cm MDF tabletop, route the USB-C pass-through slot, mount the flush plate, and drop the Presto wedge into place!
