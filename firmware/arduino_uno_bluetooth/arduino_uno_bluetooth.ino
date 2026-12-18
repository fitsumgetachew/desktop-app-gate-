/*
 * SIT Smart Gate — barrier controller, Arduino UNO + HC-05 / HC-06 Bluetooth.
 * Bench version. Same protocol as the USB sketch, answered on BOTH links:
 *
 *   PING   -> PONG
 *   OPEN   -> ACK OPEN        (pulses RELAY_PIN and LED 13 for 800 ms)
 *   STATUS -> STATUS UNKNOWN  (STATUS MOVING during a pulse)
 *   other  -> ERR UNKNOWN
 *   Button on pin 2 to GND -> EVENT BUTTON, sent to both links
 *
 * WIRING (HC-05 / HC-06 module -> UNO)
 *   VCC   -> 5V
 *   GND   -> GND
 *   TXD   -> pin 10                (direct)
 *   RXD   -> pin 11 THROUGH A DIVIDER: pin 11 -- 1k -- RXD -- 2k -- GND
 *            (the module's RXD is 3.3 V; the UNO drives 5 V)
 *   STATE, EN -> not connected
 *   Optional: relay IN -> pin 7, push button pin 2 -> GND
 *
 * The module talks to the UNO at 9600 baud (factory default). If someone
 * changed it with AT commands, set BT_BAUD to match.
 *
 * The USB Serial Monitor (115200, Newline) still accepts commands, and shows
 * every Bluetooth exchange as "# BT <- ..." lines so you can watch the test.
 */
#include <SoftwareSerial.h>

const int BT_RX_PIN = 10;     // UNO receives here  <- module TXD
const int BT_TX_PIN = 11;     // UNO transmits here -> divider -> module RXD
const long BT_BAUD = 9600;
const int RELAY_PIN = 7;
const int LED_PIN = 13;
const int BTN_PIN = 2;
const unsigned long PULSE_MS = 800;

SoftwareSerial BT(BT_RX_PIN, BT_TX_PIN);

String bufUsb, bufBt;
unsigned long pulseUntil = 0;
int lastBtn = HIGH;
unsigned long lastEdge = 0;

String reply(String cmd) {
  if (cmd == "PING") return "PONG";
  if (cmd == "OPEN") {
    digitalWrite(RELAY_PIN, HIGH);
    digitalWrite(LED_PIN, HIGH);
    pulseUntil = millis() + PULSE_MS;
    return "ACK OPEN";
  }
  if (cmd == "STATUS") return pulseUntil ? "STATUS MOVING" : "STATUS UNKNOWN";
  return "ERR UNKNOWN";
}

void handle(Stream &io, String cmd, bool fromBt) {
  cmd.trim();
  cmd.toUpperCase();
  if (cmd.length() == 0) return;
  String answer = reply(cmd);
  io.println(answer);
  if (fromBt) {                         // mirror BT traffic to the USB monitor
    Serial.print("# BT <- ");
    Serial.print(cmd);
    Serial.print("   -> ");
    Serial.println(answer);
  }
}

void pump(Stream &io, String &buf, bool fromBt) {
  while (io.available()) {
    char c = (char)io.read();
    if (c == '\n') { handle(io, buf, fromBt); buf = ""; }
    else if (c != '\r' && buf.length() < 64) buf += c;
  }
}

void setup() {
  pinMode(RELAY_PIN, OUTPUT); digitalWrite(RELAY_PIN, LOW);
  pinMode(LED_PIN, OUTPUT);   digitalWrite(LED_PIN, LOW);
  pinMode(BTN_PIN, INPUT_PULLUP);
  Serial.begin(115200);
  BT.begin(BT_BAUD);
  delay(100);
  Serial.println("HELLO SIT-BARRIER-UNO-BT 1.0");
  BT.println("HELLO SIT-BARRIER-UNO-BT 1.0");
}

void loop() {
  pump(BT, bufBt, true);
  pump(Serial, bufUsb, false);

  if (pulseUntil && millis() >= pulseUntil) {
    digitalWrite(RELAY_PIN, LOW);
    digitalWrite(LED_PIN, LOW);
    pulseUntil = 0;
  }

  int b = digitalRead(BTN_PIN);
  if (b != lastBtn && millis() - lastEdge > 50) {
    lastBtn = b;
    lastEdge = millis();
    if (b == LOW) {
      Serial.println("EVENT BUTTON");
      BT.println("EVENT BUTTON");
    }
  }
}
