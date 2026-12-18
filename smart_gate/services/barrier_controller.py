"""Signalling the barrier to open.

``signal_open()`` is the only method the app is allowed to call. Behind it sits
either the on-screen indicator alone (no hardware configured) or the indicator
plus a real two-way link to the controller over USB serial or Bluetooth — see
``barrier_link.py`` for the transports and the protocol.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional, Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@runtime_checkable
class BarrierController(Protocol):
    """Signal the barrier to open.

    The signal is a convenience, never an authority: the guard keeps manual
    control at all times, and no failure of this interface may block, delay or
    hold the barrier. Callers must not wait on it and must not surface its
    errors as gate errors.
    """

    def signal_open(self) -> None: ...


class VisualBarrierController:
    """Flashes an on-screen "BARRIER OPEN SIGNAL" indicator.

    Holds a plain callable rather than a widget so the decision path can be
    tested without Qt, and so the indicator can be restyled or moved without
    touching the controller.
    """

    def __init__(self, on_signal: Optional[Callable[[], None]] = None) -> None:
        self._on_signal = on_signal
        self.signal_count = 0

    def signal_open(self) -> None:
        self.signal_count += 1
        if self._on_signal is None:
            logger.debug("Barrier open signalled with no indicator attached")
            return
        self._on_signal()


class LinkedBarrierController:
    """The real thing: flash the indicator AND send ``OPEN`` down the link.

    The link's ``send`` only enqueues, so this returns immediately. Whether the
    controller acknowledged arrives later through the link's listener and is
    shown in the barrier status strip — never fed back into the decision.
    """

    def __init__(self, link, on_signal: Optional[Callable[[], None]] = None) -> None:
        self.link = link
        self._on_signal = on_signal
        self.signal_count = 0

    def signal_open(self) -> None:
        self.signal_count += 1
        if self._on_signal is not None:
            self._on_signal()
        self.link.signal_open()


class NullBarrierController:
    """Does nothing. For configurations with no barrier signal at all."""

    def signal_open(self) -> None:
        logger.debug("Barrier open signalled (no controller configured)")


def safe_signal_open(controller: Optional[BarrierController]) -> bool:
    """Signal the barrier, swallowing anything it throws. Returns success.

    The one place the app is allowed to call a barrier from. A controller that
    raises — a widget already destroyed today, a serial port gone tomorrow — must
    never reach the decision path: by the time this is called the event row is
    already written and the gate has already decided.
    """
    if controller is None:
        return False
    try:
        controller.signal_open()
        return True
    except Exception:
        logger.warning("Barrier open signal failed — the decision stands", exc_info=True)
        return False
