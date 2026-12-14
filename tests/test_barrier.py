"""The barrier interface bolted onto the decision path, and its containment.

It exists to do something *after* the gate has already decided, so the property
that matters most is this: nothing it does — including failing — may reach back
into the decision.
"""

from smart_gate.services.barrier_controller import (
    BarrierController,
    NullBarrierController,
    VisualBarrierController,
    safe_signal_open,
)


def test_the_visual_controller_flashes_the_indicator():
    flashes = []
    controller = VisualBarrierController(lambda: flashes.append(1))

    controller.signal_open()

    assert flashes == [1]
    assert controller.signal_count == 1


def test_signal_open_is_the_only_method_the_app_needs():
    """A later phase swaps a serial transport in behind this interface, so the
    app must never grow a second call to depend on."""
    assert isinstance(VisualBarrierController(), BarrierController)
    assert isinstance(NullBarrierController(), BarrierController)


def test_a_controller_with_no_indicator_attached_is_harmless():
    VisualBarrierController().signal_open()          # must not raise
    NullBarrierController().signal_open()


def test_safe_signal_open_swallows_a_raising_controller():
    """A widget destroyed today, a serial port gone tomorrow — by the time this
    is called the event row is already written and the gate has decided."""

    class Boom:
        def signal_open(self):
            raise RuntimeError("port closed")

    assert safe_signal_open(Boom()) is False         # reported, not raised


def test_safe_signal_open_reports_success():
    assert safe_signal_open(VisualBarrierController(lambda: None)) is True


def test_safe_signal_open_tolerates_no_controller():
    assert safe_signal_open(None) is False
