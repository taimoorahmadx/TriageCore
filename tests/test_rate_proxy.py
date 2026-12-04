"""Rate-limiting proxy (src/eval/rate_proxy.py): the limiter never starts more than N per minute."""

from __future__ import annotations

from src.eval import rate_proxy
from src.eval.rate_proxy import RateLimiter


def test_limiter_waits_when_the_window_is_full(monkeypatch):
    clock = {"t": 1000.0}
    slept = []
    monkeypatch.setattr(rate_proxy.time, "monotonic", lambda: clock["t"])

    def fake_sleep(seconds):
        slept.append(seconds)
        clock["t"] += seconds

    monkeypatch.setattr(rate_proxy.time, "sleep", fake_sleep)
    limiter = RateLimiter(per_minute=2)
    limiter.wait()
    limiter.wait()
    assert slept == []
    limiter.wait()  # third start in the same minute must wait for the window
    assert len(slept) == 1 and 59 < slept[0] <= 60.1
    assert limiter.count == 3
