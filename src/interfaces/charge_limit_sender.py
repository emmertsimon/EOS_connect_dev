"""
Passes the battery's charge limit on to an inverter that is set by a slow call.

The control loop works the limit out every second. Behind a Home Assistant service call,
each new value is a request that may take seconds and usually ends in a register write.
So the values are only noted here, and a thread of its own decides which of them are worth
a call. A Home Assistant that takes its time then holds up neither the control loop nor the
mode commands it sends.
"""

import logging
import threading
import time

logger = logging.getLogger("__main__")

# A limit this close to the one already set is not sent: it moves in small steps while the
# battery fills. The next repeat carries it.
DEADBAND_W = 100
# Pause after a call that failed. Doubled up to the second while the same limit keeps
# failing, so that a sequence that never works does not write what works in it for good.
RETRY_FIRST_S = 60
RETRY_MAX_S = 600
# How long a shutdown waits for the full power to be handed back.
HAND_BACK_WAIT_S = 5


def _worth_a_call(power_w, other_w):
    """Whether *power_w* is far enough from *other_w*; stopping and resuming always is."""
    if power_w != other_w and 0 in (power_w, other_w):
        return True
    return abs(power_w - other_w) >= DEADBAND_W


class ChargeLimitSender:  # pylint: disable=too-many-instance-attributes
    """
    Decides when a charge limit is sent, and sends it from its own thread.

    A limit is sent when it moved by ``DEADBAND_W``, when charging stops or resumes (to or
    from 0 W), and every *repeat_s* seconds with the current value, because an inverter can
    lose a setting. *repeat_s* = 0 leaves the repeats out.

    Args:
        send: ``(power_w, full_power_w) -> bool``, makes the call; False if it was not
            accepted.
        repeat_s: Seconds between repeats, 0 for none.
    """

    def __init__(self, send, repeat_s):
        self._send = send
        self._repeat_s = max(0, repeat_s)
        self._changed = threading.Condition()
        # Shared with the callers, guarded by the condition.
        self._wanted = None  # (power_w, full_power_w)
        self._closed = False
        self._thread = None
        # The thread's own.
        self._set_w = None  # what the inverter has; None = nothing, or not known
        self._tried_w = None
        self._tried_at = None
        self._failures = 0  # in a row, with this limit

    def set(self, power_w, full_power_w):
        """Note the current limit; returns at once."""
        wanted = (max(0, round(power_w)), round(full_power_w))
        with self._changed:
            if self._closed or wanted == self._wanted:
                return
            self._wanted = wanted
            self._start()
            self._changed.notify()

    def hand_back(self):
        """
        Set the full charge power once more and stop; limits noted later are ignored.

        The thread does it, after a call it may be in the middle of, so an old limit cannot
        arrive last. Nothing is sent if no limit ever was. A second call does not wait again.
        """
        with self._changed:
            if self._closed:
                return
            self._closed = True
            self._changed.notify()
        if self._thread is not None:
            self._thread.join(HAND_BACK_WAIT_S)

    def _start(self):
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._run, name="charge-limit", daemon=True
            )
            self._thread.start()

    def _run(self):
        while self._turn():
            pass

    def _turn(self, wait=True):
        """Wait until a call is due and make it. Returns False once handed back."""
        with self._changed:
            while not self._closed:
                seconds = self._seconds_until_due()
                if seconds is not None and seconds <= 0:
                    break
                if not wait:
                    return True
                self._changed.wait(seconds)
            closed, (power_w, full_power_w) = self._closed, self._wanted or (0, 0)
        if not closed:
            self._deliver(power_w, full_power_w)
            return True
        if self._tried_at is not None and self._set_w != full_power_w:
            self._deliver(full_power_w, full_power_w)
        return False

    def _seconds_until_due(self):
        """Seconds until the noted limit has to be sent; None = not before it changes."""
        if self._wanted is None:
            return None
        if self._tried_at is None:
            return 0
        since = time.monotonic() - self._tried_at
        power_w = self._wanted[0]
        if self._set_w is None:
            if _worth_a_call(power_w, self._tried_w):
                return RETRY_FIRST_S - since
            return min(RETRY_FIRST_S * 2 ** (self._failures - 1), RETRY_MAX_S) - since
        if _worth_a_call(power_w, self._set_w):
            return 0
        return self._repeat_s - since if self._repeat_s else None

    def _deliver(self, power_w, full_power_w):
        if self._tried_w is None or _worth_a_call(power_w, self._tried_w):
            self._failures = 0
        self._tried_w = power_w
        self._tried_at = time.monotonic()
        try:
            accepted = self._send(power_w, full_power_w)
        except Exception:  # pylint: disable=broad-exception-caught
            # The thread has to outlive a sequence nobody could foresee.
            logger.exception("[CHARGE-LIMIT] the call failed")
            accepted = False
        if not accepted:
            self._failures = min(self._failures + 1, 10)
            self._set_w = None
            logger.warning("[CHARGE-LIMIT] %s W not set", power_w)
            return
        if power_w != self._set_w:
            logger.info("[CHARGE-LIMIT] set to %s W", power_w)
        self._failures = 0
        self._set_w = power_w
