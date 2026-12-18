/*
 * SIT Smart Gate — barrier controller firmware (ESP32 reference, v1.0)
 *
 * One command handler, two links: USB serial AND Bluetooth Classic SPP.
 * The desktop app speaks the same protocol on either.
 *
 *   PC -> board        board -> PC
 *   PING               PONG
 *   OPEN               ACK OPEN            (then pulses the relay)
 *   CLOSE              ACK CLOSE           (pulses the close relay, if fitted)
 *   STATUS             STATUS OPEN | STATUS CLOSED | STATUS MOVING | STATUS UNKNOWN
 *                      EVENT OPENED / EVENT CLOSED      (limit switches, if fitted)
 *                      EVENT BUTTON                     (manual button pressed)
 *                      EVENT FAULT <text>
 *                      HELLO <name> <version>           once, on boot
 *                      ERR UNKNOWN | ERR BUSY
 *
 * Lines end with "\n" ("\r" ignored). Uppercase ASCII. Reply within 3 s —
 * the app treats silence as a dead link.
 *
 * Wiring (change the pins below to match the board):
 *   RELAY_OPEN   -> relay module IN, relay COM/NO across the barrier's
 *                   "OPEN" dry-contact input (same contact a push button uses).
 *   RELAY_CLOSE  -> optional second relay on the "CLOSE" input.
 *   SW_OPEN / SW_CLOSED -> optional limit switches to GND (INPUT_PULLUP).
 *   BTN_MANUAL   -> optional guard push button to GND (INPUT_PULLUP).
 *   USB          -> gate PC (also powers the board).
 *
 * Safety: the relay is only ever PULSED (PULSE_MS). The firmware never holds
 * it; the barrier's own controller handles motion, obstacle detection and
 * auto-close. OPEN during a pulse restarts the pulse and is acknowledged.
 */

#include "BluetoothSerial.h"

static const char* DEVICE_NAME = "SIT-BARRIER-1";   // one per gate: -1, -2 ...
static const char* FW_VERSION  = "1.0";

static const int RELAY_OPEN   = 23;
static const int RELAY_CLOSE  = -1;    // -1 = not fitted
static const int SW_OPEN      = -1;    // -1 = not fitted
static const int SW_CLOSED    = -1;
static const int BTN_MANUAL   = -1;
static const bool RELAY_ACTIVE_HIGH = true;
static const unsigned long PULSE_MS = 800;
static const unsigned long DEBOUNCE_MS = 50;

BluetoothSerial BT;
String bufUsb, bufBt;
unsigned long openPulseUntil = 0, closePulseUntil = 0;
int lastSwOpen = -1, lastSwClosed = -1, lastBtn = -1;
unsigned long lastEdge = 0;

void relay(int pin, bool on) {
  if (pin < 0) return;
  digitalWrite(pin, (on == RELAY_ACTIVE_HIGH) ? HIGH : LOW);
}

void both(const String& line) {          // every event goes to BOTH links
  Serial.println(line);
  if (BT.hasClient()) BT.println(line);
}

String statusText() {
  if (SW_OPEN < 0 && SW_CLOSED < 0) return openPulseUntil ? "STATUS MOVING" : "STATUS UNKNOWN";
  bool isOpen   = SW_OPEN   >= 0 && digitalRead(SW_OPEN)   == LOW;
  bool isClosed = SW_CLOSED >= 0 && digitalRead(SW_CLOSED) == LOW;
  if (isOpen && !isClosed) return "STATUS OPEN";
  if (isClosed && !isOpen) return "STATUS CLOSED";
  return "STATUS MOVING";
}

void handle(Stream& io, String cmd) {
  cmd.trim(); cmd.toUpperCase();
  if (cmd.length() == 0) return;
  if (cmd == "PING") {
    io.println("PONG");
  } else if (cmd == "OPEN") {
    relay(RELAY_OPEN, true);
    openPulseUntil = millis() + PULSE_MS;
    io.println("ACK OPEN");
  } else if (cmd == "CLOSE") {
    if (RELAY_CLOSE < 0) { io.println("ERR UNKNOWN"); return; }
    relay(RELAY_CLOSE, true);
    closePulseUntil = millis() + PULSE_MS;
    io.println("ACK CLOSE");
  } else if (cmd == "STATUS") {
    io.println(statusText());
  } else {
    io.println("ERR UNKNOWN");
  }
}

void pump(Stream& io, String& buf) {
  while (io.available()) {
    char c = (char)io.read();
    if (c == '\n') { handle(io, buf); buf = ""; }
    else if (c != '\r' && buf.length() < 64) buf += c;
  }
}

void pollInputs() {
  unsigned long now = millis();
  if (now - lastEdge < DEBOUNCE_MS) return;
  if (SW_OPEN >= 0) {
    int v = digitalRead(SW_OPEN);
    if (v != lastSwOpen) { lastSwOpen = v; lastEdge = now; if (v == LOW) both("EVENT OPENED"); }
  }
  if (SW_CLOSED >= 0) {
    int v = digitalRead(SW_CLOSED);
    if (v != lastSwClosed) { lastSwClosed = v; lastEdge = now; if (v == LOW) both("EVENT CLOSED"); }
  }
  if (BTN_MANUAL >= 0) {
    int v = digitalRead(BTN_MANUAL);
    if (v != lastBtn) { lastBtn = v; lastEdge = now; if (v == LOW) both("EVENT BUTTON"); }
  }
}

void setup() {
  pinMode(RELAY_OPEN, OUTPUT); relay(RELAY_OPEN, false);
  if (RELAY_CLOSE >= 0) { pinMode(RELAY_CLOSE, OUTPUT); relay(RELAY_CLOSE, false); }
  if (SW_OPEN   >= 0) pinMode(SW_OPEN,   INPUT_PULLUP);
  if (SW_CLOSED >= 0) pinMode(SW_CLOSED, INPUT_PULLUP);
  if (BTN_MANUAL >= 0) pinMode(BTN_MANUAL, INPUT_PULLUP);
  Serial.begin(115200);
  BT.begin(DEVICE_NAME);              // Bluetooth Classic SPP, channel 1
  delay(200);
  both(String("HELLO ") + DEVICE_NAME + " " + FW_VERSION);
}

void loop() {
  pump(Serial, bufUsb);
  pump(BT, bufBt);
  unsigned long now = millis();
  if (openPulseUntil  && now >= openPulseUntil)  { relay(RELAY_OPEN,  false); openPulseUntil  = 0; }
  if (closePulseUntil && now >= closePulseUntil) { relay(RELAY_CLOSE, false); closePulseUntil = 0; }
  pollInputs();
}
