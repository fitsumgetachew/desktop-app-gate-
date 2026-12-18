# Bluetooth test on Windows: Arduino UNO + HC-05 / HC-06

Goal: send `PING` and `OPEN` from a Windows PC to the UNO **over Bluetooth only**,
and see the UNO answer, with no data cable involved.

You need: Arduino UNO, HC-05/HC-06 module, a 1 kΩ and a 2 kΩ resistor, jumper
wires, a USB cable (for uploading only), and a USB power bank, phone charger or
9 V battery to power the UNO during the wireless test.

## Part 1 — Wire the module (UNO unplugged)

| Module pin | UNO pin |
|---|---|
| VCC | 5V |
| GND | GND |
| TXD | 10 |
| RXD | 11 **through a divider**: pin 11 → 1 kΩ → RXD, and RXD → 2 kΩ → GND |
| STATE, EN | not connected |

Optional: an LED is already on pin 13. A relay module IN can go on pin 7, a push
button between pin 2 and GND.

## Part 2 — Upload the sketch (USB cable)

1. Plug the UNO into the Windows PC with the USB cable.
2. Open `arduino_uno_bluetooth.ino` in Arduino IDE.
3. Tools → Board → **Arduino Uno**. Tools → Port → the UNO's port (e.g. `COM3`).
   No port? A clone board needs the **CH340** driver.
4. Click **Upload** and wait for "Done uploading".
5. Tools → Serial Monitor, set **115200 baud** and **Newline**. Press the UNO's
   reset button. You must see `HELLO SIT-BARRIER-UNO-BT 1.0`.
6. Type `PING` + Enter → `PONG`. Type `OPEN` + Enter → `ACK OPEN` and the
   L LED blinks once. The sketch works.
7. Close the Serial Monitor.

The module's red LED should now be **blinking fast**: powered, waiting for a
connection.

## Part 3 — Pair the module with Windows

1. Settings → Bluetooth & devices → turn Bluetooth **On**.
2. Windows 11 only: Settings → Bluetooth & devices → Devices → set
   **Bluetooth devices discovery** to **Advanced** (otherwise HC-05 may not show).
3. **Add device** → **Bluetooth** → pick **HC-05** (or HC-06, or an unnamed
   device). PIN: **1234** (if refused, **0000**).
4. It will show as **Paired**, not Connected. That is normal: it connects only
   when a program opens its port.

## Part 4 — Find the Bluetooth COM port

1. Settings → Bluetooth & devices → Devices → scroll down → **More Bluetooth
   settings** (Windows 10: Bluetooth & other devices → More Bluetooth options).
2. Open the **COM Ports** tab. Find the line **Outgoing — HC-05 'Dev B'** (or
   'SPP'). Note its number, e.g. **COM7**. Ignore the Incoming one.
3. No Outgoing line? Click **Add… → Outgoing → Browse → HC-05 → OK**.

## Part 5 — The wireless test

1. **Unplug the USB cable** from the UNO. Power the UNO from the power bank,
   phone charger or 9 V battery instead. Now there is no data cable.
2. In Arduino IDE: Tools → Port → **COM7** (the Bluetooth Outgoing port).
3. Open the Serial Monitor, line ending **Newline** (the baud box does not
   matter for Bluetooth). Opening can take 5–10 s; the module's LED changes
   from fast blinking to a slow double blink or steady light = connected.
4. Type and press Enter, one at a time:

| You type | UNO must answer | And you see |
|---|---|---|
| `PING` | `PONG` | |
| `OPEN` | `ACK OPEN` | L LED (and relay) on for 0.8 s |
| `STATUS` | `STATUS UNKNOWN` | |
| `HELLO` | `ERR UNKNOWN` | |
| press the pin 2 button | `EVENT BUTTON` appears by itself | this is the UNO talking first |

All five rows correct = **Bluetooth is working in both directions.** Walk 5–10 m
away with the PC and repeat `PING` to check range.

5. Close the Serial Monitor when done. Only one program can hold COM7 at a time.

## If it does not work

| Symptom | Fix |
|---|---|
| HC-05 does not appear in Add device | Module LED must blink fast. Check VCC/GND. Set discovery to Advanced (Part 3). |
| Pairing fails | Try PIN 0000. Remove the device in Windows and pair again. |
| Serial Monitor on COM7 opens, but `PING` gets nothing | Wiring: TXD→10 and RXD→11 swapped, divider missing, or the module is not at 9600 baud. Test Part 2 again with USB. |
| "Port busy" / cannot open COM7 | Another program or a phone is connected to the module. Close it. |
| Answers come but look like garbage | Baud mismatch between UNO and module: set `BT_BAUD` in the sketch to the module's baud. |

## After it works

Send the module's name and the COM port number back to the desktop team. The
Smart Gate app on Windows uses it as `BARRIER_TRANSPORT=serial`,
`BARRIER_SERIAL_PORT=COM7`. On Linux it connects by the module's MAC address.
