"""
When a charge limit is worth a call, and that the caller never waits for one.

The rules run against a clock that is turned by hand and without the thread; what the
thread is there for - a slow call, the last word on shutdown - runs with it.
"""

import threading
import time

import pytest

from src.interfaces import charge_limit_sender
from src.interfaces.charge_limit_sender import ChargeLimitSender

FULL_W = 10000


class _Bench:
    """A sender without its thread, a clock to turn, and what was sent."""

    def __init__(self, monkeypatch, repeat_s=600):
        self.now = 1000.0
        self.accepts = True
        self.sent = []
        monkeypatch.setattr(charge_limit_sender.time, "monotonic", lambda: self.now)
        monkeypatch.setattr(ChargeLimitSender, "_start", lambda _self: None)
        self.sender = ChargeLimitSender(self._send, repeat_s)

    def _send(self, power_w, full_power_w):
        assert full_power_w == FULL_W
        self.sent.append(power_w)
        if isinstance(self.accepts, Exception):
            raise self.accepts
        return self.accepts

    def limit(self, power_w, after_s=1.0):
        """One control cycle *after_s* later; returns everything sent so far."""
        self.now += after_s
        self.sender.set(power_w, FULL_W)
        self.sender._turn(wait=False)
        return self.sent


@pytest.fixture(name="bench")
def fixture_bench(monkeypatch):
    return _Bench(monkeypatch)


def test_an_unchanged_limit_is_sent_once(bench):
    bench.limit(3200.4)
    assert bench.limit(3200) == [3200]


def test_a_step_below_the_deadband_waits_for_the_repeat(bench):
    bench.limit(3200)
    assert bench.limit(3150) == [3200]
    assert bench.limit(3150, after_s=600) == [3200, 3150]


def test_small_steps_add_up(bench):
    """Compared with what was sent, not with the cycle before."""
    bench.limit(3200)
    bench.limit(3150)
    assert bench.limit(3100) == [3200, 3100]


@pytest.mark.parametrize("before, after", [(50, 0), (0, 50)])
def test_stopping_and_resuming_are_sent_at_once(bench, before, after):
    bench.limit(before)
    assert bench.limit(after) == [before, after]


def test_a_negative_limit_is_none(bench):
    assert bench.limit(-200) == [0]


def test_without_repeats_only_a_change_is_sent(monkeypatch):
    bench = _Bench(monkeypatch, repeat_s=0)
    bench.limit(3200)
    assert bench.limit(3200, after_s=86400) == [3200]
    assert bench.limit(3000) == [3200, 3000]


@pytest.mark.parametrize("failure", [False, ValueError("unforeseen")])
def test_a_failed_call_is_tried_again_after_a_pause(bench, failure):
    bench.accepts = failure
    bench.limit(500)
    assert bench.limit(3000) == [500], "not every cycle, even with a new limit"
    bench.accepts = True
    assert bench.limit(3000, after_s=60) == [500, 3000]
    assert bench.limit(3000) == [500, 3000]


def test_a_call_that_never_works_is_tried_less_and_less(bench):
    bench.accepts = False
    for _ in range(24 * 60):
        bench.limit(3000, after_s=60)
    assert 100 < len(bench.sent) < 160, "about every ten minutes, not every minute"


def test_a_new_limit_does_not_wait_for_an_old_one_that_kept_failing(bench):
    """Home Assistant refuses 6000 W for hours; the battery is nearly full now."""
    bench.accepts = False
    for _ in range(60):
        bench.limit(6000, after_s=60)
    bench.accepts = True
    bench.limit(500, after_s=1)
    assert bench.limit(500, after_s=60)[-1] == 500


def test_the_caller_does_not_wait_and_the_latest_limit_wins():
    release, entered, sent = threading.Event(), threading.Event(), []

    def slow(power_w, _full):
        sent.append(power_w)
        entered.set()
        return release.wait(5)

    sender = ChargeLimitSender(slow, 600)
    started = time.monotonic()
    sender.set(3000, FULL_W)
    assert entered.wait(5)
    for power_w in (2500, 2000, 500):
        sender.set(power_w, FULL_W)
    assert time.monotonic() - started < 1.0
    entered.clear()
    release.set()
    assert entered.wait(5)
    sender.hand_back()
    assert sent == [3000, 500, FULL_W]


def test_nothing_is_set_after_the_hand_back():
    """Other parts of the application are still running while it shuts down."""
    sent, first = [], threading.Event()
    sender = ChargeLimitSender(
        lambda power_w, _: sent.append(power_w) or first.set() or True, 0
    )
    sender.set(500, FULL_W)
    assert first.wait(5)
    sender.hand_back()
    sender.set(450, FULL_W)
    sender.hand_back()
    assert sent == [500, FULL_W]


@pytest.mark.parametrize(
    "limits, handed_back", [([], []), ([FULL_W], []), ([500], [FULL_W])]
)
def test_only_a_limit_is_handed_back(bench, limits, handed_back):
    for power_w in limits:
        bench.limit(power_w)
    bench.sender.hand_back()
    assert bench.sender._turn(wait=False) is False
    assert bench.sent == limits + handed_back


def test_a_limit_that_may_not_have_arrived_is_handed_back_too(bench):
    bench.accepts = False
    bench.limit(500)
    bench.sender.hand_back()
    bench.sender._turn(wait=False)
    assert bench.sent == [500, FULL_W]


def test_a_shutdown_does_not_hang_on_a_call_that_does(monkeypatch):
    monkeypatch.setattr(charge_limit_sender, "HAND_BACK_WAIT_S", 0.1)
    release, entered = threading.Event(), threading.Event()
    sender = ChargeLimitSender(lambda *_: entered.set() or release.wait(5), 0)
    sender.set(500, FULL_W)
    assert entered.wait(5)
    started = time.monotonic()
    sender.hand_back()
    monkeypatch.setattr(charge_limit_sender, "HAND_BACK_WAIT_S", 5)
    sender.hand_back()  # the inverter's own shutdown asks again
    assert time.monotonic() - started < 2.0
    release.set()
