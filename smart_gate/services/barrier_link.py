"""Two-way link to the barrier controller, over a USB cable or Bluetooth.

The barrier controller is a small board (ESP32 reference firmware in
``firmware/esp32_barrier/``) that pulses the barrier's OPEN input. Both
transports carry the same newline-delimited ASCII protocol, so the hardware
side needs exactly one command handler:

    PC -> controller          controller -> PC
    PING                      PONG
    OPEN                      ACK OPEN      (or ERR <reason>)
    CLOSE                     ACK CLOSE     (or ERR <reason>)
    STATUS                    STATUS OPEN | STATUS CLOSED | STATUS MOVING | STATUS UNKNOWN
    SET <KEY> <VALUE>         ACK SET <KEY> <VALUE>   (or ERR RANGE / ERR UNKNOWN)
                              EVENT <...>   unsolicited, at any time
                              HELLO <name> <version>   once, on boot

Every command must be answered within ``ACK_TIMEOUT`` seconds. A command that
gets no answer is treated as FAILED and the link is torn down and re-opened:
an actuator that does not confirm is a link we refuse to trust.

Design rules, in order of importance:

1. Nothing here may block or fail the gate decision. ``send()`` only enqueues;
   all I/O happens on this module's own thread; every outcome is reported
   through callbacks and the caller never waits.
2. The link is always listening. The read loop runs between commands too, so
   an ``EVENT`` the controller sends on its own (a limit switch, a manual
   button, a fault) reaches the app immediately. That is the two-way part.
3. Transports are dumb. They open, close, write a line and read a line. All
   protocol knowledge lives in ``BarrierLink`` so a transport can be swapped,
   or faked in a test, without touching the protocol.

Auto-close (until the gate has its own sensor): with ``auto_close_seconds``
set, the link sends ``CLOSE`` that many seconds after the barrier was last
confirmed open (``ACK OPEN``, or the board's own ``EVENT OPENED``). Another
OPEN restarts the countdown; ``ACK CLOSE``, ``EVENT CLOSED`` or a FAULT cancels
it. Unlike a queued OPEN, a pending close is *kept* across a reconnect: the
car may be long gone, but the arm is still up.

Board tuning: ``setup_commands`` (normally ``SET`` lines built by
``tuning_commands`` from the BARRIER_TUNING setting) are sent every time the
link comes up, right after the connect PING. The board keeps its compiled
defaults; the app owns the overrides and re-applies them on every connect, so
nothing needs to be stored on the board.

No Qt here: the app adapts the callbacks to signals in ``main.py`` and the
check tool in ``scripts/barrier_check.py`` prints them.
"""

from __future__ import annotations

import logging
import queue
import re
import socket
import threading
import time
from typing import Callable, Iterable, Optional, Protocol, Sequence

logger = logging.getLogger(__name__)

# Protocol constants — these are the contract with the hardware team.
ACK_TIMEOUT = 3.0          # s a controller may take to answer any command
PING_INTERVAL = 20.0       # s of idle after which the link proves itself alive
LINE_ENCODING = "ascii"
MAX_LINE = 128

CMD_PING = "PING"
CMD_OPEN = "OPEN"
CMD_CLOSE = "CLOSE"
CMD_STATUS = "STATUS"
CMD_SET = "SET"
COMMANDS = (CMD_PING, CMD_OPEN, CMD_CLOSE, CMD_STATUS, CMD_SET)

_TUNING_TOKEN = re.compile(r"^([A-Z][A-Z0-9_]*)=(-?\d+)$")


def tuning_commands(text: str) -> list[str]:
    """Turn ``"STEPDELAY=80 MAXRUN=15000"`` into ``["SET STEPDELAY 80", ...]``.

    Pairs are separated by spaces, commas or semicolons; keys are upper-cased.
    Raises ValueError on anything else, so the settings page can refuse it.
    """
    commands: list[str] = []
    for token in re.split(r"[\s,;]+", (text or "").strip()):
        if not token:
            continue
        match = _TUNING_TOKEN.match(token.upper())
        if not match:
            raise ValueError(
                f"Board parameter {token!r} must look like KEY=NUMBER, e.g. STEPDELAY=100"
            )
        commands.append(f"{CMD_SET} {match.group(1)} {match.group(2)}")
    return commands

TRANSPORT_NONE = "none"
TRANSPORT_SERIAL = "serial"
TRANSPORT_BLUETOOTH = "bluetooth"
TRANSPORTS = (TRANSPORT_NONE, TRANSPORT_SERIAL, TRANSPORT_BLUETOOTH)

DEFAULT_BAUD = 115200
DEFAULT_BT_CHANNEL = 1

# Reconnect backoff bounds.
_RECONNECT_MIN = 1.0
_RECONNECT_MAX = 30.0
# How long a transport read blocks before returning "nothing yet". Short, so
# stop() and queued commands are picked up promptly.
_POLL_SECONDS = 0.2
# ESP32 dev boards reset when the USB port is opened (DTR). Give the firmware
# time to boot before the first command or PING is eaten by the boot banner.
_SERIAL_SETTLE_SECONDS = 2.0
_CONNECT_TIMEOUT = 10.0


class TransportError(Exception):
    """The link is gone: port unplugged, socket closed, device out of range."""


# ── Transports ────────────────────────────────────────────────────────────


class LineTransport(Protocol):
    """A bidirectional byte pipe that speaks in lines."""

    def open(self) -> None: ...
    def close(self) -> None: ...
    def write_line(self, line: str) -> None: ...
    def read_line(self) -> Optional[str]:
        """Return the next complete line, or None if none arrived within the
        poll interval. Raise TransportError once the link is dead."""
        ...
    def describe(self) -> str: ...


class _LineBuffer:
    """Turns arbitrary byte chunks into complete, stripped lines."""

    def __init__(self) -> None:
        self._buf = b""

    def feed(self, chunk: bytes) -> list[str]:
        self._buf += chunk
        lines: list[str] = []
        while b"\n" in self._buf:
            raw, _, self._buf = self._buf.partition(b"\n")
            text = raw.decode(LINE_ENCODING, errors="replace").strip()
            if text:
                lines.append(text[:MAX_LINE])
        if len(self._buf) > MAX_LINE * 4:
            # Garbage with no newline (wrong baud rate, boot noise): drop it
            # rather than grow forever.
            self._buf = b""
        return lines


class SerialTransport:
    """USB cable (or any OS serial port, including a Bluetooth COM port)."""

    def __init__(self, port: str, baud: int = DEFAULT_BAUD) -> None:
        self.port = port
        self.baud = int(baud)
        self._ser = None
        self._lines = _LineBuffer()
        self._pending: list[str] = []

    def describe(self) -> str:
        return f"USB {self.port} @ {self.baud}"

    def open(self) -> None:
        try:
            import serial  # pyserial
        except ImportError as exc:  # pragma: no cover - packaging error
            raise TransportError("pyserial is not installed") from exc
        try:
            self._ser = serial.Serial(self.port, self.baud, timeout=_POLL_SECONDS)
        except (serial.SerialException, OSError, ValueError) as exc:
            raise TransportError(f"cannot open {self.port}: {exc}") from exc
        time.sleep(_SERIAL_SETTLE_SECONDS)
        try:
            self._ser.reset_input_buffer()
        except Exception:
            pass
        self._lines = _LineBuffer()
        self._pending = []

    def close(self) -> None:
        ser, self._ser = self._ser, None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass

    def write_line(self, line: str) -> None:
        if self._ser is None:
            raise TransportError("serial port is not open")
        try:
            self._ser.write((line + "\n").encode(LINE_ENCODING))
            self._ser.flush()
        except Exception as exc:
            raise TransportError(f"write failed on {self.port}: {exc}") from exc

    def read_line(self) -> Optional[str]:
        if self._pending:
            return self._pending.pop(0)
        if self._ser is None:
            raise TransportError("serial port is not open")
        try:
            waiting = self._ser.in_waiting
            chunk = self._ser.read(waiting if waiting else 1)
        except Exception as exc:
            raise TransportError(f"read failed on {self.port}: {exc}") from exc
        if not chunk:
            return None
        self._pending.extend(self._lines.feed(chunk))
        return self._pending.pop(0) if self._pending else None


class BluetoothTransport:
    """Bluetooth Classic SPP (RFCOMM) straight to the controller's address.

    The device must be paired with the OS first. On a machine whose Python has
    no Bluetooth sockets, pair the device and use the COM / rfcomm port the OS
    creates with ``SerialTransport`` instead — same protocol, same result.
    """

    def __init__(self, mac: str, channel: int = DEFAULT_BT_CHANNEL) -> None:
        self.mac = mac.strip().upper()
        self.channel = int(channel)
        self._sock: Optional[socket.socket] = None
        self._lines = _LineBuffer()
        self._pending: list[str] = []

    def describe(self) -> str:
        return f"Bluetooth {self.mac} ch{self.channel}"

    def open(self) -> None:
        if not hasattr(socket, "AF_BLUETOOTH"):
            raise TransportError(
                "this Python has no Bluetooth sockets — pair the controller and "
                "use its serial (COM/rfcomm) port with the 'serial' transport"
            )
        try:
            sock = socket.socket(
                socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM
            )
        except OSError as exc:
            raise TransportError(f"Bluetooth socket unavailable: {exc}") from exc
        sock.settimeout(_CONNECT_TIMEOUT)
        try:
            sock.connect((self.mac, self.channel))
        except OSError as exc:
            sock.close()
            raise TransportError(
                f"cannot connect to {self.mac} channel {self.channel}: {exc} "
                "(paired? powered? in range?)"
            ) from exc
        sock.settimeout(_POLL_SECONDS)
        self._sock = sock
        self._lines = _LineBuffer()
        self._pending = []

    def close(self) -> None:
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def write_line(self, line: str) -> None:
        if self._sock is None:
            raise TransportError("Bluetooth socket is not open")
        try:
            self._sock.sendall((line + "\n").encode(LINE_ENCODING))
        except OSError as exc:
            raise TransportError(f"write failed to {self.mac}: {exc}") from exc

    def read_line(self) -> Optional[str]:
        if self._pending:
            return self._pending.pop(0)
        if self._sock is None:
            raise TransportError("Bluetooth socket is not open")
        try:
            chunk = self._sock.recv(256)
        except socket.timeout:
            return None
        except OSError as exc:
            raise TransportError(f"read failed from {self.mac}: {exc}") from exc
        if not chunk:
            raise TransportError(f"{self.mac} closed the connection")
        self._pending.extend(self._lines.feed(chunk))
        return self._pending.pop(0) if self._pending else None


# ── The link ──────────────────────────────────────────────────────────────


class BarrierListener(Protocol):
    """What the link reports. Called on the link thread — keep them cheap."""

    def on_link(self, connected: bool, message: str) -> None: ...
    def on_reply(self, command: str, reply: Optional[str], ok: bool) -> None: ...
    def on_event(self, line: str) -> None: ...


def is_reply_to(command: str, line: str) -> bool:
    """Is this line the controller's answer to ``command``?

    Anything else that arrives while waiting is an unsolicited event and is
    routed as such — an ``EVENT OPENED`` landing between ``OPEN`` and
    ``ACK OPEN`` must not be mistaken for the acknowledgement.
    """
    upper = line.upper()
    if upper.startswith("ERR"):
        return True
    if command == CMD_PING:
        return upper == "PONG"
    if command == CMD_STATUS:
        return upper.startswith("STATUS")
    if command.startswith(CMD_SET + " "):
        # The board echoes the value it actually applied.
        return upper.startswith(f"ACK {CMD_SET} ")
    return upper == f"ACK {command}"


def reply_is_ok(command: str, line: str) -> bool:
    return is_reply_to(command, line) and not line.upper().startswith("ERR")


class BarrierLink(threading.Thread):
    """Owns one transport, keeps it alive, and runs the protocol on it.

    Implements the app's ``BarrierController`` protocol (``signal_open``), so it
    can sit behind ``safe_signal_open`` unchanged.
    """

    def __init__(
        self,
        transport_factory: Callable[[], LineTransport],
        listener: Optional[BarrierListener] = None,
        ack_timeout: float = ACK_TIMEOUT,
        ping_interval: float = PING_INTERVAL,
        settle_seconds: float = 0.0,
        max_backoff: float = _RECONNECT_MAX,
        after: Optional["BarrierLink"] = None,
        auto_close_seconds: float = 0.0,
        setup_commands: Sequence[str] = (),
    ) -> None:
        super().__init__(name="BarrierLink", daemon=True)
        self._factory = transport_factory
        self._listener = listener
        self._ack_timeout = float(ack_timeout)
        self._ping_interval = float(ping_interval)
        self._settle = float(settle_seconds)
        self._max_backoff = float(max_backoff)
        # The link this one replaces. Its thread may still be inside a blocking
        # Bluetooth connect (up to 10 s) after stop(); two links dialling the
        # same module at once get "Device or resource busy". So wait for it —
        # on this thread, never the GUI's.
        self._after = after
        # 0 = never; the gate's own sensor (or a person) closes the arm.
        self._auto_close = max(0.0, float(auto_close_seconds or 0))
        # Monotonic deadline of the pending auto-close. Touched only on the
        # link thread.
        self._close_due: Optional[float] = None
        self._setup = [c.strip().upper() for c in setup_commands if c.strip()]
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._stop_event = threading.Event()
        self._connected = threading.Event()
        self._transport: Optional[LineTransport] = None
        self.description = ""

    # ── BarrierController interface ──────────────────────────────────────

    def signal_open(self) -> None:
        self.send(CMD_OPEN)

    # ── Public API ───────────────────────────────────────────────────────

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    @property
    def auto_close_seconds(self) -> float:
        return self._auto_close

    @property
    def auto_close_pending(self) -> bool:
        return self._close_due is not None

    def send(self, command: str) -> None:
        """Queue a command. Never blocks, never raises."""
        command = " ".join(command.strip().upper().split())
        if command.split(" ", 1)[0] not in COMMANDS or (
            command.startswith(CMD_SET) and len(command.split()) != 3
        ):
            logger.warning("Barrier: refusing to send unknown command %r", command)
            return
        self._queue.put(command)

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        if self.is_alive() and threading.current_thread() is not self:
            self.join(timeout)

    # ── Thread body ──────────────────────────────────────────────────────

    def run(self) -> None:
        if self._after is not None and self._after.is_alive():
            self._after.join(_CONNECT_TIMEOUT + 5)
        self._after = None
        backoff = _RECONNECT_MIN
        while not self._stop_event.is_set():
            transport = self._factory()
            self.description = transport.describe()
            try:
                transport.open()
                self._transport = transport
                if self._settle:
                    self._stop_event.wait(self._settle)
                # Prove the link before trusting it: a port that opens but
                # never answers is not "connected".
                if not self._exchange(transport, CMD_PING, announce=False):
                    if self._stop_event.is_set():
                        break
                    raise TransportError("no PONG after connecting")
                self._connected.set()
                backoff = _RECONNECT_MIN
                self._report_link(True, f"Connected ({self.description})")
                # Apply the app's overrides before the first real command.
                for command in self._setup:
                    if not self._exchange(transport, command):
                        if self._stop_event.is_set():
                            break
                        raise TransportError(f"no reply to {command} within {self._ack_timeout:.0f}s")
                self._session(transport)
            except TransportError as exc:
                if not self._stop_event.is_set():
                    self._report_link(False, f"{exc}")
            except Exception as exc:  # never let the thread die silently
                logger.exception("Barrier link crashed; reconnecting")
                self._report_link(False, f"link error: {exc}")
            finally:
                self._connected.clear()
                self._transport = None
                transport.close()
            if self._stop_event.is_set():
                break
            self._drop_queued_commands()
            self._stop_event.wait(backoff)
            backoff = min(backoff * 2, self._max_backoff)

    def _session(self, transport: LineTransport) -> None:
        """Serve commands and listen for events until the link breaks."""
        last_activity = time.monotonic()
        while not self._stop_event.is_set():
            try:
                command = self._queue.get(timeout=_POLL_SECONDS)
            except queue.Empty:
                command = None
            if command is not None:
                if not self._exchange(transport, command):
                    raise TransportError(f"no reply to {command} within {self._ack_timeout:.0f}s")
                last_activity = time.monotonic()
                continue
            if self._close_due is not None and time.monotonic() >= self._close_due:
                self._close_due = None
                logger.info("Barrier: %.0fs since opened, sending CLOSE", self._auto_close)
                if not self._exchange(transport, CMD_CLOSE):
                    raise TransportError(f"no reply to auto CLOSE within {self._ack_timeout:.0f}s")
                last_activity = time.monotonic()
                continue
            line = transport.read_line()
            if line is not None:
                last_activity = time.monotonic()
                self._report_event(line)
            elif time.monotonic() - last_activity >= self._ping_interval:
                if not self._exchange(transport, CMD_PING, announce=False):
                    raise TransportError("keepalive PING unanswered")
                last_activity = time.monotonic()

    def _exchange(self, transport: LineTransport, command: str, announce: bool = True) -> bool:
        """Send one command and wait for its reply. Returns link-is-alive.

        A reply of ``ERR ...`` is reported as a failed command but the link is
        still alive (the controller answered). Silence is a dead link.
        """
        transport.write_line(command)
        logger.debug("Barrier -> %s", command)
        deadline = time.monotonic() + self._ack_timeout
        while time.monotonic() < deadline and not self._stop_event.is_set():
            line = transport.read_line()
            if line is None:
                continue
            logger.debug("Barrier <- %s", line)
            if is_reply_to(command, line):
                ok = reply_is_ok(command, line)
                if ok and command == CMD_OPEN:
                    self._arm_auto_close()
                elif ok and command == CMD_CLOSE:
                    self._close_due = None
                if announce or not ok:
                    self._report_reply(command, line, ok)
                return True
            self._report_event(line)
        if self._stop_event.is_set():
            # Stopping mid-exchange is not an answer. Returning True here made
            # a link shut down during its connect PING report "Connected".
            return False
        self._report_reply(command, None, False)
        return False

    def _arm_auto_close(self) -> None:
        if self._auto_close > 0:
            self._close_due = time.monotonic() + self._auto_close

    def _track_event(self, line: str) -> None:
        """Keep the auto-close countdown honest about what the arm did."""
        words = line.upper().split()
        if len(words) < 2 or words[0] != "EVENT":
            return
        if words[1] == "OPENED":
            self._arm_auto_close()          # count from fully open
        elif words[1] in ("CLOSED", "FAULT"):
            self._close_due = None          # already shut, or do not move it

    def _drop_queued_commands(self) -> None:
        """A command queued while the link is down must not fire minutes
        later when it comes back — the car is long gone."""
        while True:
            try:
                command = self._queue.get_nowait()
            except queue.Empty:
                return
            self._report_reply(command, None, False)

    # ── Listener plumbing (never let a listener kill the thread) ─────────

    def _report_link(self, connected: bool, message: str) -> None:
        (logger.info if connected else logger.warning)("Barrier link: %s", message)
        if self._listener is not None:
            try:
                self._listener.on_link(connected, message)
            except Exception:
                logger.debug("Barrier listener on_link failed", exc_info=True)

    def _report_reply(self, command: str, reply: Optional[str], ok: bool) -> None:
        if not ok:
            logger.warning("Barrier: %s -> %s", command, reply or "NO REPLY")
        if self._listener is not None:
            try:
                self._listener.on_reply(command, reply, ok)
            except Exception:
                logger.debug("Barrier listener on_reply failed", exc_info=True)

    def _report_event(self, line: str) -> None:
        logger.info("Barrier event: %s", line)
        self._track_event(line)
        if self._listener is not None:
            try:
                self._listener.on_event(line)
            except Exception:
                logger.debug("Barrier listener on_event failed", exc_info=True)


# ── Factory from configuration ────────────────────────────────────────────


def transport_factory_from_settings(
    transport: str,
    serial_port: str = "",
    baud: int = DEFAULT_BAUD,
    bt_mac: str = "",
    bt_channel: int = DEFAULT_BT_CHANNEL,
) -> Optional[Callable[[], LineTransport]]:
    """Return a factory for the configured transport, or None for 'none'.

    Raises ValueError when the chosen transport is missing its address, so the
    settings page can refuse the save rather than let the link retry forever
    against an empty string.
    """
    transport = (transport or TRANSPORT_NONE).strip().lower()
    if transport == TRANSPORT_NONE:
        return None
    if transport == TRANSPORT_SERIAL:
        port = (serial_port or "").strip()
        if not port:
            raise ValueError("Serial barrier needs a port (e.g. /dev/ttyUSB0 or COM5)")
        return lambda: SerialTransport(port, baud)
    if transport == TRANSPORT_BLUETOOTH:
        mac = (bt_mac or "").strip()
        if len(mac.replace(":", "").replace("-", "")) != 12:
            raise ValueError("Bluetooth barrier needs the controller's MAC (AA:BB:CC:DD:EE:FF)")
        return lambda: BluetoothTransport(mac.replace("-", ":"), bt_channel)
    raise ValueError(f"Unknown barrier transport {transport!r}")
