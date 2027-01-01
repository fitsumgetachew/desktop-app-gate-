"""The two-way barrier link, driven through a fake transport.

No serial port, no Bluetooth: the transport is an in-memory controller that
speaks the protocol back, so what is under test is the protocol logic — ack
matching, timeouts, unsolicited events, reconnection — on the real thread.
"""

import queue
import threading
import time

import pytest

from smart_gate.services.barrier_link import (
    BarrierLink,
    BluetoothTransport,
    SerialTransport,
    TransportError,
    is_reply_to,
    reply_is_ok,
    transport_factory_from_settings,
    tuning_commands,
)
from smart_gate.services.barrier_controller import (
    BarrierController,
    LinkedBarrierController,
    safe_signal_open,
)


class FakeController:
    """An in-memory barrier board. ``script`` maps a command to its reply (or
    None to stay silent); ``events`` are lines it sends on its own."""

    def __init__(self, script=None, fail_open=False):
        self.script = {"PING": "PONG", "OPEN": "ACK OPEN", "CLOSE": "ACK CLOSE",
                       "STATUS": "STATUS CLOSED", **(script or {})}
        self.fail_open = fail_open
        self.sent: list[str] = []
        self.inbox: "queue.Queue[str]" = queue.Queue()
        self.opened = 0
        self.closed = 0
        self.before_reply = []   # lines to emit BEFORE answering the next command

    def open(self):
        if self.fail_open:
            raise TransportError("no such port")
        self.opened += 1

    def close(self):
        self.closed += 1

    def describe(self):
        return "fake"

    def write_line(self, line):
        self.sent.append(line)
        for extra in self.before_reply:
            self.inbox.put(extra)
        self.before_reply = []
        reply = self.script.get(line)
        if reply is not None:
            self.inbox.put(reply)

    def read_line(self):
        try:
            return self.inbox.get(timeout=0.02)
        except queue.Empty:
            return None

    def emit(self, line):
        """Something happened at the barrier."""
        self.inbox.put(line)


class Recorder:
    def __init__(self):
        self.links, self.replies, self.events = [], [], []
        self.connected = threading.Event()
        self.disconnected = threading.Event()

    def on_link(self, connected, message):
        self.links.append((connected, message))
        (self.connected if connected else self.disconnected).set()

    def on_reply(self, command, reply, ok):
        self.replies.append((command, reply, ok))

    def on_event(self, line):
        self.events.append(line)


def wait_for(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def linked():
    board = FakeController()
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.5, ping_interval=60)
    link.start()
    assert rec.connected.wait(3), "link never came up"
    yield board, rec, link
    link.stop()


# ── Reply matching (pure) ─────────────────────────────────────────────


@pytest.mark.parametrize("command,line,expected", [
    ("PING", "PONG", True),
    ("OPEN", "ACK OPEN", True),
    ("OPEN", "ack open", True),
    ("OPEN", "ACK CLOSE", False),
    ("CLOSE", "ACK CLOSE", True),
    ("STATUS", "STATUS OPEN", True),
    ("STATUS", "STATUS CLOSED", True),
    ("OPEN", "EVENT OPENED", False),
    ("OPEN", "ERR BUSY", True),
])
def test_reply_matching(command, line, expected):
    assert is_reply_to(command, line) is expected


def test_an_err_reply_is_a_reply_but_not_a_success():
    assert is_reply_to("OPEN", "ERR FAULT")
    assert not reply_is_ok("OPEN", "ERR FAULT")
    assert reply_is_ok("OPEN", "ACK OPEN")


# ── Connecting ────────────────────────────────────────────────────────


def test_connecting_proves_the_link_with_a_ping(linked):
    board, rec, link = linked
    assert board.sent[0] == "PING"
    assert link.connected


def test_a_port_that_opens_but_never_answers_is_not_connected():
    board = FakeController(script={"PING": None})
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.2, ping_interval=60)
    link.start()
    try:
        assert rec.disconnected.wait(3)
        assert not link.connected
        assert "PONG" in rec.links[0][1]
    finally:
        link.stop()


def test_a_port_that_cannot_open_keeps_retrying_without_crashing():
    board = FakeController(fail_open=True)
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.2, ping_interval=60)
    link.start()
    try:
        assert rec.disconnected.wait(3)
        assert wait_for(lambda: len(rec.links) >= 2, timeout=4)   # retried
        assert link.is_alive()
    finally:
        link.stop()


# ── Commands and acknowledgements ─────────────────────────────────────


def test_open_is_sent_and_acknowledged(linked):
    board, rec, link = linked
    link.signal_open()

    assert wait_for(lambda: ("OPEN", "ACK OPEN", True) in rec.replies)
    assert board.sent[-1] == "OPEN"


def test_signal_open_returns_immediately_even_with_a_silent_board():
    board = FakeController(script={"OPEN": None})
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=1.0, ping_interval=60)
    link.start()
    try:
        assert rec.connected.wait(3)
        started = time.monotonic()
        link.signal_open()
        assert time.monotonic() - started < 0.1
    finally:
        link.stop()


def test_an_unacknowledged_open_is_reported_as_failed_and_the_link_reconnects():
    board = FakeController(script={"OPEN": None})
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.3, ping_interval=60)
    link.start()
    try:
        assert rec.connected.wait(3)
        link.signal_open()
        assert wait_for(lambda: ("OPEN", None, False) in rec.replies)
        assert rec.disconnected.wait(2)                 # torn down…
        assert wait_for(lambda: board.opened >= 2, 4)   # …and re-opened
    finally:
        link.stop()


def test_an_err_reply_fails_the_command_but_keeps_the_link(linked):
    board, rec, link = linked
    board.script["OPEN"] = "ERR FAULT"

    link.signal_open()

    assert wait_for(lambda: ("OPEN", "ERR FAULT", False) in rec.replies)
    time.sleep(0.3)
    assert link.connected
    assert not rec.disconnected.is_set()


def test_a_status_query_accepts_any_status_line(linked):
    board, rec, link = linked
    board.script["STATUS"] = "STATUS MOVING"

    link.send("STATUS")

    assert wait_for(lambda: ("STATUS", "STATUS MOVING", True) in rec.replies)


def test_unknown_commands_are_refused_locally(linked):
    board, rec, link = linked
    link.send("REBOOT")
    time.sleep(0.2)
    assert "REBOOT" not in board.sent


# ── Two-way: the controller talks first ───────────────────────────────


def test_an_event_sent_by_the_board_reaches_the_listener(linked):
    board, rec, link = linked

    board.emit("EVENT BUTTON")

    assert wait_for(lambda: "EVENT BUTTON" in rec.events)


def test_an_event_arriving_before_the_ack_is_not_mistaken_for_it(linked):
    board, rec, link = linked
    board.before_reply = ["EVENT OPENED"]

    link.signal_open()

    assert wait_for(lambda: ("OPEN", "ACK OPEN", True) in rec.replies)
    assert "EVENT OPENED" in rec.events


def test_the_boot_banner_is_an_event_not_an_error(linked):
    board, rec, link = linked
    board.emit("HELLO SIT-BARRIER-1 1.0")
    assert wait_for(lambda: "HELLO SIT-BARRIER-1 1.0" in rec.events)
    assert link.connected


# ── Keepalive ─────────────────────────────────────────────────────────


def test_an_idle_link_pings_to_prove_it_is_alive():
    board = FakeController()
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.5, ping_interval=0.3)
    link.start()
    try:
        assert rec.connected.wait(3)
        assert wait_for(lambda: board.sent.count("PING") >= 3, timeout=3)
        assert link.connected
    finally:
        link.stop()


def test_a_board_that_stops_answering_pings_is_reported_down():
    board = FakeController()
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.2, ping_interval=0.2)
    link.start()
    try:
        assert rec.connected.wait(3)
        board.script["PING"] = None            # board hangs
        assert rec.disconnected.wait(3)
    finally:
        link.stop()


# ── Commands queued while down are dropped, not replayed ──────────────


def test_an_open_queued_while_disconnected_is_not_fired_minutes_later():
    """The car is gone by then. Report it failed instead."""
    board = FakeController(fail_open=True)
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.2, ping_interval=60)
    link.start()
    try:
        assert rec.disconnected.wait(3)
        link.signal_open()
        assert wait_for(lambda: ("OPEN", None, False) in rec.replies, timeout=4)
        board.fail_open = False
        assert rec.connected.wait(5)
        time.sleep(0.3)
        assert "OPEN" not in board.sent
    finally:
        link.stop()


# ── Stopping ──────────────────────────────────────────────────────────


def test_stop_closes_the_transport_and_ends_the_thread(linked):
    board, rec, link = linked
    link.stop()
    assert not link.is_alive()
    assert board.closed >= 1


# ── Fits behind the app's one call ────────────────────────────────────


def test_the_link_is_a_barrier_controller(linked):
    board, rec, link = linked
    assert isinstance(link, BarrierController)
    assert safe_signal_open(link) is True


def test_the_linked_controller_flashes_and_sends(linked):
    board, rec, link = linked
    flashes = []
    controller = LinkedBarrierController(link, lambda: flashes.append(1))

    controller.signal_open()

    assert flashes == [1]
    assert wait_for(lambda: "OPEN" in board.sent)


# ── Configuration → transport ─────────────────────────────────────────


def test_no_transport_means_no_factory():
    assert transport_factory_from_settings("none") is None
    assert transport_factory_from_settings("") is None


def test_serial_needs_a_port_and_builds_a_serial_transport():
    with pytest.raises(ValueError):
        transport_factory_from_settings("serial", serial_port="")
    transport = transport_factory_from_settings("serial", "/dev/ttyUSB0", 9600)()
    assert isinstance(transport, SerialTransport)
    assert transport.describe() == "USB /dev/ttyUSB0 @ 9600"


def test_bluetooth_needs_a_mac_and_builds_a_bluetooth_transport():
    with pytest.raises(ValueError):
        transport_factory_from_settings("bluetooth", bt_mac="not-a-mac")
    transport = transport_factory_from_settings(
        "bluetooth", bt_mac="aa-bb-cc-dd-ee-ff", bt_channel=3
    )()
    assert isinstance(transport, BluetoothTransport)
    assert transport.mac == "AA:BB:CC:DD:EE:FF"
    assert transport.channel == 3


def test_an_unknown_transport_is_rejected():
    with pytest.raises(ValueError):
        transport_factory_from_settings("zigbee")


def test_a_missing_serial_port_raises_a_transport_error_not_a_crash():
    with pytest.raises(TransportError):
        SerialTransport("/dev/does-not-exist-ttyUSB99").open()


def test_stopping_during_the_connect_ping_never_reports_connected():
    """Regression: stop() mid-handshake used to count as a PONG, so the
    check tool printed LINK UP for a board that never answered."""
    board = FakeController(script={"PING": None})
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=2.0, ping_interval=60)
    link.start()
    assert wait_for(lambda: "PING" in board.sent)
    link.stop()
    assert not link.connected
    assert all(connected is False for connected, _ in rec.links)


def test_a_replacement_link_waits_for_the_old_one_to_finish():
    """Two links dialling one module at once get 'Device or resource busy'."""
    gate = threading.Event()
    opened_at = {}

    class SlowOpen(FakeController):
        def open(self):
            gate.wait(2)                      # old link stuck in a connect
            super().open()

    old_board = SlowOpen()
    old = BarrierLink(lambda: old_board, ack_timeout=0.3, ping_interval=60)
    old.start()
    time.sleep(0.1)
    old.stop(timeout=0.05)                    # returns while old still blocked
    assert old.is_alive()

    new_board = FakeController()
    original_open = new_board.open
    new_board.open = lambda: (opened_at.setdefault("t", old.is_alive()), original_open())
    rec = Recorder()
    new = BarrierLink(lambda: new_board, listener=rec, ack_timeout=0.3,
                      ping_interval=60, after=old)
    new.start()
    gate.set()
    try:
        assert rec.connected.wait(5)
        assert opened_at["t"] is False        # old thread had finished first
    finally:
        new.stop()


# ── Auto-close (stop-gap until the gate has a closing sensor) ─────────


@pytest.fixture
def auto_closing():
    board = FakeController()
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.5,
                       ping_interval=60, auto_close_seconds=0.4)
    link.start()
    assert rec.connected.wait(3), "link never came up"
    yield board, rec, link
    link.stop()


def test_by_default_the_app_never_closes_the_barrier(linked):
    board, rec, link = linked
    assert link.auto_close_seconds == 0
    link.signal_open()
    assert wait_for(lambda: ("OPEN", "ACK OPEN", True) in rec.replies)
    time.sleep(0.5)
    assert "CLOSE" not in board.sent
    assert not link.auto_close_pending


def test_close_is_sent_after_the_configured_delay(auto_closing):
    board, rec, link = auto_closing
    link.signal_open()
    assert wait_for(lambda: ("OPEN", "ACK OPEN", True) in rec.replies)
    assert link.auto_close_pending
    assert "CLOSE" not in board.sent          # not yet: the car is passing
    assert wait_for(lambda: ("CLOSE", "ACK CLOSE", True) in rec.replies, timeout=2)
    assert board.sent.index("CLOSE") > board.sent.index("OPEN")
    assert not link.auto_close_pending


def test_a_second_car_restarts_the_countdown(auto_closing):
    board, rec, link = auto_closing
    link.signal_open()
    assert wait_for(lambda: board.sent.count("OPEN") == 1)
    time.sleep(0.25)
    link.signal_open()                        # next car, before the close
    assert wait_for(lambda: board.sent.count("OPEN") == 2)
    time.sleep(0.25)                          # 0.5 s after the first OPEN
    assert "CLOSE" not in board.sent, "closed on the second car"
    assert wait_for(lambda: "CLOSE" in board.sent, timeout=2)
    assert board.sent.count("CLOSE") == 1


def test_the_boards_own_closed_event_cancels_the_pending_close(auto_closing):
    board, rec, link = auto_closing
    link.signal_open()
    assert wait_for(lambda: link.auto_close_pending)
    board.emit("EVENT CLOSED")                # someone pressed the button
    assert wait_for(lambda: not link.auto_close_pending)
    time.sleep(0.6)
    assert "CLOSE" not in board.sent


def test_a_fault_cancels_the_pending_close(auto_closing):
    board, rec, link = auto_closing
    link.signal_open()
    assert wait_for(lambda: link.auto_close_pending)
    board.emit("EVENT FAULT TIMEOUT")
    assert wait_for(lambda: not link.auto_close_pending)
    time.sleep(0.6)
    assert "CLOSE" not in board.sent


def test_the_countdown_starts_over_when_the_arm_reports_fully_open(auto_closing):
    board, rec, link = auto_closing
    link.signal_open()
    assert wait_for(lambda: link.auto_close_pending)
    acked = time.monotonic()
    time.sleep(0.1)
    board.emit("EVENT OPENED")                # limit switch, after travel
    assert wait_for(lambda: "EVENT OPENED" in rec.events)
    # Past the original deadline (0.4 s after the ACK) the arm must still be
    # up: the countdown now runs from the fully-open event.
    time.sleep(max(0.0, acked + 0.45 - time.monotonic()))
    assert "CLOSE" not in board.sent
    assert wait_for(lambda: "CLOSE" in board.sent, timeout=2)


def test_an_opened_event_alone_also_closes_the_arm(auto_closing):
    """A manual open at the board gets the same timer as an app open."""
    board, rec, link = auto_closing
    board.emit("EVENT OPENED")
    assert wait_for(lambda: "CLOSE" in board.sent, timeout=2)
    assert "OPEN" not in board.sent


def test_a_pending_close_survives_a_reconnect():
    board = FakeController(script={"PING": None})   # first PING unanswered
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.3,
                       ping_interval=60, max_backoff=0.1, auto_close_seconds=0.6)
    board.script["PING"] = "PONG"
    link.start()
    assert rec.connected.wait(3)
    link.signal_open()
    assert wait_for(lambda: link.auto_close_pending)
    board.script["STATUS"] = None                   # a command that goes unanswered
    link.send("STATUS")                             # tears the link down
    assert rec.disconnected.wait(3)
    board.script["STATUS"] = "STATUS OPEN"
    # Back up: the arm is still up, so the close still happens.
    assert wait_for(lambda: "CLOSE" in board.sent, timeout=3)
    link.stop()


# ── Board tuning: SET commands pushed on every connect ────────────────


def test_tuning_text_becomes_set_commands():
    assert tuning_commands("STEPDELAY=80") == ["SET STEPDELAY 80"]
    assert tuning_commands(" stepdelay=80, maxrun=15000;") == [
        "SET STEPDELAY 80", "SET MAXRUN 15000"]
    assert tuning_commands("") == []


@pytest.mark.parametrize("bad", ["STEPDELAY", "STEPDELAY=fast", "=5", "step delay=5"])
def test_bad_tuning_text_is_refused(bad):
    with pytest.raises(ValueError):
        tuning_commands(bad)


def test_a_set_is_answered_by_an_ack_that_echoes_the_value():
    assert is_reply_to("SET STEPDELAY 80", "ACK SET STEPDELAY 80")
    assert is_reply_to("SET STEPDELAY 80", "ERR RANGE")
    assert not is_reply_to("SET STEPDELAY 80", "ACK OPEN")
    assert reply_is_ok("SET STEPDELAY 80", "ACK SET STEPDELAY 80")
    assert not reply_is_ok("SET STEPDELAY 80", "ERR RANGE")


def test_setup_commands_are_sent_right_after_connecting():
    board = FakeController(script={"SET STEPDELAY 80": "ACK SET STEPDELAY 80"})
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.5, ping_interval=60,
                       setup_commands=["set stepdelay 80"])
    link.start()
    assert rec.connected.wait(3)
    assert wait_for(lambda: ("SET STEPDELAY 80", "ACK SET STEPDELAY 80", True) in rec.replies)
    assert board.sent[:2] == ["PING", "SET STEPDELAY 80"]
    link.stop()


def test_setup_commands_are_reapplied_on_every_reconnect():
    board = FakeController(script={"SET STEPDELAY 80": "ACK SET STEPDELAY 80"})
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.3, ping_interval=60,
                       max_backoff=0.1, setup_commands=["SET STEPDELAY 80"])
    link.start()
    assert rec.connected.wait(3)
    board.script["STATUS"] = None
    link.send("STATUS")                         # unanswered: link goes down
    assert rec.disconnected.wait(3)
    board.script["STATUS"] = "STATUS CLOSED"
    assert wait_for(lambda: board.sent.count("SET STEPDELAY 80") == 2, timeout=3)
    link.stop()


def test_a_rejected_setting_is_reported_but_the_link_stays_up():
    board = FakeController(script={"SET STEPDELAY 5": "ERR RANGE"})
    rec = Recorder()
    link = BarrierLink(lambda: board, listener=rec, ack_timeout=0.5, ping_interval=60,
                       setup_commands=["SET STEPDELAY 5"])
    link.start()
    assert rec.connected.wait(3)
    assert wait_for(lambda: ("SET STEPDELAY 5", "ERR RANGE", False) in rec.replies)
    link.signal_open()
    assert wait_for(lambda: ("OPEN", "ACK OPEN", True) in rec.replies)
    assert link.connected
    link.stop()


def test_send_accepts_a_set_line_and_refuses_a_malformed_one(linked):
    board, rec, link = linked
    board.script["SET STEPDELAY 120"] = "ACK SET STEPDELAY 120"
    link.send("set  stepdelay 120")
    assert wait_for(lambda: "SET STEPDELAY 120" in board.sent)
    link.send("SET STEPDELAY")                  # no value
    link.send("SET")
    time.sleep(0.3)
    assert board.sent.count("SET STEPDELAY 120") == 1
    assert "SET STEPDELAY" not in board.sent and "SET" not in board.sent


def test_a_manual_close_cancels_the_auto_close(auto_closing):
    board, rec, link = auto_closing
    link.signal_open()
    assert wait_for(lambda: link.auto_close_pending)
    link.send("CLOSE")                          # the guard's button
    assert wait_for(lambda: ("CLOSE", "ACK CLOSE", True) in rec.replies)
    assert not link.auto_close_pending
    time.sleep(0.6)
    assert board.sent.count("CLOSE") == 1
