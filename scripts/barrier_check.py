#!/usr/bin/env python3
"""Prove the barrier controller link with the app's own code — before and
after installation, and whenever the arm "did not open".

    # 1. What serial ports does this PC see?
    .venv/bin/python scripts/barrier_check.py list

    # 2. USB cable
    .venv/bin/python scripts/barrier_check.py serial --port /dev/ttyUSB0

    # 3. Bluetooth (pair the board with the OS first)
    .venv/bin/python scripts/barrier_check.py bluetooth --mac AA:BB:CC:DD:EE:FF

    # No hardware yet? Prove this PC and this code over a virtual cable:
    .venv/bin/python scripts/barrier_check.py selftest

    # Raw terminal: see every byte the board sends (garbage = baud mismatch),
    # type commands by hand. Ctrl-C to quit.
    .venv/bin/python scripts/barrier_check.py monitor --mac AA:BB:CC:DD:EE:FF
    .venv/bin/python scripts/barrier_check.py monitor --port /dev/ttyUSB0

    # Stand in for the board on one end of a virtual cable (see selftest)
    .venv/bin/python scripts/barrier_check.py fake --port /dev/pts/7

Each check sends PING, STATUS, OPEN, STATUS through the SAME BarrierLink the
desktop app uses, waits for every acknowledgement, then listens for a while so
anything the board sends on its own (EVENT ..., the two-way part) is shown.

Exit code 0 = every command acknowledged. Anything else: do not sign off.
Add --listen 0 to skip the listening phase.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from smart_gate.services.barrier_link import (  # noqa: E402
    BarrierLink,
    BluetoothTransport,
    SerialTransport,
    TransportError,
)

SEQUENCE = ["PING", "STATUS", "OPEN", "STATUS"]

# The link logs its own warnings; this tool already prints every outcome, so
# silence the duplicates.
import logging  # noqa: E402

logging.getLogger("smart_gate").setLevel(logging.CRITICAL)


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


class Printer:
    def __init__(self) -> None:
        self.connected = threading.Event()
        self.dropped = threading.Event()
        self.replies: dict[str, tuple[str | None, bool]] = {}
        self.events: list[str] = []
        self.lock = threading.Condition()

    def on_link(self, connected: bool, message: str) -> None:
        log(("LINK UP    " if connected else "LINK DOWN  ") + message)
        if connected:
            self.connected.set()
        else:
            self.dropped.set()

    def on_reply(self, command: str, reply, ok: bool) -> None:
        log(f"  -> {command:<7} <- {reply or '(no reply within timeout)'}  {'OK' if ok else 'FAIL'}")
        with self.lock:
            self.replies[command] = (reply, ok)
            self.lock.notify_all()

    def on_event(self, line: str) -> None:
        log(f"  EVENT from board: {line}")
        self.events.append(line)


def run_check(factory, listen_seconds: int, wait: bool = False, extra=()) -> int:
    printer = Printer()
    # In wait mode retry every few seconds instead of backing off to 30 s, so
    # the test starts within moments of the other side becoming ready.
    link = BarrierLink(factory, listener=printer, max_backoff=3.0 if wait else 30.0)
    link.start()
    try:
        if wait:
            log("WAITING for the board to answer. Leave this running; Ctrl-C to give up.")
            log("Each LINK DOWN line is one attempt. It stops as soon as the board replies PONG.")
            while not printer.connected.wait(1):
                pass
        elif not printer.connected.wait(15):
            log("RESULT: could not connect (see LINK DOWN above)")
            return 2
        all_ok = True
        for command in SEQUENCE + [c.strip().upper() for c in extra if c.strip()]:
            printer.replies.pop(command, None)
            link.send(command)
            with printer.lock:
                if not printer.lock.wait_for(lambda: command in printer.replies, timeout=6):
                    log(f"  -> {command:<7} <- (link gave up)  FAIL")
                    all_ok = False
                    break
                _, ok = printer.replies[command]
            all_ok = all_ok and ok
            if printer.dropped.is_set():
                all_ok = False
                break
            time.sleep(0.3)
        if listen_seconds > 0 and all_ok:
            log(f"Listening {listen_seconds}s for anything the board sends on its own "
                "(press its button / move the arm now)...")
            time.sleep(listen_seconds)
            log(f"  {len(printer.events)} unsolicited line(s) received")
        if all_ok:
            log("RESULT: ALL COMMANDS ACKNOWLEDGED — this link is trustworthy")
            return 0
        log("RESULT: FAILURES ABOVE — do not sign off this link")
        return 1
    finally:
        link.stop()


# ── Fake board (for selftest and bench work) ───────────────────────────


class FakeBoard:
    """Speaks the protocol on a serial port like the ESP32 firmware does.
    ``mute`` lists commands to leave unanswered, to rehearse a bad board."""

    def __init__(self, port: str, baud: int, mute, stop: threading.Event) -> None:
        self.port, self.baud, self.stop = port, baud, stop
        self.mute = {m.upper() for m in mute}
        self.state = "CLOSED"

    def run(self) -> None:
        import serial

        while not self.stop.is_set():
            try:
                self._serve()
            except serial.SerialException as exc:
                # The app end re-opened the virtual cable; come back up.
                log(f"  FAKE  port hiccup ({exc.__class__.__name__}) — reopening")
                time.sleep(0.3)

    def _serve(self) -> None:
        import serial

        with serial.Serial(self.port, self.baud, timeout=0.2) as link:
            link.write(b"HELLO FAKE-BARRIER 1.0\n")
            buf = b""
            while not self.stop.is_set():
                chunk = link.read(64)
                if not chunk:
                    continue
                buf += chunk
                while b"\n" in buf:
                    raw, _, buf = buf.partition(b"\n")
                    cmd = raw.decode(errors="replace").strip().upper()
                    if not cmd:
                        continue
                    if cmd in self.mute:
                        log(f"  FAKE  <- {cmd}  (deliberately silent)")
                        continue
                    reply = self.reply(cmd)
                    link.write((reply + "\n").encode())
                    log(f"  FAKE  <- {cmd}  -> {reply}")
                    if cmd == "OPEN":
                        # Two-way: the arm reports when it is actually up.
                        link.write(b"EVENT OPENED\n")

    def reply(self, cmd: str) -> str:
        if cmd == "PING":
            return "PONG"
        if cmd == "STATUS":
            return f"STATUS {self.state}"
        if cmd == "OPEN":
            self.state = "OPEN"
            return "ACK OPEN"
        if cmd == "CLOSE":
            self.state = "CLOSED"
            return "ACK CLOSE"
        if cmd.startswith("SET "):
            parts = cmd.split()
            if len(parts) == 3 and parts[2].lstrip("-").isdigit():
                return f"ACK SET {parts[1]} {int(parts[2])}"
            return "ERR RANGE"
        return "ERR UNKNOWN"


def run_selftest() -> int:
    """Two passes over a socat virtual cable: a healthy board must PASS, a
    board that ignores OPEN must FAIL. A checker that only says PASS is
    worthless."""
    if not shutil.which("socat"):
        log("selftest needs socat:  sudo apt install socat")
        return 2
    proc = subprocess.Popen(
        ["socat", "-d", "-d", "pty,raw,echo=0", "pty,raw,echo=0"],
        stderr=subprocess.PIPE, text=True,
    )
    ptys: list[str] = []
    try:
        while len(ptys) < 2:
            line = proc.stderr.readline()
            if not line:
                log("socat did not report two PTYs")
                return 2
            found = re.search(r"(/dev/pts/\d+)", line)
            if found:
                ptys.append(found.group(1))
        app_end, board_end = ptys
        log(f"virtual cable: app={app_end}  board={board_end}")
        overall = True
        for label, mute, expect in (("healthy board", [], 0), ("board that ignores OPEN", ["OPEN"], 1)):
            log(f"--- pass: {label} (expect {'PASS' if expect == 0 else 'FAIL'}) ---")
            stop = threading.Event()
            thread = threading.Thread(
                target=FakeBoard(board_end, 115200, mute, stop).run, daemon=True
            )
            thread.start()
            got = run_check(lambda: SerialTransport(app_end, 115200), listen_seconds=1)
            stop.set()
            thread.join(3)
            if got == expect:
                log(f"pass OK — checker reported {'PASS' if got == 0 else 'FAIL'} as it should")
            else:
                log(f"pass WRONG — checker reported {got}, expected {expect}")
                overall = False
        log("SELFTEST RESULT: " + ("OK — this PC and this code are sound; failures from "
                                   "here on are the board or the cable" if overall else
                                   "THE CHECKER ITSELF MISBEHAVED"))
        return 0 if overall else 1
    finally:
        proc.terminate()
        try:
            proc.wait(3)
        except subprocess.TimeoutExpired:
            proc.kill()


def run_monitor(port: str | None, baud: int, mac: str | None, channel: int) -> int:
    """Raw two-way terminal. Prints every received chunk exactly (repr), so
    "nothing at all" and "garbage" can be told apart, and sends what you type
    with a newline. No protocol logic at all — this is below BarrierLink."""
    import socket

    if mac:
        sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        sock.settimeout(10)
        log(f"connecting to {mac} channel {channel} ...")
        sock.connect((mac, channel))
        sock.settimeout(0.2)

        def read() -> bytes:
            try:
                data = sock.recv(256)
            except socket.timeout:
                return b""
            if not data:
                raise TransportError("remote closed the connection")
            return data

        write = lambda b: sock.sendall(b)  # noqa: E731
        close = sock.close
    else:
        import serial

        ser = serial.Serial(port, baud, timeout=0.2)
        log(f"opened {port} @ {baud} (board may reset; wait 2 s)")
        read = lambda: ser.read(256)  # noqa: E731
        write = lambda b: (ser.write(b), ser.flush())  # noqa: E731
        close = ser.close

    log("CONNECTED. Type a command and press Enter (PING, OPEN, STATUS). Ctrl-C quits.")
    log("Every byte received is printed as  <- b'...'  — nothing printed = nothing received.")
    stop = threading.Event()
    total = {"bytes": 0}

    def reader() -> None:
        while not stop.is_set():
            try:
                data = read()
            except Exception as exc:
                log(f"read stopped: {exc}")
                stop.set()
                return
            if data:
                total["bytes"] += len(data)
                log(f"  <- {data!r}")

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        for line in sys.stdin:
            if stop.is_set():
                break
            text = line.strip()
            if not text:
                continue
            write((text + "\n").encode("ascii", errors="replace"))
            log(f"  -> {text!r} sent")
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        thread.join(1)
        close()
        log(f"closed. {total['bytes']} byte(s) received in total.")
    return 0


def list_ports() -> int:
    from serial.tools import list_ports as lp

    # Legacy motherboard UARTs (ttyS*, "n/a") are never the board; hide them.
    ports = [p for p in lp.comports() if (p.description or "n/a") != "n/a" or p.vid]
    if not ports:
        print("no USB serial device found (cable plugged in? data cable, not charge-only? driver installed?)")
        return 1
    for port in ports:
        print(f"  {port.device:<16} {port.description}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("list", help="list serial ports")
    s = sub.add_parser("serial", help="check a USB / COM port link")
    s.add_argument("--port", required=True)
    s.add_argument("--baud", type=int, default=115200)
    s.add_argument("--listen", type=int, default=10)
    s.add_argument("--wait", action="store_true", help="keep retrying until the board answers")
    s.add_argument("--send", action="append", default=[], metavar="CMD",
                   help='extra command after the standard ones, e.g. --send "SET STEPDELAY 80"')
    b = sub.add_parser("bluetooth", help="check a Bluetooth Classic SPP link")
    b.add_argument("--mac", required=True)
    b.add_argument("--channel", type=int, default=1)
    b.add_argument("--listen", type=int, default=10)
    b.add_argument("--wait", action="store_true", help="keep retrying until the board answers")
    b.add_argument("--send", action="append", default=[], metavar="CMD",
                   help='extra command after the standard ones, e.g. --send "SET STEPDELAY 80"')
    sub.add_parser("selftest", help="prove this checker over a virtual cable")
    m = sub.add_parser("monitor", help="raw two-way terminal (serial or Bluetooth)")
    m.add_argument("--port")
    m.add_argument("--baud", type=int, default=115200)
    m.add_argument("--mac")
    m.add_argument("--channel", type=int, default=1)
    f = sub.add_parser("fake", help="act as the barrier board on a serial port")
    f.add_argument("--port", required=True)
    f.add_argument("--baud", type=int, default=115200)
    f.add_argument("--mute", nargs="*", default=[], help="commands to leave unanswered")
    args = parser.parse_args()

    if args.mode == "list":
        return list_ports()
    if args.mode == "selftest":
        return run_selftest()
    if args.mode == "monitor":
        if not (args.port or args.mac):
            parser.error("monitor needs --port or --mac")
        return run_monitor(args.port, args.baud, args.mac, args.channel)
    if args.mode == "fake":
        log(f"FAKE BOARD on {args.port} @ {args.baud} — Ctrl-C to stop")
        try:
            FakeBoard(args.port, args.baud, args.mute, threading.Event()).run()
        except KeyboardInterrupt:
            pass
        return 0
    if args.mode == "serial":
        return run_check(lambda: SerialTransport(args.port, args.baud), args.listen, args.wait, args.send)
    return run_check(lambda: BluetoothTransport(args.mac, args.channel), args.listen, args.wait, args.send)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log("stopped by you (Ctrl-C)")
        sys.exit(130)
    except TransportError as exc:
        log(f"transport error: {exc}")
        sys.exit(2)
