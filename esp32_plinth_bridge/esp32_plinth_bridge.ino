/*
 * Synth Plinth ESP32 Bridge
 * -------------------------
 * Handles hard real-time tasks under the 80x80 cm MDF tabletop:
 *   1. Opto-isolated 5-pin DIN MIDI IN (31,250 baud, 24 PPQN clock)
 *   2. Smoothed BPM + Beat Phase + Start/Stop/Continue + Beat-1 tracking
 *   3. 10x10 WS2811 12V RGB LED grid (100 pixels via FastLED)
 *   4. Bidirectional UDP bridge to Pimoroni Presto (port 8888)
 *
 * Libraries needed (Arduino Library Manager):
 *   - FastLED
 *   - ArduinoJson (v7)
 *
 * Hardware Wiring Summary:
 *   - 5-pin DIN MIDI IN -> 6N137 / H11L1 opto-isolator -> ESP32 GPIO 16 (Serial2 RX)
 *   - 10x10 WS2811 LED data (via 3.3V->5V level shifter, 330R series) -> ESP32 GPIO 4
 *   - 12V PSU (5A-6A) -> WS2811 power + 12V->5V buck -> ESP32 VIN (5V) & Presto USB-C
 *   - Common GND across PSU, buck, ESP32, and level shifter
 */

#include <WiFi.h>
#include <WiFiUdp.h>
#include <FastLED.h>
#include <ArduinoJson.h>

// ===================== USER CONFIG =====================
const char* WIFI_SSID     = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// Presto target (uses UDP broadcast by default so no static IP needed!)
const uint16_t UDP_PORT   = 8888;
IPAddress PRESTO_IP(255, 255, 255, 255);

// Hardware pins
constexpr int MIDI_RX_PIN = 16;   // Serial2 RX from opto-isolator output
constexpr int MIDI_TX_PIN = 17;   // Optional MIDI THRU/OUT UART
constexpr int LED_PIN     = 4;    // Data pin to 10x10 WS2811 chain

// Grid layout
constexpr uint8_t MATRIX_W = 10;
constexpr uint8_t MATRIX_H = 10;
constexpr uint8_t NUM_LEDS = MATRIX_W * MATRIX_H;
constexpr bool SERPENTINE  = true; // true if rows zig-zag left/right -> right/left
// =======================================================

CRGB leds[NUM_LEDS];
WiFiUDP udp;

// --- Clock State ---
volatile bool playing      = false;
volatile uint8_t tickCount = 0;       // 0..23 within quarter note
volatile uint8_t beatInBar = 0;       // 0..3
volatile uint8_t barCount  = 0;       // 0..3 phrase counter
float bpm                  = 120.0f;
float phase                = 0.0f;    // 0.0..1.0 within current beat
bool midiLocked            = false;
uint8_t gridMode           = 0;       // 0=PULSE, 1=SEQ, 2=WAVE, 3=WARM
uint8_t brightness         = 140;     // 0..255

// Timing trackers
unsigned long lastClockUs     = 0;
unsigned long lastMidiSeenMs  = 0;
unsigned long lastFrameMs     = 0;
unsigned long lastBroadcastMs = 0;
float smoothedTickUs          = 20833.3f; // 120 BPM = 60e6 / (120 * 24)
float internalPhaseAccum      = 0.0f;
uint32_t totalBeats           = 0;

// Map (col, row) -> LED index (0..99)
uint16_t xy(uint8_t col, uint8_t row) {
  if (SERPENTINE && (row & 1)) {
    return row * MATRIX_W + (MATRIX_W - 1 - col);
  }
  return row * MATRIX_W + col;
}

// --- Parse incoming 5-pin DIN MIDI bytes ---
void pollMidi() {
  while (Serial2.available() > 0) {
    uint8_t b = Serial2.read();
    unsigned long nowUs = micros();
    unsigned long nowMs = millis();

    if (b == 0xF8) {
      // MIDI Timing Clock (24 PPQN)
      if (lastClockUs > 0) {
        unsigned long dtUs = nowUs - lastClockUs;
        // Sanity gate: ignore glitches outside 35..260 BPM
        if (dtUs >= 9600 && dtUs <= 71500) {
          // Exponential moving average to smooth UART jitter
          smoothedTickUs = smoothedTickUs * 0.85f + (float)dtUs * 0.15f;
          bpm = 60000000.0f / (smoothedTickUs * 24.0f);
          midiLocked = true;
          lastMidiSeenMs = nowMs;
        }
      }
      lastClockUs = nowUs;

      if (playing) {
        tickCount++;
        if (tickCount >= 24) {
          tickCount = 0;
          totalBeats++;
          beatInBar = (beatInBar + 1) % 4;
          if (beatInBar == 0) {
            barCount = (barCount + 1) % 4;
          }
        }
        phase = (float)tickCount / 24.0f;
      }
    } else if (b == 0xFA) {
      // Start
      playing = true;
      tickCount = 0;
      beatInBar = 0;
      barCount = 0;
      phase = 0.0f;
      midiLocked = true;
      lastMidiSeenMs = nowMs;
    } else if (b == 0xFB) {
      // Continue
      playing = true;
      lastMidiSeenMs = nowMs;
    } else if (b == 0xFC) {
      // Stop
      playing = false;
      lastMidiSeenMs = nowMs;
    }
  }

  // Drop MIDI lock if no clock tick for 1.5s
  if (midiLocked && (millis() - lastMidiSeenMs > 1500)) {
    midiLocked = false;
    lastClockUs = 0;
  }
}

// --- Advance internal fallback clock when MIDI isn't locked ---
void updateInternalClock(unsigned long dtMs) {
  if (midiLocked || !playing || dtMs == 0) return;
  float beatMs = 60000.0f / max(40.0f, bpm);
  internalPhaseAccum += (float)dtMs / beatMs;
  while (internalPhaseAccum >= 1.0f) {
    internalPhaseAccum -= 1.0f;
    totalBeats++;
    beatInBar = (beatInBar + 1) % 4;
    if (beatInBar == 0) {
      barCount = (barCount + 1) % 4;
    }
  }
  phase = internalPhaseAccum;
}

// --- Render 10x10 WS2811 LED grid ---
void renderGrid() {
  FastLED.setBrightness(brightness);
  float pulseEnv = playing ? powf(1.0f - phase, 1.9f) : 0.25f;
  uint8_t step10 = ((uint8_t)(((beatInBar + phase) / 4.0f) * 10.0f)) % 10;

  for (uint8_t row = 0; row < MATRIX_H; row++) {
    for (uint8_t col = 0; col < MATRIX_W; col++) {
      CRGB c = CRGB::Black;

      if (gridMode == 0) {
        // PULSE: radial breathing on beat (Nord Red beat 1, Cyan 2-4)
        float dx = (float)col - 4.5f;
        float dy = (float)row - 4.5f;
        float dist = sqrtf(dx * dx + dy * dy) / 6.4f;
        float bri = max(0.06f, pulseEnv * (1.15f - dist * 0.85f));
        if (beatInBar == 0 && playing) {
          c = CRGB((uint8_t)(255 * bri), (uint8_t)(48 * bri), (uint8_t)(84 * bri));
        } else {
          c = CRGB((uint8_t)(16 * bri), (uint8_t)(218 * bri), (uint8_t)(255 * bri));
        }
      } else if (gridMode == 1) {
        // SEQ: step playhead chase
        if (col == step10) {
          if (row == 9) {
            c = CRGB(255, 255, 255);
          } else {
            c = (beatInBar == 0) ? CRGB(255, 56, 84) : CRGB(0, 224, 255);
          }
        } else {
          bool active = ((col + row * 3) % 5 == 0) || (row == 9 && (col % 2 == 0));
          c = active ? CRGB(46, 34, 72) : CRGB(8, 10, 14);
        }
      } else if (gridMode == 2) {
        // WAVE: diagonal synthwave wash synced to tempo
        float hueF = fmodf(totalBeats * 0.06f + phase * 0.06f + (col + row) * 0.045f, 1.0f);
        uint8_t val = (uint8_t)((0.45f + 0.50f * pulseEnv) * 255.0f);
        c = CHSV((uint8_t)(hueF * 255.0f), 235, val);
      } else {
        // WARM: Nord Rhodes amber wash
        float wave = 0.5f + 0.5f * sinf((col * 0.45f) - (totalBeats + phase) * 1.4f + row * 0.2f);
        float bri = 0.25f + 0.70f * wave * (0.65f + 0.35f * pulseEnv);
        c = CRGB((uint8_t)(255 * bri), (uint8_t)(146 * bri), (uint8_t)(34 * bri));
      }

      leds[xy(col, row)] = c;
    }
  }
  FastLED.show();
}

// --- Handle incoming JSON commands from Presto ---
void pollUdpCommands() {
  int packetSize = udp.parsePacket();
  if (packetSize <= 0) return;

  char buf[256];
  int len = udp.read(buf, sizeof(buf) - 1);
  if (len <= 0) return;
  buf[len] = '\0';

  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, buf);
  if (err) return;

  const char* cmd = doc["cmd"] | "";
  if (strcmp(cmd, "set") == 0) {
    if (!doc["mode"].isNull()) {
      gridMode = constrain((int)doc["mode"], 0, 3);
    }
    if (!doc["bri"].isNull()) {
      brightness = constrain((int)doc["bri"], 10, 255);
    }
    if (!midiLocked) {
      if (!doc["bpm"].isNull()) {
        bpm = constrain((float)doc["bpm"], 40.0f, 220.0f);
      }
      if (!doc["playing"].isNull()) {
        playing = (bool)doc["playing"];
      }
    }
  } else if (strcmp(cmd, "resync") == 0) {
    tickCount = 0;
    beatInBar = 0;
    barCount = 0;
    phase = 0.0f;
    internalPhaseAccum = 0.0f;
  }
}

// --- Broadcast state to Presto (~20 Hz) ---
void broadcastState() {
  JsonDocument doc;
  doc["type"] = "state";
  doc["bpm"]  = roundf(bpm * 10.0f) / 10.0f;
  doc["ph"]   = roundf(phase * 100.0f) / 100.0f;
  doc["beat"] = beatInBar;
  doc["bar"]  = barCount;
  doc["play"] = playing;
  doc["lock"] = midiLocked;
  doc["mode"] = gridMode;
  doc["bri"]  = brightness;

  char out[192];
  size_t n = serializeJson(doc, out, sizeof(out));
  udp.beginPacket(PRESTO_IP, UDP_PORT);
  udp.write((const uint8_t*)out, n);
  udp.endPacket();
}

void setup() {
  Serial.begin(115200);
  Serial2.begin(31250, SERIAL_8N1, MIDI_RX_PIN, MIDI_TX_PIN);

  FastLED.addLeds<WS2811, LED_PIN, RGB>(leds, NUM_LEDS);
  FastLED.setBrightness(brightness);
  fill_solid(leds, NUM_LEDS, CRGB::Black);
  FastLED.show();

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Connecting WiFi");
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 12000) {
    delay(250);
    Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("ESP32 IP: ");
    Serial.println(WiFi.localIP());
    // Compute subnet broadcast address automatically
    IPAddress ip = WiFi.localIP();
    IPAddress mask = WiFi.subnetMask();
    for (int i = 0; i < 4; i++) {
      PRESTO_IP[i] = ip[i] | (~mask[i]);
    }
    udp.begin(UDP_PORT);
  } else {
    Serial.println("WiFi failed - running standalone DIN MIDI + LEDs");
  }
}

void loop() {
  pollMidi();
  pollUdpCommands();

  unsigned long nowMs = millis();
  unsigned long dtMs = nowMs - lastFrameMs;
  if (dtMs >= 16) { // ~60 FPS LED grid refresh
    lastFrameMs = nowMs;
    updateInternalClock(dtMs);
    renderGrid();
  }

  if (WiFi.status() == WL_CONNECTED && (nowMs - lastBroadcastMs >= 50)) { // 20 Hz state sync
    lastBroadcastMs = nowMs;
    broadcastState();
  }
}
