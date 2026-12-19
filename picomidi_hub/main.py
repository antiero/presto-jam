"""
MIDIMuso picoMIDI V1.1 + Raspberry Pi Pico WH — MIDI Clock & Generative RND Hub
--------------------------------------------------------------------------------
Default mode: Instant-on direct Wi-Fi hotspot ("SynthPlinth-MIDI", 192.168.4.1:8888)
so the Presto pairs in ~1-2s with zero router needed.

Features:
  - Locks automatically to incoming 24 PPQN DIN MIDI clock (0xF8 / 0xFA / 0xFB / 0xFC)
  - Full-beat 24-tick rolling BPM estimator (rock-steady whole BPM numbers)
  - Emits real 24 PPQN DIN MIDI clock when running as internal master
  - Soft MIDI THRU out both UART0 (GP0/GP1) and UART1 (GP4/GP5)
  - NEW: 3-channel Cyma Forma RND-style Euclidean generative MIDI sequencer
         locked tightly to 16th-note clock ticks (Ch 1 Bass, Ch 2 Chords, Ch 3 Arp)
  - Zero stuck notes: automatic Note-Off cleanup on Stop, Mute, and RND re-roll
"""

import json
import random
import socket
import time

import network
from machine import Pin, UART

# ===================== CONFIG =====================
MIDI0_TX = 0
MIDI0_RX = 1
ENABLE_UART1 = True
MIDI1_TX = 4
MIDI1_RX = 5

UDP_PORT = 8888
BROADCAST_IP = "255.255.255.255"

# Direct hotspot is default for instant-on, router-free reliability!
AP_SSID = "SynthPlinth-MIDI"
AP_PASSWORD = "synthplinth1"
FORCE_AP = True

WIFI_SSID = None
WIFI_PASSWORD = None
try:
    import secrets  # type: ignore
    WIFI_SSID = getattr(secrets, "WIFI_SSID", None)
    WIFI_PASSWORD = getattr(secrets, "WIFI_PASSWORD", None)
    BROADCAST_IP = getattr(secrets, "PRESTO_IP", BROADCAST_IP)
    UDP_PORT = getattr(secrets, "PLINTH_PORT", UDP_PORT)
    FORCE_AP = getattr(secrets, "FORCE_AP", FORCE_AP)
    AP_SSID = getattr(secrets, "AP_SSID", AP_SSID)
    AP_PASSWORD = getattr(secrets, "AP_PASSWORD", AP_PASSWORD)
except Exception:
    pass
# ==================================================

led = Pin("LED", Pin.OUT)
led.off()

midi0 = UART(0, baudrate=31250, tx=Pin(MIDI0_TX), rx=Pin(MIDI0_RX), timeout=0)
midi1 = UART(1, baudrate=31250, tx=Pin(MIDI1_TX), rx=Pin(MIDI1_RX), timeout=0) if ENABLE_UART1 else None

# Clock & transport state
playing = False
midi_locked = False
bpm = 120.0
display_bpm = 120.0
phase = 0.0
tick_count = 0       # 0..23 within quarter note
beat_in_bar = 0      # 0..3
bar_in_phrase = 0    # 0..3

beat_ticks = 0
beat_start_us = 0
bpm_window = []
last_clock_us = 0
last_midi_seen_ms = 0
last_int_tick_us = time.ticks_us()
last_udp_tx_ms = 0
led_off_ms = 0

# --- Generative Euclidean MIDI Engine (3 channels) ---
SCALES = {
    "minor":    [0, 2, 3, 5, 7, 8, 10],
    "dorian":   [0, 2, 3, 5, 7, 9, 10],
    "major":    [0, 2, 4, 5, 7, 9, 11],
    "phrygian": [0, 1, 3, 5, 7, 8, 10],
    "pent":     [0, 3, 5, 7, 10],
}
NOTE_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

gen_enabled = True
gen_root = 53           # MIDI note base (53 = F3; bass drops -12/-24)
gen_scale = "minor"
step16 = 0              # 0..15 current 16th-note step
sub_tick = 0            # 0..5 ticks inside 16th note (24 PPQN / 4 = 6 ticks)

# Track state: 0=BASS (Ch1), 1=CHORD (Ch2), 2=ARP (Ch3)
tracks = [
    {"ch": 0, "name": "BASS", "steps": 16, "pulses": 5, "rot": 0, "pat": [], "notes": [], "muted": False, "active": []},
    {"ch": 1, "name": "CHRD", "steps": 16, "pulses": 3, "rot": 0, "pat": [], "notes": [], "muted": False, "active": []},
    {"ch": 2, "name": "ARP ", "steps": 16, "pulses": 7, "rot": 0, "pat": [], "notes": [], "muted": False, "active": []},
]


def euclidean_pattern(steps, pulses, rot=0):
    """Bjorklund-style evenly spaced Euclidean rhythm."""
    if pulses <= 0:
        return [0] * steps
    if pulses >= steps:
        return [1] * steps
    pat = [0] * steps
    bucket = 0
    for i in range(steps):
        bucket += pulses
        if bucket >= steps:
            bucket -= steps
            pat[i] = 1
    r = rot % steps
    return pat[r:] + pat[:r]


def send_bytes(raw):
    midi0.write(raw)
    if midi1 is not None:
        midi1.write(raw)


def send_byte(b):
    send_bytes(bytes([b]))


def all_notes_off(tr=None):
    targets = tracks if tr is None else [tr]
    for t in targets:
        ch = t["ch"] & 0x0F
        for note in t["active"]:
            send_bytes(bytes([0x80 | ch, note & 0x7F, 0]))
        t["active"] = []


def roll_track(idx):
    """Generate a fresh Euclidean rhythm + in-key musical notes for one track."""
    t = tracks[idx]
    all_notes_off(t)
    scale = SCALES.get(gen_scale, SCALES["minor"])
    root_pc = gen_root % 12

    if idx == 0:  # BASS (Ch 1, octave 2-3)
        pulses = random.randint(3, 7)
        rot = random.randint(0, 15)
        t["pulses"] = pulses
        t["rot"] = rot
        t["pat"] = euclidean_pattern(16, pulses, rot)
        bass_notes = []
        for s in range(16):
            if t["pat"][s]:
                deg = random.choice([0, 0, 0, 2, 3, 4, 5]) % len(scale)
                oct_shift = 24 if random.random() < 0.78 else 36
                note = oct_shift + root_pc + scale[deg]
                bass_notes.append([note])
            else:
                bass_notes.append([])
        t["notes"] = bass_notes

    elif idx == 1:  # CHORDS (Ch 2, sparse triads in octave 3-4)
        pulses = random.randint(2, 4)
        rot = random.randint(0, 15)
        t["pulses"] = pulses
        t["rot"] = rot
        t["pat"] = euclidean_pattern(16, pulses, rot)
        chord_notes = []
        for s in range(16):
            if t["pat"][s]:
                d = random.choice([0, 0, 2, 3, 4, 5]) % len(scale)
                # Build diatonic triad inside current scale
                n1 = 48 + root_pc + scale[d]
                n2 = 48 + root_pc + scale[(d + 2) % len(scale)] + (12 if d + 2 >= len(scale) else 0)
                n3 = 48 + root_pc + scale[(d + 4) % len(scale)] + (12 if d + 4 >= len(scale) else 0)
                chord_notes.append([n1, n2, n3])
            else:
                chord_notes.append([])
        t["notes"] = chord_notes

    else:  # ARP (Ch 3, sparkling upper-octave motif)
        pulses = random.randint(4, 10)
        rot = random.randint(0, 15)
        t["pulses"] = pulses
        t["rot"] = rot
        t["pat"] = euclidean_pattern(16, pulses, rot)
        arp_notes = []
        for s in range(16):
            if t["pat"][s]:
                deg = random.randint(0, len(scale) - 1)
                oct_shift = 60 if random.random() < 0.7 else 72
                arp_notes.append([oct_shift + root_pc + scale[deg]])
            else:
                arp_notes.append([])
        t["notes"] = arp_notes


def trigger_step16(s):
    if not gen_enabled or not playing:
        return
    for idx, t in enumerate(tracks):
        # Release previous notes cleanly before triggering new step
        if t["active"]:
            all_notes_off(t)
        if t["muted"] or not t["notes"]:
            continue
        notes = t["notes"][s % 16]
        if notes:
            ch = t["ch"] & 0x0F
            vel = 104 if (s % 4 == 0) else random.randint(72, 96)
            for n in notes:
                send_bytes(bytes([0x90 | ch, n & 0x7F, vel]))
            t["active"] = list(notes)


# Seed initial musical idea immediately on boot
for _i in range(3):
    roll_track(_i)

# Wi-Fi + UDP setup
wlan = network.WLAN(network.STA_IF)
udp_sock = None


def start_ap_hotspot():
    global udp_sock, BROADCAST_IP
    try:
        wlan.active(False)
    except Exception:
        pass
    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    ap.config(essid=AP_SSID, password=AP_PASSWORD)
    t0 = time.ticks_ms()
    while not ap.active() and time.ticks_diff(time.ticks_ms(), t0) < 5000:
        time.sleep_ms(100)
    ip_info = ap.ifconfig()
    ip = [int(x) for x in ip_info[0].split(".")]
    mask = [int(x) for x in ip_info[1].split(".")]
    BROADCAST_IP = ".".join(str(ip[i] | (~mask[i] & 0xFF)) for i in range(4))
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", UDP_PORT))
    s.setblocking(False)
    udp_sock = s
    print("picoMIDI AP OK:", ip_info[0], "->", BROADCAST_IP, "port", UDP_PORT, "SSID:", AP_SSID)


def init_wifi():
    global udp_sock, BROADCAST_IP
    if not FORCE_AP and WIFI_SSID:
        try:
            wlan.active(True)
            wlan.connect(WIFI_SSID, WIFI_PASSWORD or "")
            t0 = time.ticks_ms()
            while not wlan.isconnected() and time.ticks_diff(time.ticks_ms(), t0) < 8000:
                led.toggle()
                time.sleep_ms(150)
            if wlan.isconnected():
                ip_info = wlan.ifconfig()
                ip = [int(x) for x in ip_info[0].split(".")]
                mask = [int(x) for x in ip_info[1].split(".")]
                if BROADCAST_IP == "255.255.255.255":
                    BROADCAST_IP = ".".join(str(ip[i] | (~mask[i] & 0xFF)) for i in range(4))
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.bind(("0.0.0.0", UDP_PORT))
                s.setblocking(False)
                udp_sock = s
                print("picoMIDI Wi-Fi OK:", ip_info[0], "->", BROADCAST_IP, "port", UDP_PORT)
                return
            print("picoMIDI Wi-Fi unavailable; starting direct AP hotspot...")
        except Exception as e:
            print("picoMIDI Wi-Fi err:", e)
    else:
        print("picoMIDI starting direct AP hotspot (no router mode)...")

    try:
        start_ap_hotspot()
    except Exception as e:
        print("picoMIDI AP err:", e)


def pulse_led(is_beat_one):
    global led_off_ms
    led.on()
    led_off_ms = time.ticks_add(time.ticks_ms(), 90 if is_beat_one else 40)


def advance_clock_tick():
    global tick_count, sub_tick, step16, beat_in_bar, bar_in_phrase, phase
    # 16th-note Euclidean trigger every 6 ticks (24 PPQN / 4)
    if sub_tick == 0:
        trigger_step16(step16)
        step16 = (step16 + 1) % 16
    sub_tick = (sub_tick + 1) % 6

    tick_count += 1
    if tick_count >= 24:
        tick_count = 0
        beat_in_bar = (beat_in_bar + 1) % 4
        if beat_in_bar == 0:
            bar_in_phrase = (bar_in_phrase + 1) % 4
        pulse_led(beat_in_bar == 0)
    phase = tick_count / 24.0


def handle_realtime_byte(b, now_us, now_ms):
    global last_clock_us, beat_ticks, beat_start_us, bpm_window, bpm, display_bpm
    global midi_locked, last_midi_seen_ms, playing, tick_count, sub_tick, step16
    global beat_in_bar, bar_in_phrase, phase

    if b == 0xF8:  # MIDI Timing Clock (24 PPQN)
        if beat_start_us == 0:
            beat_start_us = now_us
            beat_ticks = 0
        else:
            beat_ticks += 1
            if beat_ticks >= 24:
                beat_us = time.ticks_diff(now_us, beat_start_us)
                beat_start_us = now_us
                beat_ticks = 0
                if 200000 <= beat_us <= 2000000:
                    beat_bpm = 60000000.0 / beat_us
                    if bpm_window and abs(beat_bpm - bpm) > 2.0:
                        bpm_window = [beat_bpm]
                    else:
                        bpm_window.append(beat_bpm)
                        if len(bpm_window) > 4:
                            bpm_window.pop(0)
                    avg_bpm = sum(bpm_window) / len(bpm_window)
                    bpm = avg_bpm
                    nearest = round(avg_bpm)
                    if abs(avg_bpm - nearest) < 0.35:
                        display_bpm = float(nearest)
                    elif abs(avg_bpm - display_bpm) >= 0.3:
                        display_bpm = round(avg_bpm, 1)

        if last_clock_us > 0:
            dt_us = time.ticks_diff(now_us, last_clock_us)
            if 5000 <= dt_us <= 100000:
                midi_locked = True
                last_midi_seen_ms = now_ms
        last_clock_us = now_us

        if not playing and midi_locked:
            playing = True
        advance_clock_tick()

    elif b == 0xFA:  # Start
        playing = True
        tick_count = 0
        sub_tick = 0
        step16 = 0
        beat_ticks = 0
        beat_start_us = now_us
        beat_in_bar = 0
        bar_in_phrase = 0
        phase = 0.0
        midi_locked = True
        last_midi_seen_ms = now_ms
        pulse_led(True)
    elif b == 0xFB:  # Continue
        playing = True
        beat_start_us = now_us
        beat_ticks = 0
        last_midi_seen_ms = now_ms
    elif b == 0xFC:  # Stop
        playing = False
        all_notes_off()
        beat_start_us = 0
        beat_ticks = 0
        last_midi_seen_ms = now_ms


def poll_midi(now_us, now_ms):
    global midi_locked, last_clock_us, beat_start_us, beat_ticks, bpm_window
    data = midi0.read()
    if data:
        send_bytes(data)
        for b in data:
            if b >= 0xF8:
                handle_realtime_byte(b, now_us, now_ms)

    if midi_locked and time.ticks_diff(now_ms, last_midi_seen_ms) > 2000:
        midi_locked = False
        last_clock_us = 0
        beat_start_us = 0
        beat_ticks = 0
        bpm_window = []


def update_master_clock(now_us):
    global last_int_tick_us
    if midi_locked or not playing:
        last_int_tick_us = now_us
        return
    interval_us = int(60000000.0 / (max(40.0, bpm) * 24.0))
    while time.ticks_diff(now_us, last_int_tick_us) >= interval_us:
        last_int_tick_us = time.ticks_add(last_int_tick_us, interval_us)
        send_byte(0xF8)
        advance_clock_tick()


def poll_udp():
    global bpm, playing, tick_count, sub_tick, step16, beat_in_bar, bar_in_phrase
    global phase, last_int_tick_us, gen_enabled, gen_root, gen_scale
    if udp_sock is None:
        return
    for _ in range(6):
        try:
            raw, _addr = udp_sock.recvfrom(384)
        except OSError:
            break
        try:
            msg = json.loads(raw.decode("utf-8"))
        except Exception:
            continue
        cmd = msg.get("cmd", "")
        if cmd == "set" and not midi_locked:
            if "bpm" in msg:
                bpm = max(40.0, min(220.0, float(msg["bpm"])))
            if "playing" in msg:
                new_play = bool(msg["playing"])
                if new_play and not playing:
                    playing = True
                    tick_count = 0
                    sub_tick = 0
                    step16 = 0
                    beat_in_bar = 0
                    bar_in_phrase = 0
                    phase = 0.0
                    last_int_tick_us = time.ticks_us()
                    send_byte(0xFA)
                    pulse_led(True)
                elif not new_play and playing:
                    playing = False
                    all_notes_off()
                    send_byte(0xFC)
        elif cmd == "resync":
            tick_count = 0
            sub_tick = 0
            step16 = 0
            beat_in_bar = 0
            bar_in_phrase = 0
            phase = 0.0
            last_int_tick_us = time.ticks_us()
            if not midi_locked and playing:
                send_byte(0xFA)
            pulse_led(True)
        elif cmd == "rnd":
            if "root" in msg:
                gen_root = int(msg["root"]) % 12 + 48
            if "scale" in msg and msg["scale"] in SCALES:
                gen_scale = msg["scale"]
            chs = msg.get("ch", [0, 1, 2])
            for c in chs:
                if 0 <= int(c) < 3:
                    roll_track(int(c))
            pulse_led(True)
        elif cmd == "mute":
            c = int(msg.get("ch", -1))
            if 0 <= c < 3:
                tracks[c]["muted"] = bool(msg.get("m", False))
                if tracks[c]["muted"]:
                    all_notes_off(tracks[c])
        elif cmd == "gen":
            gen_enabled = bool(msg.get("on", True))
            if not gen_enabled:
                all_notes_off()


def broadcast_state():
    if udp_sock is None:
        return
    payload = json.dumps({
        "type": "state",
        "bpm": display_bpm if midi_locked else round(bpm, 1),
        "ph": round(phase, 2),
        "beat": beat_in_bar,
        "bar": bar_in_phrase,
        "play": playing,
        "lock": midi_locked,
        "step": step16,
        "gen": gen_enabled,
        "key": NOTE_NAMES[gen_root % 12],
        "scl": gen_scale,
        "pul": [t["pulses"] for t in tracks],
    })
    try:
        udp_sock.sendto(payload.encode("utf-8"), (BROADCAST_IP, UDP_PORT))
    except Exception:
        pass


init_wifi()
print("MIDIMuso picoMIDI V1.1 RND hub ready (UART0 GP0/GP1, UART1 GP4/GP5)")

while True:
    now_us = time.ticks_us()
    now_ms = time.ticks_ms()

    poll_midi(now_us, now_ms)
    update_master_clock(now_us)
    poll_udp()

    if led.value() and time.ticks_diff(now_ms, led_off_ms) >= 0:
        led.off()

    if udp_sock is not None and time.ticks_diff(now_ms, last_udp_tx_ms) >= 50:
        last_udp_tx_ms = now_ms
        broadcast_state()
