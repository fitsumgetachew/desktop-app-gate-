"""The gate view keeps its contract.

Everything ``AppWindow`` wires must exist with the same name: a missing
attribute here is a crash in the gate flow, not a cosmetic problem.
"""

import pytest
from PySide6 import QtCore, QtWidgets

from smart_gate.ui.main_view import BARRIER_FLASH_MS, MainGateView

# Everything AppWindow connects or calls.
SIGNALS = [
    "decision_requested", "capture_requested", "settings_requested",
    "logout_requested", "sync_now_requested", "check_status_requested",
    "sync_recheck_requested", "add_temp_permit_requested", "fullscreen_requested",
    "auto_allow_cancelled", "alarm_acknowledged", "register_vehicle_requested",
]
WIDGETS = [
    "camera_label", "decision_banner", "decision_subtext", "plate_input",
    "allow_button", "deny_button", "capture_button", "events_table",
    "reason_dropdown", "note_input", "status_result_label", "offline_banner",
    "stop_auto_button", "ack_alarm_button", "register_vehicle_button",
    "barrier_signal_label", "fullscreen_button", "close_barrier_button",
]
METHODS = [
    "update_frame", "set_camera_status", "set_online_status", "set_user",
    "set_gate_lane", "set_sync_status", "set_last_sync", "set_next_sync",
    "set_reasons", "get_manual_inputs", "set_recent_events", "set_status_result",
    "set_decision_state", "set_countdown", "clear_decision_state",
    "set_alarm_acknowledged", "set_vehicle_details", "set_offline_mode",
    "set_presence_hint", "set_plate_text", "set_plate_detected",
    "clear_plate_detected", "set_environment", "show_notice",
    "flash_barrier_signal", "enable_not_found_actions", "is_check_online",
    "set_barrier_status", "set_barrier_controls",
]


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def view(qapp):
    v = MainGateView()
    yield v
    v.deleteLater()


@pytest.mark.parametrize("name", SIGNALS)
def test_every_signal_exists(view, name):
    assert isinstance(getattr(view, name), QtCore.SignalInstance)


@pytest.mark.parametrize("name", WIDGETS)
def test_every_widget_exists(view, name):
    assert getattr(view, name) is not None


@pytest.mark.parametrize("name", METHODS)
def test_every_method_exists(view, name):
    assert callable(getattr(view, name))


def test_the_allow_button_is_built_exactly_once(view):
    allows = [
        b for b in view.findChildren(QtWidgets.QPushButton)
        if b.text().strip().upper() == "ALLOW"
    ]
    assert len(allows) == 1


def test_the_events_table_is_shown(view):
    """The plate-only screen has the room: the guard sees the event log."""
    assert not view.events_table.isHidden()
    assert not view.events_header.isHidden()


# ── Barrier indicator ─────────────────────────────────────────────────


def test_the_barrier_indicator_starts_hidden(view):
    assert view.barrier_signal_label.isHidden()


def test_flashing_the_barrier_shows_it_and_arms_the_timer(view):
    view.flash_barrier_signal()

    assert not view.barrier_signal_label.isHidden()
    assert view._barrier_timer.isActive()
    assert view._barrier_timer.interval() == BARRIER_FLASH_MS


def test_flashing_twice_restarts_rather_than_stacking(view):
    view.flash_barrier_signal()
    view.flash_barrier_signal()

    assert not view.barrier_signal_label.isHidden()


def test_the_close_barrier_button_waits_for_a_connected_board(view):
    assert not view.close_barrier_button.isEnabled()
    view.set_barrier_controls(True)
    assert view.close_barrier_button.isEnabled()
    view.set_barrier_controls(False)
    assert not view.close_barrier_button.isEnabled()
