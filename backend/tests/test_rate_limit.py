from app.core.rate_limit import SlidingWindowRateLimiter


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_allows_up_to_limit_then_blocks():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter([(60, 3)], clock=clock)
    assert [limiter.check("ip") for _ in range(3)] == [None, None, None]
    retry = limiter.check("ip")
    assert retry is not None and 1 <= retry <= 61


def test_window_slides():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter([(60, 2)], clock=clock)
    limiter.check("ip")
    limiter.check("ip")
    assert limiter.check("ip") is not None
    clock.now += 61
    assert limiter.check("ip") is None


def test_keys_are_independent():
    limiter = SlidingWindowRateLimiter([(60, 1)], clock=FakeClock())
    assert limiter.check("a") is None
    assert limiter.check("b") is None
    assert limiter.check("a") is not None


def test_daily_window_applies_after_minute_window_resets():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter([(60, 5), (86400, 3)], clock=clock)
    for _ in range(3):
        assert limiter.check("ip") is None
        clock.now += 120  # dakika penceresi her seferinde sıfırlanır
    retry = limiter.check("ip")
    assert retry is not None and retry > 3600  # günlük sınır


def test_rejected_requests_do_not_count():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter([(60, 1)], clock=clock)
    limiter.check("ip")
    for _ in range(10):
        limiter.check("ip")  # reddedilenler sayaca eklenmez
    clock.now += 61
    assert limiter.check("ip") is None


def test_zero_limit_means_unlimited():
    limiter = SlidingWindowRateLimiter([(60, 0)], clock=FakeClock())
    assert all(limiter.check("ip") is None for _ in range(100))
