/*
 * SIT Smart Gate — barrier controller, Arduino UNO bench version (USB serial only).
 * Same protocol as the ESP32 firmware; no Bluetooth on an UNO.
 *
 *   PING -> PONG | OPEN -> ACK OPEN (pulses RELAY_PIN + LED 13 for 800 ms)
 *   CLOSE -> ERR UNKNOWN | STATUS -> STATUS UNKNOWN / STATUS MOVING
 *   Boot: HELLO SIT-BARRIER-UNO 1.0      Button on pin 2 to GND: EVENT BUTTON
 *
 * Serial Monitor: 115200 baud, line ending "Newline". Close the Serial
 * Monitor before the desktop app opens the port — only one program at a time.
 */
const int RELAY_PIN = 7;      // relay module IN (or just watch LED 13)
const int LED_PIN = 13;
const int BTN_PIN = 2;        // optional push button to GND
const unsigned long PULSE_MS = 800;

String buf;
unsigned long pulseUntil = 0;
int lastBtn = HIGH;
unsigned long lastEdge = 0;

void handle(String cmd) {
  cmd.trim(); cmd.toUpperCase();
  if (cmd.length() == 0) return;
  if (cmd == "PING")        Serial.println("PONG");
  else if (cmd == "OPEN") { digitalWrite(RELAY_PIN, HIGH); digitalWrite(LED_PIN, HIGH);
                            pulseUntil = millis() + PULSE_MS; Serial.println("ACK OPEN"); }
  else if (cmd == "STATUS") Serial.println(pulseUntil ? "STATUS MOVING" : "STATUS UNKNOWN");
  else                      Serial.println("ERR UNKNOWN");
}

void setup() {
  pinMode(RELAY_PIN, OUTPUT); digitalWrite(RELAY_PIN, LOW);
  pinMode(LED_PIN, OUTPUT);   digitalWrite(LED_PIN, LOW);
  pinMode(BTN_PIN, INPUT_PULLUP);
  Serial.begin(115200);
  delay(100);
  Serial.println("HELLO SIT-BARRIER-UNO 1.0");
}

void loop() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n') { handle(buf); buf = ""; }
    else if (c != '\r' && buf.length() < 64) buf += c;
  }
  if (pulseUntil && millis() >= pulseUntil) {
    digitalWrite(RELAY_PIN, LOW); digitalWrite(LED_PIN, LOW); pulseUntil = 0;
  }
  int b = digitalRead(BTN_PIN);
  if (b != lastBtn && millis() - lastEdge > 50) {
    lastBtn = b; lastEdge = millis();
    if (b == LOW) Serial.println("EVENT BUTTON");
  }
}
