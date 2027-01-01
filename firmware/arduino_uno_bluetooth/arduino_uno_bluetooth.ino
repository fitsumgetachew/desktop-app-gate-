// SIT Smart Gate - barrier controller: Arduino UNO + HC-05/HC-06 Bluetooth, v1.1
// Protocol: one ASCII line per message, ending with "\n". Reply within 3 s.
//   PING -> PONG | OPEN -> ACK OPEN | STATUS -> STATUS UNKNOWN / MOVING | other -> ERR UNKNOWN
// Wiring: module TXD -> D10, module RXD -> D11 (via 1k/2k divider), VCC -> 5V, GND -> GND.
//         Relay IN -> D7. The USB cable accepts the same commands at 115200.
#include <SoftwareSerial.h>

const uint8_t RELAY_PIN = 7;
const uint8_t RELAY_ON = HIGH;        // set LOW for an active-low relay module
const unsigned long PULSE_MS = 800;

SoftwareSerial bt(10, 11);            // RX, TX
char btBuf[16], usbBuf[16];
uint8_t btLen = 0, usbLen = 0;
unsigned long pulseStart = 0;
bool pulsing = false;

void handle(Stream &io, const char *cmd) {
  if (!strcmp(cmd, "PING")) {
    io.println(F("PONG"));
  } else if (!strcmp(cmd, "OPEN")) {
    digitalWrite(RELAY_PIN, RELAY_ON);
    digitalWrite(LED_BUILTIN, HIGH);
    pulseStart = millis();
    pulsing = true;
    io.println(F("ACK OPEN"));
  } else if (!strcmp(cmd, "STATUS")) {
    io.println(pulsing ? F("STATUS MOVING") : F("STATUS UNKNOWN"));
  } else {
    io.println(F("ERR UNKNOWN"));
  }
}

void poll(Stream &io, char *buf, uint8_t &len) {
  while (io.available()) {
    char c = toupper(io.read());
    if (c == '\n') {
      buf[len] = '\0';
      if (len) handle(io, buf);
      len = 0;
    } else if (c != '\r' && c != ' ' && len < sizeof(btBuf) - 1) {
      buf[len++] = c;
    }
  }
}

void setup() {
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, !RELAY_ON);
  pinMode(LED_BUILTIN, OUTPUT);
  Serial.begin(115200);
  bt.begin(9600);                     // HC-05/HC-06 factory default
  Serial.println(F("HELLO SIT-BARRIER-UNO-BT 1.1"));
  bt.println(F("HELLO SIT-BARRIER-UNO-BT 1.1"));
}

void loop() {
  poll(bt, btBuf, btLen);
  poll(Serial, usbBuf, usbLen);
  if (pulsing && millis() - pulseStart >= PULSE_MS) {   // overflow-safe
    digitalWrite(RELAY_PIN, !RELAY_ON);
    digitalWrite(LED_BUILTIN, LOW);
    pulsing = false;
  }
}
