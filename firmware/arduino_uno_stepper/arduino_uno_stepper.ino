// SIT Smart Gate - barrier controller: Arduino UNO + HC-05/HC-06 + stepper driver, v2.1
//
// Protocol (one ASCII line per message, "\n" terminated, reply within 3 s):
//   PING -> PONG | OPEN -> ACK OPEN (run CW to the open limit) | CLOSE -> ACK CLOSE (run CCW)
//   STOP -> ACK STOP | STATUS -> STATUS OPEN / CLOSED / MOVING / UNKNOWN | other -> ERR UNKNOWN
//   Board sends on its own: EVENT OPENED, EVENT CLOSED, EVENT BUTTON, EVENT FAULT TIMEOUT
//
// Wiring: HC-05 TXD -> D11, HC-05 RXD <- D12 (1k/2k divider), VCC 5V, GND.
//         Stepper driver STEP D2, DIR D3. Inputs to GND: CW D7, CCW D8,
//         CCW (closed) limit D9, CW (open) limit D10, button A0. LED D13 = moving.
#include <SoftwareSerial.h>

const uint8_t STEP_PIN = 2, DIR_PIN = 3;
const uint8_t CW_PIN = 7, CCW_PIN = 8;
const uint8_t CCW_LIMIT_PIN = 9, CW_LIMIT_PIN = 10;
const uint8_t BT_RX_PIN = 11, BT_TX_PIN = 12;
const uint8_t BTN_PIN = A0;
const unsigned long STEP_HALF_US = 500;     // 1 kHz step rate
const unsigned long MAX_RUN_MS = 15000;     // give up if no limit is reached in time
const unsigned long AUTO_CLOSE_MS = 0;      // ms open before closing by itself; 0 = never

SoftwareSerial bt(BT_RX_PIN, BT_TX_PIN);
char btBuf[16], usbBuf[16];
uint8_t btLen = 0, usbLen = 0;

int8_t remoteDir = 0;                       // 1 = CW (open), -1 = CCW (close), 0 = stop
int8_t movingDir = 0;
unsigned long runStart = 0, lastHalfStep = 0, openedAt = 0;
bool stepHigh = false;
int lastBtn = HIGH;
unsigned long lastEdge = 0;

bool atOpen()   { return digitalRead(CW_LIMIT_PIN) == LOW; }
bool atClosed() { return digitalRead(CCW_LIMIT_PIN) == LOW; }

void both(const __FlashStringHelper *line) { Serial.println(line); bt.println(line); }

void handle(Stream &io, const char *cmd) {
  if (!strcmp(cmd, "PING"))        io.println(F("PONG"));
  else if (!strcmp(cmd, "OPEN"))   { remoteDir = 1;  io.println(F("ACK OPEN")); }
  else if (!strcmp(cmd, "CLOSE"))  { remoteDir = -1; io.println(F("ACK CLOSE")); }
  else if (!strcmp(cmd, "STOP"))   { remoteDir = 0;  io.println(F("ACK STOP")); }
  else if (!strcmp(cmd, "STATUS")) {
    if (movingDir)      io.println(F("STATUS MOVING"));
    else if (atOpen())  io.println(F("STATUS OPEN"));
    else if (atClosed()) io.println(F("STATUS CLOSED"));
    else                io.println(F("STATUS UNKNOWN"));
  }
  else io.println(F("ERR UNKNOWN"));
}

void poll(Stream &io, char *buf, uint8_t &len) {
  while (io.available()) {
    char c = toupper(io.read());
    if (c == '\n') { buf[len] = '\0'; if (len) handle(io, buf); len = 0; }
    else if (c != '\r' && c != ' ' && len < sizeof(btBuf) - 1) buf[len++] = c;
  }
}

void setup() {
  pinMode(STEP_PIN, OUTPUT); pinMode(DIR_PIN, OUTPUT); pinMode(LED_BUILTIN, OUTPUT);
  const uint8_t inputs[] = {CW_PIN, CCW_PIN, CCW_LIMIT_PIN, CW_LIMIT_PIN, BTN_PIN};
  for (uint8_t p : inputs) pinMode(p, INPUT_PULLUP);
  Serial.begin(115200);
  bt.begin(9600);
  both(F("HELLO SIT-BARRIER-UNO-BT 2.1"));
}

void loop() {
  poll(bt, btBuf, btLen);
  poll(Serial, usbBuf, usbLen);

  // Physical switches override the remote; both pressed = stop.
  bool cw = digitalRead(CW_PIN) == LOW, ccw = digitalRead(CCW_PIN) == LOW;
  int8_t dir = remoteDir;
  if (cw != ccw) dir = cw ? 1 : -1; else if (cw && ccw) dir = 0;

  // Limits end a move and report it.
  if (dir == 1 && atOpen())    { dir = 0; if (remoteDir == 1)  { remoteDir = 0; both(F("EVENT OPENED")); openedAt = millis(); } }
  if (dir == -1 && atClosed()) { dir = 0; if (remoteDir == -1) { remoteDir = 0; both(F("EVENT CLOSED")); } }

  if (dir != movingDir) {                   // a move starts, ends or reverses
    movingDir = dir;
    runStart = millis();
    digitalWrite(DIR_PIN, dir == 1 ? HIGH : LOW);
    digitalWrite(LED_BUILTIN, dir != 0);
    if (!dir) { digitalWrite(STEP_PIN, LOW); stepHigh = false; }
  }

  if (movingDir) {
    if (millis() - runStart >= MAX_RUN_MS) { remoteDir = 0; movingDir = 0; digitalWrite(STEP_PIN, LOW); digitalWrite(LED_BUILTIN, LOW); both(F("EVENT FAULT TIMEOUT")); }
    else if (micros() - lastHalfStep >= STEP_HALF_US) { lastHalfStep = micros(); stepHigh = !stepHigh; digitalWrite(STEP_PIN, stepHigh); }
  }

  if (AUTO_CLOSE_MS > 0 && openedAt && !movingDir && atOpen() && millis() - openedAt >= AUTO_CLOSE_MS) { openedAt = 0; remoteDir = -1; }

  int b = digitalRead(BTN_PIN);
  if (b != lastBtn && millis() - lastEdge > 50) {
    lastBtn = b; lastEdge = millis();
    if (b == LOW) both(F("EVENT BUTTON"));
  }
}
