"""The gate decision path, with the barrier signal bolted on.

These drive the **real** ``AppWindow._submit_decision`` — real widgets, a real
SQLite file, real repositories — because the property under test is precisely
that the barrier signal happens *around* the decision without becoming part of
it. Testing a re-implementation of the sequence would prove nothing about that.

Nothing here touches the network or a camera: no worker thread is ever started,
and the sync trigger is skipped because the window is offline.
"""

import pytest
from PySide6 import QtWidgets

import smart_gate.main as main_module
from smart_gate.repositories.db import Database
from smart_gate.utils.config import load_config

PLATE = "AA12345"


@pytest.fixture(scope="session")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class RecordingBarrier:
    def __init__(self):
        self.signals = 0

    def signal_open(self):
        self.signals += 1


def _make_window(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("APP_CONFIG_PATH", str(tmp_path / "app.env"))

    class TmpDatabase(Database):
        def __init__(self, db_path=None):
            super().__init__(db_path=tmp_path / "gate.db")

    monkeypatch.setattr(main_module, "Database", TmpDatabase)

    config = load_config()
    config.direction = "ENTRY"
    window = main_module.AppWindow(config)
    window.barrier = RecordingBarrier()
    return window


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    w = _make_window(qapp, tmp_path, monkeypatch)
    yield w
    w.close()


def _decide(window, decision, plate=PLATE):
    window.main_view.set_plate_text(plate)
    window._submit_decision(decision, source="MANUAL")


def _events(window):
    return window.event_repo.list_recent()


# ── The decision itself ───────────────────────────────────────────────


def test_an_allow_writes_its_event_row(window):
    _decide(window, "ALLOW")

    rows = _events(window)
    assert len(rows) == 1
    assert rows[0]["plate_number_final"] == PLATE
    assert rows[0]["decision"] == "ALLOW"
    assert rows[0]["decision_source"] == "MANUAL"


def test_a_deny_writes_its_event_row(window):
    _decide(window, "DENY")

    assert _events(window)[0]["decision"] == "DENY"


def test_an_allow_marks_the_vehicle_inside(window):
    _decide(window, "ALLOW")

    assert window.presence_repo.get_presence(PLATE)[0] == "INSIDE"


def test_an_empty_plate_is_refused_without_writing_anything(window, monkeypatch):
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a, **k: None)

    _decide(window, "ALLOW", plate="")

    assert _events(window) == []
    assert window.barrier.signals == 0


# ── Barrier ───────────────────────────────────────────────────────────


def test_the_barrier_is_signalled_on_allow(window):
    _decide(window, "ALLOW")

    assert window.barrier.signals == 1


def test_the_barrier_is_not_signalled_on_deny(window):
    _decide(window, "DENY")

    assert window.barrier.signals == 0


def test_a_barrier_that_raises_still_leaves_the_event_written(window):
    """The signal is a convenience, never an authority. By the time it is called
    the gate has already decided and the row is already committed."""

    class Boom:
        def signal_open(self):
            raise RuntimeError("serial port closed")

    window.barrier = Boom()

    _decide(window, "ALLOW")           # must not raise

    assert len(_events(window)) == 1
    assert _events(window)[0]["decision"] == "ALLOW"


def test_the_visual_barrier_lights_the_indicator(qapp, tmp_path, monkeypatch):
    """With the real controller wired, an ALLOW shows BARRIER OPEN SIGNAL."""
    monkeypatch.setenv("APP_CONFIG_PATH", str(tmp_path / "app.env"))

    class TmpDatabase(Database):
        def __init__(self, db_path=None):
            super().__init__(db_path=tmp_path / "gate.db")

    monkeypatch.setattr(main_module, "Database", TmpDatabase)
    w = main_module.AppWindow(load_config())
    try:
        assert w.main_view.barrier_signal_label.isHidden()
        _decide(w, "ALLOW")
        assert not w.main_view.barrier_signal_label.isHidden()
    finally:
        w.close()


# ── The screen resets for the next vehicle ────────────────────────────


def test_a_decision_clears_the_plate_state(window):
    window.main_view.set_plate_detected(PLATE, 0.9)
    window._last_ai_result = {
        "plate": PLATE, "raw_text": "AA 12345", "confidence": 0.9,
        "ocr_confidence": 0.88, "evidence_path": None,
    }

    _decide(window, "ALLOW")

    assert window._last_ai_result is None
    assert window.main_view.ai_confidence_label.text() == ""
    assert _events(window)[0]["plate_number_raw"] == "AA 12345"
