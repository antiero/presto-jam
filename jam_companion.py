# ICON timer
# NAME Jam Synth
# DESC Synth plinth MIDI clock, 10x10 WLED preview, UDP bridge & jam cards

import json
import math
import socket
import time

import machine
import network
import sdcard
import uos
from picovector import ANTIALIAS_X4, PicoVector, Polygon, Transform
from presto import Buzzer, Presto

# --- Hardware Init (full 480x480 resolution) ---
presto = Presto(full_res=True, ambient_light=False)
display = presto.display
touch = presto.touch

WIDTH, HEIGHT = display.get_bounds()  # 480, 480
CX = WIDTH // 2
CY = HEIGHT // 2

try:
    presto.auto_ambient_leds(False)
except Exception:
    pass
presto.set_backlight(0.9)

# Built-in piezo buzzer (GPIO 43) for optional audible metronome click
buzzer = Buzzer(43)
buzzer.set_tone(-1)
buzzer_off_ms = 0

# --- Color Palette (matched to Mackie DLZ + Nord Stage 3 + Osmose) ---
BG          = display.create_pen(10, 11, 16)
SURFACE     = display.create_pen(20, 23, 33)
SURFACE_HI  = display.create_pen(32, 37, 54)
BORDER      = display.create_pen(48, 55, 78)
WHITE       = display.create_pen(242, 245, 252)
MUTED       = display.create_pen(128, 138, 165)
DIM         = display.create_pen(58, 65, 88)

NORD_RED    = display.create_pen(255, 48, 72)
NORD_RED_DK = display.create_pen(92, 18, 28)
CYAN        = display.create_pen(0, 224, 255)
CYAN_DK     = display.create_pen(12, 72, 92)
AMBER       = display.create_pen(255, 184, 48)
MAGENTA     = display.create_pen(218, 72, 255)
GREEN       = display.create_pen(46, 226, 134)

# --- Vector Font Setup (X4 = smooth edges at ~4x faster FPS than X16/BEST) ---
vector = PicoVector(display)
vector.set_antialiasing(ANTIALIAS_X4)
vector.set_font("Roboto-Medium.af", 32)
vector.set_font_letter_spacing(100)
vector.set_font_word_spacing(100)
vector.set_transform(Transform())

# Precomputed unit circle table (72 steps = 5 deg) for fast smooth arcs
SEGMENTS = 72
COS_T = [math.cos(math.radians(i * 5 - 90)) for i in range(SEGMENTS + 1)]
SIN_T = [math.sin(math.radians(i * 5 - 90)) for i in range(SEGMENTS + 1)]

# --- Presets / Jam Cheat-Cards (auto-overridden by /sd/jam_cards.json if present) ---
JAM_CARDS = [
    {
        "title": "NEON MIDNIGHT",
        "bpm": 120.0,
        "key": "F minor",
        "mode": 0,  # PULSE
        "notes": [
            ("NORD", "Warm EP + Soft Pad"),
            ("KORG", "Detuned Saw Bass (LPF)"),
            ("OSMO", "Glass Harp Arp  [MPE]"),
            ("DLZ ", "Hall Rev 30%  |  Tape"),
        ],
    },
    {
        "title": "ANALOG DRIFT",
        "bpm": 96.0,
        "key": "D dorian",
        "mode": 3,  # WARM
        "notes": [
            ("NORD", "Rhodes Mk1 + Tremolo"),
            ("KORG", "Sub Pulse  (Sync Off)"),
            ("OSMO", "Bowed Cello Expressive"),
            ("DLZ ", "Slap Delay  |  Warmth"),
        ],
    },
    {
        "title": "WAREHOUSE 128",
        "bpm": 128.0,
        "key": "A minor",
        "mode": 1,  # SEQ
        "notes": [
            ("NORD", "Clavinet + Brass Stab"),
            ("KORG", "Acid Pluck  (Res 70%)"),
            ("OSMO", "Glide Lead  (Bend +12)"),
            ("DLZ ", "Tight Comp  |  Sidech."),
        ],
    },
    {
        "title": "SOLAR WAVE",
        "bpm": 110.0,
        "key": "C major",
        "mode": 2,  # WAVE
        "notes": [
            ("NORD", "Bright Piano + Shimmer"),
            ("KORG", "Fifths Pad  (Chorus)"),
            ("OSMO", "Bell Plucks  (Aftert.)"),
            ("DLZ ", "Wide Stereo  |  Clean"),
        ],
    },
]

GRID_MODES = ["PULSE", "SEQ", "WAVE", "WARM"]
VIEWS = ["CLOCK", "RND"]

# --- Generative RND Synth State (synced to picoMIDI V1.1) ---
RND_KEYS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
RND_SCALES = ["minor", "dorian", "major", "phrygian", "pent"]
rnd_enabled = True
rnd_key = "F"
rnd_scale = "minor"
rnd_pulses = [5, 3, 7]
rnd_muted = [False, False, False]
rnd_locked = [False, False, False]
rnd_step = 0
rnd_flash = 0

# --- Optional SD Card Mount & Jam Card Loader ---
sd_mounted = False
cards_source = "FLASH"


def try_load_sd_cards():
    global sd_mounted, cards_source, JAM_CARDS
    try:
        sd_spi = machine.SPI(
            0,
            sck=machine.Pin(34, machine.Pin.OUT),
            mosi=machine.Pin(35, machine.Pin.OUT),
            miso=machine.Pin(36, machine.Pin.OUT),
        )
        sd = sdcard.SDCard(sd_spi, machine.Pin(39))
        uos.mount(sd, "/sd")
        sd_mounted = True
    except OSError:
        sd_mounted = False
        return

    try:
        with open("/sd/jam_cards.json", "r") as f:
            data = json.load(f)
        if isinstance(data, list) and len(data) > 0:
            JAM_CARDS = data
            cards_source = "SD"
    except OSError:
        cards_source = "SD*"
    except Exception:
        cards_source = "ERR"


try_load_sd_cards()

# --- Wi-Fi / UDP Plinth Bridge (direct SynthPlinth-MIDI hotspot default!) ---
# Set FORCE_AP = False in secrets.py only when you want home Wi-Fi (e.g. OTA/updates).
UDP_PORT = 8888
PLINTH_IP = "192.168.4.1"
AP_SSID = "SynthPlinth-MIDI"
AP_PASSWORD = "synthplinth1"
FORCE_AP = True
try:
    import secrets  # type: ignore
    PLINTH_IP = getattr(secrets, "PLINTH_IP", PLINTH_IP)
    UDP_PORT = getattr(secrets, "PLINTH_PORT", UDP_PORT)
    AP_SSID = getattr(secrets, "AP_SSID", AP_SSID)
    AP_PASSWORD = getattr(secrets, "AP_PASSWORD", AP_PASSWORD)
    FORCE_AP = getattr(secrets, "FORCE_AP", FORCE_AP)
except Exception:
    pass

udp_sock = None
esp_seen_ms = -10000
midi_locked = False


def _connect_sta(wlan, ssid, password, timeout_ms=7000):
    try:
        wlan.disconnect()
    except Exception:
        pass
    wlan.active(True)
    wlan.connect(ssid, password or "")
    t0 = time.ticks_ms()
    while not wlan.isconnected() and time.ticks_diff(time.ticks_ms(), t0) < timeout_ms:
        time.sleep_ms(120)
    return wlan.isconnected()


def init_udp():
    global udp_sock, PLINTH_IP
    try:
        wlan = network.WLAN(network.STA_IF)
        connected = False
        if not FORCE_AP:
            if wlan.active() and wlan.isconnected():
                connected = True
            else:
                try:
                    import secrets  # type: ignore
                    ssid = getattr(secrets, "WIFI_SSID", None)
                    pw = getattr(secrets, "WIFI_PASSWORD", None)
                    if ssid:
                        connected = _connect_sta(wlan, ssid, pw, 7000)
                except Exception:
                    connected = False

        # Automatic direct-hotspot fallback when home Wi-Fi isn't available (or FORCE_AP=True)
        if not connected:
            if _connect_sta(wlan, AP_SSID, AP_PASSWORD, 9000):
                connected = True
                PLINTH_IP = "192.168.4.1"

        if connected:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(("0.0.0.0", UDP_PORT))
            s.setblocking(False)
            udp_sock = s
    except Exception:
        udp_sock = None


def send_plinth_cmd(payload):
    if udp_sock is None:
        return
    try:
        msg = json.dumps(payload).encode("utf-8")
        udp_sock.sendto(msg, (PLINTH_IP, UDP_PORT))
    except Exception:
        pass


init_udp()

# --- Optional DuPPa I2C Encoder V2.1 on Qw/ST (I2C0: SDA=40, SCL=41) ---
duppa_i2c = None
duppa_addr = None
duppa_online = False
duppa_retry_ms = 0
REG_GCONF = 0x00
REG_ESTATUS = 0x05
REG_RLED = 0x18
REG_GLED = 0x19
REG_BLED = 0x1A
EST_PUSHP = 0x02
EST_RINC = 0x08
EST_RDEC = 0x10


def init_duppa():
    global duppa_i2c, duppa_addr, duppa_online
    try:
        i2c = machine.I2C(0, sda=machine.Pin(40), scl=machine.Pin(41), freq=100000)
        # Full-range probe (0x00..0x77) because i2c.scan() skips 0x00..0x07!
        found = []
        for a in range(0x00, 0x78):
            try:
                i2c.writeto(a, b"")
                found.append(a)
                break
            except OSError:
                pass
        if found:
            addr = found[0]
            # Enable RGB encoder mode (GCONF bit 5 = 0x20)
            i2c.writeto_mem(addr, REG_GCONF, bytes([0x20]))
            duppa_i2c = i2c
            duppa_addr = addr
            duppa_online = True
        else:
            duppa_i2c = None
            duppa_addr = None
            duppa_online = False
    except Exception:
        duppa_i2c = None
        duppa_addr = None
        duppa_online = False


def duppa_set_rgb(r, g, b):
    global duppa_online
    if not duppa_online or duppa_i2c is None or duppa_addr is None:
        return
    try:
        duppa_i2c.writeto_mem(duppa_addr, REG_RLED, bytes([r & 0xFF, g & 0xFF, b & 0xFF]))
    except Exception:
        duppa_online = False


def do_tap_tempo():
    global bpm, phase, tap_times, sync_flash, tap_step
    now = time.ticks_ms()
    if tap_times and time.ticks_diff(now, tap_times[-1]) > 2200:
        tap_times = []
        tap_step = 0
    else:
        tap_step = (tap_step + 1) % 4
    tap_times.append(now)
    if len(tap_times) > 4:
        tap_times = tap_times[-4:]
    if len(tap_times) >= 2:
        intervals = [time.ticks_diff(tap_times[i], tap_times[i - 1]) for i in range(1, len(tap_times))]
        avg_ms = sum(intervals) / len(intervals)
        if avg_ms > 200:
            bpm = max(40.0, min(220.0, round(60000.0 / avg_ms, 1)))
            send_plinth_cmd({"cmd": "set", "bpm": bpm})
    sync_flash = 6
    phase = 0.0


def trigger_rnd_roll():
    global rnd_key, rnd_scale, rnd_flash, sync_flash
    import random
    # Roll a fresh key/scale only if no track is locked
    if not any(rnd_locked):
        root_idx = random.randint(0, 11)
        rnd_key = RND_KEYS[root_idx]
        rnd_scale = random.choice(RND_SCALES)
    else:
        root_idx = RND_KEYS.index(rnd_key) if rnd_key in RND_KEYS else 5
    unlocked = [i for i in range(3) if not rnd_locked[i]]
    if unlocked:
        send_plinth_cmd({"cmd": "rnd", "ch": unlocked, "root": 48 + root_idx, "scale": rnd_scale})
    rnd_flash = 6
    sync_flash = 6


def poll_duppa():
    global bpm, playing, grid_mode, card_idx, phase, beat_in_bar, bar_in_phrase, view_idx, last_tap_ms
    global duppa_online, duppa_retry_ms
    now = time.ticks_ms()
    if not duppa_online or duppa_i2c is None or duppa_addr is None:
        # Auto-retry every 2s for hot-plug recovery
        if time.ticks_diff(now, duppa_retry_ms) >= 2000:
            duppa_retry_ms = now
            init_duppa()
        return
    try:
        st = duppa_i2c.readfrom_mem(duppa_addr, REG_ESTATUS, 1)[0]
    except Exception:
        duppa_online = False
        duppa_retry_ms = now
        return
    if not st:
        return
    last_tap_ms = time.ticks_ms()
    if st & EST_RINC:
        if view_idx == 0:
            bpm = min(220.0, round(bpm + 1.0, 1))
            send_plinth_cmd({"cmd": "set", "bpm": bpm})
        else:
            card_idx = (card_idx + 1) % len(JAM_CARDS)
    elif st & EST_RDEC:
        if view_idx == 0:
            bpm = max(40.0, round(bpm - 1.0, 1))
            send_plinth_cmd({"cmd": "set", "bpm": bpm})
        else:
            card_idx = (card_idx - 1) % len(JAM_CARDS)
    if st & EST_PUSHP:
        if view_idx == 1:
            trigger_rnd_roll()
        elif view_idx == 0 and enc_tap_mode:
            do_tap_tempo()
        else:
            playing = not playing
            if playing:
                phase = 0.0
                beat_in_bar = 0
                bar_in_phrase = 0
            send_plinth_cmd({"cmd": "set", "playing": playing})


init_duppa()

# --- App State ---
view_idx = 0          # 0=CLOCK, 1=GRID, 2=CARD
enc_tap_mode = False  # False: push=PLAY/STOP, True: push=TAP TEMPO
metro_on = False      # Optional audible piezo metronome click
leds_on = True        # Toggle rear 7x RGB halo + DuPPa encoder RGB LED
last_beat_seen = -1
tap_step = 0          # 0..3 cycling dot feedback on each tap
playing = False
bpm = 120.0
phase = 0.0           # 0.0 .. 1.0 within current beat
beat_in_bar = 0       # 0..3
bar_in_phrase = 0     # 0..3
total_beats = 0
grid_mode = 0         # 0=PULSE, 1=SEQ, 2=WAVE, 3=WARM
grid_bri = 140        # 10..255 sent to ESP32 WS2811 plinth
card_idx = 0
tap_times = []
nudge_flash = 0
sync_flash = 0
last_ms = time.ticks_ms()


def poll_udp(now_ms):
    global bpm, phase, beat_in_bar, bar_in_phrase, playing, midi_locked, esp_seen_ms
    global rnd_enabled, rnd_key, rnd_scale, rnd_pulses, rnd_step
    if udp_sock is None:
        return
    for _ in range(4):
        try:
            data, _addr = udp_sock.recvfrom(384)
        except OSError:
            break
        try:
            msg = json.loads(data.decode("utf-8"))
        except Exception:
            continue
        if msg.get("type") == "state":
            esp_seen_ms = now_ms
            midi_locked = bool(msg.get("lock", False))
            if "step" in msg:
                rnd_step = int(msg["step"]) % 16
            if "gen" in msg:
                rnd_enabled = bool(msg["gen"])
            if "key" in msg:
                rnd_key = str(msg["key"])
            if "scl" in msg:
                rnd_scale = str(msg["scl"])
            if "pul" in msg and isinstance(msg["pul"], list) and len(msg["pul"]) == 3:
                rnd_pulses = [int(x) for x in msg["pul"]]
            if midi_locked:
                bpm = float(msg.get("bpm", bpm))
                phase = float(msg.get("ph", phase))
                beat_in_bar = int(msg.get("beat", beat_in_bar)) % 4
                bar_in_phrase = int(msg.get("bar", bar_in_phrase)) % 4
                playing = bool(msg.get("play", playing))


def esp_online(now_ms):
    return time.ticks_diff(now_ms, esp_seen_ms) < 2000


# --- Touch Helper ---
was_down = False


def get_tap():
    global was_down
    touch.poll()
    is_down = touch.state != 0
    if is_down and not was_down:
        was_down = True
        return (touch.x, touch.y)
    if not is_down:
        was_down = False
    return None


def hit(pt, x, y, w, h):
    if pt is None:
        return False
    px, py = pt
    return x <= px <= x + w and y <= py <= y + h


def draw_aa_circle(cx, cy, r, pen):
    poly = Polygon()
    poly.circle(cx, cy, r)
    display.set_pen(pen)
    vector.draw(poly)


def draw_aa_arc(cx, cy, r, start_deg, end_deg, thickness, pen):
    poly = Polygon()
    poly.arc(cx, cy, r, start_deg, end_deg, thickness)
    display.set_pen(pen)
    vector.draw(poly)


def draw_minus_icon(cx, cy, half_w, thick, pen):
    round_box(cx - half_w, cy - thick // 2, half_w * 2, thick, thick // 2, pen)


def draw_plus_icon(cx, cy, half_w, thick, pen):
    round_box(cx - half_w, cy - thick // 2, half_w * 2, thick, thick // 2, pen)
    round_box(cx - thick // 2, cy - half_w, thick, half_w * 2, thick // 2, pen)


def draw_speaker_icon(cx, cy, active, pen):
    # Clean vector speaker box + cone
    display.set_pen(pen)
    display.rectangle(cx - 10, cy - 4, 5, 8)
    cone = Polygon()
    cone.path((cx - 5, cy - 4), (cx + 1, cy - 9), (cx + 1, cy + 9), (cx - 5, cy + 4))
    vector.draw(cone)
    if active:
        draw_aa_arc(cx + 1, cy, 6, 45, 135, 2, pen)
        draw_aa_arc(cx + 1, cy, 10, 45, 135, 2, pen)
    else:
        slash = Polygon()
        slash.line(cx + 4, cy - 5, cx + 12, cy + 5, 2)
        vector.draw(slash)
        slash2 = Polygon()
        slash2.line(cx + 12, cy - 5, cx + 4, cy + 5, 2)
        vector.draw(slash2)


def draw_bulb_icon(cx, cy, active, pen):
    # Bold, crisp lightbulb silhouette + radiating lines when ON
    bg_inner = CYAN if active else SURFACE
    draw_aa_circle(cx, cy - 2, 7.5, pen)
    if not active:
        draw_aa_circle(cx, cy - 2, 4.8, bg_inner)
    # Screw base bars
    round_box(cx - 4, cy + 5, 8, 3, 1, pen)
    round_box(cx - 3, cy + 9, 6, 2, 1, pen)
    if active:
        # 5 crisp radiating rays around the dome
        for x1, y1, x2, y2 in [
            (cx, cy - 12, cx, cy - 15),
            (cx - 9, cy - 9, cx - 12, cy - 12),
            (cx + 9, cy - 9, cx + 12, cy - 12),
            (cx - 11, cy - 2, cx - 14, cy - 2),
            (cx + 11, cy - 2, cx + 14, cy - 2),
        ]:
            ray = Polygon()
            ray.line(x1, y1, x2, y2, 2)
            display.set_pen(pen)
            vector.draw(ray)


def draw_wifi_icon(cx, cy, online):
    col = CYAN if online else DIM
    draw_aa_circle(cx, cy + 7, 2.2, col)
    draw_aa_arc(cx, cy + 7, 7, 135, 225, 2.2, col)
    draw_aa_arc(cx, cy + 7, 12, 135, 225, 2.2, col)


def draw_midi_icon(cx, cy, locked):
    col = GREEN if locked else DIM
    draw_aa_circle(cx, cy, 9.5, col)
    draw_aa_circle(cx, cy, 7.2, SURFACE)
    # 5 classic DIN pins arranged in lower semicircle
    for dx, dy in [(-4.2, -1.0), (-2.6, -3.8), (0.0, -4.6), (2.6, -3.8), (4.2, -1.0)]:
        draw_aa_circle(cx + dx, cy - dy, 1.15, col)


def draw_encoder_icon(cx, cy, online):
    # Subtle rotary encoder dial icon (cyan = connected, dim = disconnected)
    col = CYAN if online else DIM
    draw_aa_circle(cx, cy, 8.8, col)
    draw_aa_circle(cx, cy, 6.4, SURFACE)
    ptr = Polygon()
    ptr.line(cx, cy, cx + 4.5, cy - 4.5, 2.0)
    display.set_pen(col)
    vector.draw(ptr)
    draw_aa_circle(cx, cy, 1.8, col)


def round_box(x, y, w, h, r, fill_pen, border_pen=None):
    poly = Polygon()
    poly.rectangle(x, y, w, h, (r, r, r, r))
    display.set_pen(fill_pen)
    vector.draw(poly)
    if border_pen is not None:
        bpoly = Polygon()
        bpoly.rectangle(x, y, w, h, (r, r, r, r), 2)
        display.set_pen(border_pen)
        vector.draw(bpoly)


def draw_text_centered(text, cx, cy, size, pen):
    vector.set_font_size(size)
    try:
        x0, y0, tw, th = vector.measure_text(text)
    except Exception:
        tw, th = len(text) * (size * 0.55), size * 0.72
    display.set_pen(pen)
    vector.text(text, int(cx - tw * 0.5), int(cy + th * 0.36))


def draw_text_left(text, x, y, size, pen):
    vector.set_font_size(size)
    display.set_pen(pen)
    vector.text(text, int(x), int(y))


def hsv_to_rgb(h, s, v):
    h = h % 1.0
    i = int(h * 6.0)
    f = h * 6.0 - i
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    i = i % 6
    if i == 0:
        r, g, b = v, t, p
    elif i == 1:
        r, g, b = q, v, p
    elif i == 2:
        r, g, b = p, v, t
    elif i == 3:
        r, g, b = p, q, v
    elif i == 4:
        r, g, b = t, p, v
    else:
        r, g, b = v, p, q
    return int(r * 255), int(g * 255), int(b * 255)


def update_rear_leds():
    if not leds_on:
        for i in range(presto.NUM_LEDS):
            presto.set_led_rgb(i, 0, 0, 0)
        duppa_set_rgb(0, 0, 0)
        return
    env = (1.0 - phase) ** 2.4 if playing else 0.12
    env = max(0.06, env)
    if grid_mode == 3:  # WARM
        base_r, base_g, base_b = (255, 160, 32)
    elif grid_mode == 2:  # WAVE
        base_r, base_g, base_b = hsv_to_rgb((total_beats * 0.08 + phase * 0.08) % 1.0, 0.9, 1.0)
    else:
        if beat_in_bar == 0 and playing:
            base_r, base_g, base_b = (255, 42, 68)
        else:
            base_r, base_g, base_b = (0, 212, 255)
    r = int(base_r * env)
    g = int(base_g * env)
    b = int(base_b * env)
    for i in range(presto.NUM_LEDS):
        presto.set_led_rgb(i, r, g, b)
    # Give the frosted DuPPa shaft a higher floor brightness so it stays clearly lit
    if sync_flash > 0:
        duppa_set_rgb(255, 255, 255)
    elif enc_tap_mode and view_idx == 0:
        duppa_set_rgb(0, 224, 255)
    else:
        enc_env = max(0.35, env)
        duppa_set_rgb(int(base_r * enc_env), int(base_g * enc_env), int(base_b * enc_env))


def draw_top_bar(now_ms):
    online = esp_online(now_ms)

    # Top-left: Speaker (metronome) & Lightbulb (LED halo) icon toggles
    m_bg = GREEN if metro_on else SURFACE
    m_fg = BG if metro_on else MUTED
    round_box(18, 10, 52, 34, 9, m_bg, None if metro_on else BORDER)
    draw_speaker_icon(44, 27, metro_on, m_fg)

    l_bg = CYAN if leds_on else SURFACE
    l_fg = BG if leds_on else MUTED
    round_box(78, 10, 52, 34, 9, l_bg, None if leds_on else BORDER)
    draw_bulb_icon(104, 27, leds_on, l_fg)

    # Center: Wi-Fi link, 5-pin DIN MIDI clock & rotary encoder status icons
    draw_wifi_icon(172, 25, online)
    draw_midi_icon(210, 27, online and midi_locked)
    draw_encoder_icon(246, 27, duppa_online)

    # Right: 2 clean tabs (CLOCK | CARD)
    tab_x = 304
    tab_w = 78
    for i, label in enumerate(VIEWS):
        active = (i == view_idx)
        bg = NORD_RED if active else SURFACE
        fg = WHITE if active else MUTED
        round_box(tab_x + i * (tab_w + 8), 10, tab_w, 34, 9, bg, None if active else BORDER)
        draw_text_centered(label, tab_x + i * (tab_w + 8) + tab_w // 2, 27, 14, fg)


def handle_top_bar(tap):
    global view_idx, metro_on, leds_on
    # Speaker (metronome) icon toggle
    if hit(tap, 14, 4, 60, 46):
        metro_on = not metro_on
        if not metro_on:
            buzzer.set_tone(-1)
        else:
            trigger_click(True)
        return True
    # Lightbulb (LED halo) icon toggle
    if hit(tap, 74, 4, 60, 46):
        leds_on = not leds_on
        if not leds_on:
            update_rear_leds()
        return True
    # View tabs
    tab_x = 304
    tab_w = 78
    for i in range(len(VIEWS)):
        if hit(tap, tab_x + i * (tab_w + 8) - 2, 4, tab_w + 4, 46):
            view_idx = i
            return True
    return False


# --- VIEW 0: CONCENTRIC BEAT CLOCK (Antialiased PicoVector) ---
def draw_clock_view():
    ring_cx, ring_cy = CX, 206
    mid_r = 116
    ring_w = 18

    bpm_str = "{:.1f}".format(bpm)
    draw_text_centered(bpm_str, ring_cx, ring_cy - 10, 116, WHITE)

    bar_y = ring_cy + 78
    for b in range(4):
        bx = ring_cx - 46 + b * 24
        col = WHITE if (playing and b == bar_in_phrase) else (NORD_RED if b < bar_in_phrase else DIM)
        display.set_pen(col)
        display.rectangle(bx, bar_y, 18, 6)

    dot_y = 362
    for b in range(4):
        dx = CX - 96 + b * 64
        is_now = (b == beat_in_bar and playing)
        col = (NORD_RED if b == 0 else CYAN) if is_now else SURFACE_HI
        draw_aa_circle(dx, dot_y, 14 if is_now else 10, col)
        if not is_now:
            draw_aa_circle(dx, dot_y, 4, BORDER)

    by = 398
    bh = 64
    round_box(18, by, 72, bh, 14, SURFACE_HI if nudge_flash < 0 else SURFACE, BORDER)
    draw_minus_icon(54, by + bh // 2, 12, 4, WHITE)

    play_bg = NORD_RED if playing else GREEN
    round_box(102, by, 140, bh, 14, play_bg)
    draw_text_centered("STOP" if playing else "PLAY", 172, by + bh // 2, 24, WHITE)

    if enc_tap_mode and view_idx == 0:
        round_box(254, by, 124, bh, 14, CYAN if sync_flash == 0 else WHITE)
        draw_text_centered("TAP", 316, by + 22, 20, BG)
        for i in range(4):
            dx = 286 + i * 20
            dy = by + 48
            if i == tap_step:
                draw_aa_circle(dx, dy, 5, NORD_RED if i == 0 else BG)
            else:
                draw_aa_circle(dx, dy, 4, CYAN_DK)
    else:
        round_box(254, by, 124, bh, 14, SURFACE_HI if sync_flash > 0 else SURFACE, CYAN)
        draw_text_centered("TAP", 316, by + bh // 2, 24, CYAN)

    round_box(390, by, 72, bh, 14, SURFACE_HI if nudge_flash > 0 else SURFACE, BORDER)
    draw_plus_icon(426, by + bh // 2, 12, 4, WHITE)


def handle_clock_tap(tap):
    global playing, bpm, phase, beat_in_bar, bar_in_phrase, enc_tap_mode, nudge_flash, sync_flash
    by, bh = 398, 64
    if hit(tap, 14, by - 4, 80, bh + 8):
        bpm = max(40.0, round(bpm - 1.0, 1))
        nudge_flash = -6
        send_plinth_cmd({"cmd": "set", "bpm": bpm})
    elif hit(tap, 100, by - 4, 144, bh + 8):
        enc_tap_mode = False
        playing = not playing
        if playing:
            phase = 0.0
            beat_in_bar = 0
            bar_in_phrase = 0
        send_plinth_cmd({"cmd": "set", "playing": playing})
    elif hit(tap, 252, by - 4, 128, bh + 8):
        enc_tap_mode = not enc_tap_mode
        if enc_tap_mode:
            do_tap_tempo()
    elif hit(tap, 386, by - 4, 80, bh + 8):
        bpm = min(220.0, round(bpm + 1.0, 1))
        nudge_flash = 6
        send_plinth_cmd({"cmd": "set", "bpm": bpm})
    elif hit(tap, CX - 110, 96, 220, 220):
        phase = 0.0
        beat_in_bar = 0
        sync_flash = 8
        send_plinth_cmd({"cmd": "resync"})


# --- VIEW 1: 10x10 PLINTH LED GRID SIMULATOR + BRIGHTNESS ---
def draw_grid_view():
    grid_size = 300
    gx0 = (WIDTH - grid_size) // 2
    gy0 = 56
    cell = grid_size // 10

    round_box(gx0 - 10, gy0 - 10, grid_size + 20, grid_size + 20, 16, SURFACE, BORDER)

    step10 = int(((beat_in_bar + phase) / 4.0) * 10) % 10
    pulse_env = ((1.0 - phase) ** 1.8) if playing else 0.35
    bri_scale = max(0.25, grid_bri / 255.0)

    for row in range(10):
        for col in range(10):
            px = gx0 + col * cell + cell // 2
            py = gy0 + row * cell + cell // 2

            if grid_mode == 0:  # PULSE
                dist = math.sqrt((col - 4.5) ** 2 + (row - 4.5) ** 2) / 6.4
                bri = max(0.08, pulse_env * (1.15 - dist * 0.85)) * bri_scale
                if beat_in_bar == 0 and playing:
                    r, g, b = int(255 * bri), int(48 * bri), int(84 * bri)
                else:
                    r, g, b = int(16 * bri), int(218 * bri), int(255 * bri)
            elif grid_mode == 1:  # SEQ
                if col == step10:
                    if row == 9:
                        r, g, b = int(255 * bri_scale), int(255 * bri_scale), int(255 * bri_scale)
                    else:
                        r, g, b = (int(255 * bri_scale), int(56 * bri_scale), int(84 * bri_scale)) if beat_in_bar == 0 else (0, int(224 * bri_scale), int(255 * bri_scale))
                else:
                    active = ((col + row * 3) % 5 == 0) or (row == 9 and col % 2 == 0)
                    if active:
                        r, g, b = int(46 * bri_scale), int(34 * bri_scale), int(72 * bri_scale)
                    else:
                        r, g, b = 18, 20, 28
            elif grid_mode == 2:  # WAVE
                hue = (total_beats * 0.06 + phase * 0.06 + (col + row) * 0.045) % 1.0
                bri = (0.45 + 0.50 * pulse_env) * bri_scale
                r, g, b = hsv_to_rgb(hue, 0.92, bri)
            else:  # WARM
                wave = 0.5 + 0.5 * math.sin((col * 0.45) - (total_beats + phase) * 1.4 + row * 0.2)
                bri = (0.28 + 0.68 * wave * (0.65 + 0.35 * pulse_env)) * bri_scale
                r, g, b = int(255 * bri), int(146 * bri), int(34 * bri)

            display.set_pen(display.create_pen(min(255, r // 2), min(255, g // 2), min(255, b // 2)))
            display.circle(px, py, 11)
            display.set_pen(display.create_pen(min(255, r), min(255, g), min(255, b)))
            display.circle(px, py, 6)

    # Plinth LED brightness bar
    bry = 374
    round_box(20, bry, 52, 32, 8, SURFACE, BORDER)
    draw_minus_icon(46, bry + 16, 8, 3, WHITE)
    round_box(82, bry + 6, WIDTH - 164, 20, 6, SURFACE, BORDER)
    fill_w = int(((WIDTH - 168) * (grid_bri - 10)) / 245)
    if fill_w > 6:
        round_box(84, bry + 8, fill_w, 16, 5, AMBER)
    pct = int((grid_bri * 100) / 255)
    draw_text_centered("GRID {}%".format(pct), CX, bry + 16, 12, WHITE)
    round_box(WIDTH - 72, bry, 52, 32, 8, SURFACE, BORDER)
    draw_plus_icon(WIDTH - 46, bry + 16, 8, 3, WHITE)

    # Mode selector pills at bottom
    by, bh = 416, 50
    pw = 104
    gap = 9
    sx = (WIDTH - (pw * 4 + gap * 3)) // 2
    for i, label in enumerate(GRID_MODES):
        active = (i == grid_mode)
        round_box(sx + i * (pw + gap), by, pw, bh, 12, CYAN if active else SURFACE, None if active else BORDER)
        draw_text_centered(label, sx + i * (pw + gap) + pw // 2, by + bh // 2, 18, BG if active else WHITE)


def handle_grid_tap(tap):
    global grid_mode, grid_bri
    # Brightness buttons
    bry = 374
    if hit(tap, 16, bry - 4, 60, 40):
        grid_bri = max(25, grid_bri - 25)
        send_plinth_cmd({"cmd": "set", "bri": grid_bri})
        return
    if hit(tap, WIDTH - 76, bry - 4, 60, 40):
        grid_bri = min(255, grid_bri + 25)
        send_plinth_cmd({"cmd": "set", "bri": grid_bri})
        return
    if hit(tap, 82, bry - 4, WIDTH - 164, 40):
        rel = max(0.0, min(1.0, (tap[0] - 82) / float(WIDTH - 164)))
        grid_bri = int(25 + rel * 230)
        send_plinth_cmd({"cmd": "set", "bri": grid_bri})
        return

    by, bh = 416, 50
    pw = 104
    gap = 9
    sx = (WIDTH - (pw * 4 + gap * 3)) // 2
    for i in range(4):
        if hit(tap, sx + i * (pw + gap) - 2, by - 4, pw + 4, bh + 8):
            grid_mode = i
            send_plinth_cmd({"cmd": "set", "mode": grid_mode})
            return


def show_ota_status(title, subtitle):
    display.set_pen(BG)
    display.clear()
    draw_text_centered(title, CX, CY - 24, 34, CYAN)
    draw_text_centered(subtitle, CX, CY + 24, 18, WHITE)
    presto.update()


def launch_ota_mode():
    try:
        buzzer.set_tone(-1)
        show_ota_status("OTA MODE", "Connecting home Wi-Fi...")
        import ota_updater
        ip = ota_updater.connect_home_wifi(presto, display, draw_text_centered)
        if not ip:
            show_ota_status("WIFI FAILED", "Check secrets.py")
            time.sleep_ms(1800)
            return
        ota_updater.run_ota_server(ip, show_ota_status)
    except Exception as exc:
        show_ota_status("OTA ERROR", str(exc)[:30])
        time.sleep_ms(1800)


# --- VIEW 1: RND GENERATIVE MIDI ENGINE (Cyma Forma RND-inspired) ---
def draw_card_view():
    # Header: Current rolled Key + Scale, GEN ON/OFF toggle, compact OTA pill
    round_box(18, 56, WIDTH - 36, 72, 14, SURFACE, BORDER)
    draw_text_left("{} {}".format(rnd_key, rnd_scale), 36, 101, 30, WHITE)

    gen_bg = GREEN if rnd_enabled else SURFACE_HI
    gen_fg = BG if rnd_enabled else MUTED
    round_box(WIDTH - 196, 74, 88, 36, 9, gen_bg, None if rnd_enabled else BORDER)
    draw_text_centered("GEN ON" if rnd_enabled else "GEN OFF", WIDTH - 152, 92, 13, gen_fg)

    round_box(WIDTH - 98, 74, 62, 36, 9, SURFACE_HI, CYAN)
    draw_text_centered("OTA", WIDTH - 67, 92, 13, CYAN)

    # 3 Euclidean Track Rows: CH1 BASS | CH2 CHRD | CH3 ARP
    track_meta = [
        ("CH1", "BASS", NORD_RED),
        ("CH2", "CHRD", AMBER),
        ("CH3", "ARP",  CYAN),
    ]
    ry = 148
    for i, (ch_lbl, name, col) in enumerate(track_meta):
        round_box(18, ry, WIDTH - 36, 68, 12, SURFACE, BORDER)
        # Channel pill
        round_box(30, ry + 16, 64, 36, 9, col if not rnd_muted[i] else DIM)
        draw_text_centered(ch_lbl, 62, ry + 34, 15, BG)
        # Track name + Euclidean pulse density
        draw_text_left(name, 108, ry + 36, 22, WHITE if not rnd_muted[i] else MUTED)
        draw_text_left("{}/16".format(rnd_pulses[i]), 108, ry + 56, 13, MUTED)

        # MUTE toggle pill
        m_on = rnd_muted[i]
        round_box(274, ry + 16, 82, 36, 9, NORD_RED if m_on else SURFACE_HI, None if m_on else BORDER)
        draw_text_centered("MUTE" if m_on else "ON", 315, ry + 34, 14, WHITE)

        # LOCK toggle pill
        l_on = rnd_locked[i]
        round_box(366, ry + 16, 82, 36, 9, AMBER if l_on else SURFACE_HI, None if l_on else BORDER)
        draw_text_centered("LOCK" if l_on else "FREE", 407, ry + 34, 14, BG if l_on else MUTED)
        ry += 80

    # Bottom big tactile RND Roll bar + subtle 16-step bar progress
    by, bh = 398, 64
    round_box(18, by, WIDTH - 146, bh, 14, WHITE if rnd_flash > 0 else NORD_RED)
    draw_text_centered("ROLL  RND", 17 + (WIDTH - 146) // 2, by + bh // 2, 26, BG if rnd_flash > 0 else WHITE)

    round_box(WIDTH - 116, by, 98, bh, 14, CYAN if playing else GREEN)
    draw_text_centered("STOP" if playing else "PLAY", WIDTH - 67, by + bh // 2, 22, BG)


def handle_card_tap(tap):
    global rnd_enabled, playing, phase, beat_in_bar, bar_in_phrase
    # Header GEN toggle & OTA button
    if hit(tap, WIDTH - 200, 68, 96, 48):
        rnd_enabled = not rnd_enabled
        send_plinth_cmd({"cmd": "gen", "on": rnd_enabled})
        return
    if hit(tap, WIDTH - 102, 68, 70, 48):
        launch_ota_mode()
        return

    # 3 track rows: MUTE / LOCK pills
    ry = 148
    for i in range(3):
        if hit(tap, 270, ry + 10, 90, 48):
            rnd_muted[i] = not rnd_muted[i]
            send_plinth_cmd({"cmd": "mute", "ch": i, "m": rnd_muted[i]})
            return
        if hit(tap, 362, ry + 10, 90, 48):
            rnd_locked[i] = not rnd_locked[i]
            return
        ry += 80

    # Bottom RND roll & PLAY/STOP
    by, bh = 398, 64
    if hit(tap, 14, by - 4, WIDTH - 138, bh + 8):
        trigger_rnd_roll()
    elif hit(tap, WIDTH - 120, by - 4, 106, bh + 8):
        playing = not playing
        if playing:
            phase = 0.0
            beat_in_bar = 0
            bar_in_phrase = 0
        send_plinth_cmd({"cmd": "set", "playing": playing})


# --- Main Loop (with 2-hour auto-sleep to protect screen & LEDs) ---
SLEEP_TIMEOUT_MS = 2 * 60 * 60 * 1000  # 2 hours
last_tap_ms = time.ticks_ms()
sleeping = False


def trigger_click(is_downbeat):
    global buzzer_off_ms
    if not metro_on or not playing or sleeping:
        return
    buzzer.set_tone(1760 if is_downbeat else 1175)
    buzzer_off_ms = time.ticks_add(time.ticks_ms(), 22 if is_downbeat else 16)


def enter_sleep():
    global sleeping
    sleeping = True
    buzzer.set_tone(-1)
    display.set_pen(BG)
    display.clear()
    for i in range(presto.NUM_LEDS):
        presto.set_led_rgb(i, 0, 0, 0)
    duppa_set_rgb(0, 0, 0)
    presto.update()
    presto.set_backlight(0.0)


def wake_from_sleep():
    global sleeping, last_tap_ms, last_ms
    sleeping = False
    last_tap_ms = time.ticks_ms()
    last_ms = last_tap_ms
    presto.set_backlight(0.9)


while True:
    now_ms = time.ticks_ms()
    dt_ms = time.ticks_diff(now_ms, last_ms)
    last_ms = now_ms

    # Handle touch (wakes immediately if sleeping)
    tap = get_tap()
    if sleeping:
        if tap is not None:
            wake_from_sleep()
        else:
            time.sleep_ms(120)
        continue

    if tap is not None:
        last_tap_ms = now_ms
        if not handle_top_bar(tap):
            if view_idx == 0:
                handle_clock_tap(tap)
            else:
                handle_card_tap(tap)
    elif time.ticks_diff(now_ms, last_tap_ms) >= SLEEP_TIMEOUT_MS:
        enter_sleep()
        continue

    # Sync from picoMIDI V1.1 UDP bridge & poll optional DuPPa I2C encoder
    poll_udp(now_ms)
    poll_duppa()

    # Local clock progression when running standalone / not DIN-locked
    if playing and dt_ms > 0 and not (esp_online(now_ms) and midi_locked):
        beat_ms = 60000.0 / bpm
        phase += dt_ms / beat_ms
        while phase >= 1.0:
            phase -= 1.0
            total_beats += 1
            beat_in_bar = (beat_in_bar + 1) % 4
            if beat_in_bar == 0:
                bar_in_phrase = (bar_in_phrase + 1) % 4

    # Trigger crisp non-blocking piezo click whenever the beat changes
    if playing and beat_in_bar != last_beat_seen:
        last_beat_seen = beat_in_bar
        trigger_click(beat_in_bar == 0)
    elif not playing:
        last_beat_seen = -1
        buzzer.set_tone(-1)

    if buzzer_off_ms and time.ticks_diff(now_ms, buzzer_off_ms) >= 0:
        buzzer.set_tone(-1)
        buzzer_off_ms = 0

    if nudge_flash > 0:
        nudge_flash -= 1
    elif nudge_flash < 0:
        nudge_flash += 1
    if sync_flash > 0:
        sync_flash -= 1
    if rnd_flash > 0:
        rnd_flash -= 1

    display.set_pen(BG)
    display.clear()
    draw_top_bar(now_ms)

    if view_idx == 0:
        draw_clock_view()
    else:
        draw_card_view()

    update_rear_leds()
    presto.update()
