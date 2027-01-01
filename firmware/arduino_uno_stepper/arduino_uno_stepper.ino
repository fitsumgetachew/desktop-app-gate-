/*
 * SIT SMART GATE
 * Arduino UNO + HC-05 / HC-06 + Stepper Driver        v3.1
 *
 * BLUETOOTH CONNECTION:
 *   HC-05 TXD -> Arduino Pin 11
 *   HC-05 RXD -> Arduino Pin 12 through voltage divider
 *
 * BLUETOOTH / USB COMMANDS:
 *   PING             -> PONG
 *   OPEN             -> ACK OPEN  (CCW motor direction)
 *   CLOSE            -> ACK CLOSE (CW motor direction)
 *   STOP             -> ACK STOP
 *   STATUS           -> STATUS MOVING CW / MOVING CCW / STOPPED
 *   SET STEPDELAY n  -> ACK SET STEPDELAY n   (n = 20..5000 us, else ERR RANGE)
 *                       Runtime override of STEP_DELAY; back to default on reset.
 *
 * BOARD SENDS ON ITS OWN:
 *   EVENT OPENED     when an OPEN reaches the CCW limit
 *   EVENT CLOSED     when a CLOSE reaches the CW limit
 *   EVENT BUTTON     when the push button is pressed
 *
 * PHYSICAL INPUTS:
 *   CW command  -> Pin 7 to GND
 *   CCW command -> Pin 8 to GND
 *   CCW limit   -> Pin 9 to GND
 *   CW limit    -> Pin 10 to GND
 *   Push button -> A0 to GND
 *
 * MOTOR:
 *   STEP -> Pin 2
 *   DIR  -> Pin 3
 */

#include <SoftwareSerial.h>

// ------------ PIN CONFIGURATION ------------

#define STEP_PIN 2
#define DIR_PIN  3

#define CW_PIN   7
#define CCW_PIN  8

#define CCW_STOP_PIN 9
#define CW_STOP_PIN  10

#define BT_RX_PIN 11
#define BT_TX_PIN 12

#define BTN_PIN A0
#define LED_PIN 13

#define STEP_DELAY 100          // default, microseconds per half step
#define STEP_DELAY_MIN 20
#define STEP_DELAY_MAX 5000
#define BT_BAUD 9600

// -------------------------------------------

SoftwareSerial BT(BT_RX_PIN, BT_TX_PIN);

String bufUsb = "";
String bufBt = "";

// Direction:
//  1  = CW
// -1  = CCW
//  0  = STOP

int remoteDirection = 0;

// Runtime settings. Start at the compiled defaults; the desktop app may
// override them with SET after it connects. A reset restores the defaults.
unsigned int stepDelay = STEP_DELAY;

int lastBtn = HIGH;
unsigned long lastEdge = 0;


// ------------ SEND TO BOTH LINKS ------------

void both(const char *line) {

  Serial.println(line);
  BT.println(line);
}


// ------------ COMMAND PROCESSING ------------

void handle(Stream &io, String cmd, bool fromBt) {

  cmd.trim();
  cmd.toUpperCase();

  if (cmd.length() == 0) return;

  String answer = "";

  if (cmd == "PING") {

    answer = "PONG";
  }

  // Bluetooth OPEN = CCW
  else if (cmd == "OPEN") {

    remoteDirection = -1;
    answer = "ACK OPEN";
  }

  // Bluetooth CLOSE = CW
  else if (cmd == "CLOSE") {

    remoteDirection = 1;
    answer = "ACK CLOSE";
  }

  else if (cmd == "STOP") {

    remoteDirection = 0;
    digitalWrite(STEP_PIN, LOW);

    answer = "ACK STOP";
  }

  else if (cmd == "STATUS") {

    bool cwLimit = (digitalRead(CW_STOP_PIN) == LOW);
    bool ccwLimit = (digitalRead(CCW_STOP_PIN) == LOW);

    if (remoteDirection == 1 && !cwLimit) {

      answer = "STATUS MOVING CW";
    }

    else if (remoteDirection == -1 && !ccwLimit) {

      answer = "STATUS MOVING CCW";
    }

    else {

      answer = "STATUS STOPPED";
    }
  }

  // SET <KEY> <VALUE>  — runtime override of a setting
  else if (cmd.startsWith("SET ")) {

    int sp = cmd.indexOf(' ', 4);
    String key = (sp > 0) ? cmd.substring(4, sp) : cmd.substring(4);
    long value = (sp > 0) ? cmd.substring(sp + 1).toInt() : -1;

    if (key == "STEPDELAY") {

      if (value >= STEP_DELAY_MIN && value <= STEP_DELAY_MAX) {

        stepDelay = (unsigned int)value;
        answer = "ACK SET STEPDELAY " + String(stepDelay);
      }

      else {

        answer = "ERR RANGE";
      }
    }

    else {

      answer = "ERR UNKNOWN";
    }
  }

  else {

    answer = "ERR UNKNOWN";
  }

  io.println(answer);

  // Bluetooth debugging through USB
  if (fromBt) {

    Serial.print("# BT <- ");
    Serial.print(cmd);
    Serial.print(" -> ");
    Serial.println(answer);
  }
}


// ------------ RECEIVE SERIAL DATA ------------

void pump(Stream &io, String &buf, bool fromBt) {

  while (io.available()) {

    char c = (char)io.read();

    // Accept both CR and LF
    if (c == '\n' || c == '\r') {

      if (buf.length() > 0) {

        handle(io, buf, fromBt);
        buf = "";
      }
    }

    else if (buf.length() < 64) {

      buf += c;
    }
  }
}


// ------------ MOTOR STEP GENERATION ------------

void generateStep() {

  digitalWrite(STEP_PIN, HIGH);
  delayMicroseconds(stepDelay);

  digitalWrite(STEP_PIN, LOW);
  delayMicroseconds(stepDelay);
}


// ------------ SETUP ------------

void setup() {

  pinMode(STEP_PIN, OUTPUT);
  pinMode(DIR_PIN, OUTPUT);

  pinMode(CW_PIN, INPUT_PULLUP);
  pinMode(CCW_PIN, INPUT_PULLUP);

  pinMode(CCW_STOP_PIN, INPUT_PULLUP);
  pinMode(CW_STOP_PIN, INPUT_PULLUP);

  pinMode(BTN_PIN, INPUT_PULLUP);
  pinMode(LED_PIN, OUTPUT);

  digitalWrite(STEP_PIN, LOW);
  digitalWrite(LED_PIN, LOW);

  Serial.begin(115200);
  BT.begin(BT_BAUD);

  delay(100);

  both("HELLO SIT-BARRIER-UNO-BT 3.1");
}


// ------------ MAIN LOOP ------------

void loop() {

  // 1. Receive Bluetooth commands
  pump(BT, bufBt, true);

  // 2. Receive USB commands
  pump(Serial, bufUsb, false);


  // 3. Read physical inputs

  bool cwCommand =
      (digitalRead(CW_PIN) == LOW);

  bool ccwCommand =
      (digitalRead(CCW_PIN) == LOW);

  bool ccwLimit =
      (digitalRead(CCW_STOP_PIN) == LOW);

  bool cwLimit =
      (digitalRead(CW_STOP_PIN) == LOW);


  // 4. Determine motor direction

  int direction = remoteDirection;

  // Physical inputs retain original direction logic
  // and override Bluetooth commands.

  if (cwCommand && !ccwCommand) {

    direction = 1;
  }

  else if (ccwCommand && !cwCommand) {

    direction = -1;
  }

  else if (cwCommand && ccwCommand) {

    direction = 0;
  }


  // 5. Limit switch protection
  //    A remote OPEN/CLOSE that reaches its limit is reported once,
  //    so the desktop app knows the arm is really up / down.

  if (direction == 1 && cwLimit) {

    if (remoteDirection == 1) both("EVENT CLOSED");

    direction = 0;
    remoteDirection = 0;
  }

  if (direction == -1 && ccwLimit) {

    if (remoteDirection == -1) both("EVENT OPENED");

    direction = 0;
    remoteDirection = 0;
  }


  // 6. Motor direction and movement

  if (direction == 1) {

    // CW
    digitalWrite(DIR_PIN, HIGH);
    digitalWrite(LED_PIN, HIGH);

    generateStep();
  }

  else if (direction == -1) {

    // CCW
    digitalWrite(DIR_PIN, LOW);
    digitalWrite(LED_PIN, HIGH);

    generateStep();
  }

  else {

    digitalWrite(STEP_PIN, LOW);
    digitalWrite(LED_PIN, LOW);
  }


  // 7. Physical push button event

  int b = digitalRead(BTN_PIN);

  if (b != lastBtn && millis() - lastEdge > 50) {

    lastBtn = b;
    lastEdge = millis();

    if (b == LOW) {

      both("EVENT BUTTON");
    }
  }
}
