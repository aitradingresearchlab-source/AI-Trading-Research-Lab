import time

from trading_lab.data.http import HttpClient, RateLimiter, WeightBudget


class FakeResp:
    def __init__(self, status, headers=None):
        self.status_code, self.content, self.headers = status, b"{}", headers or {}


class FakeSession:
    def __init__(self, statuses):
        self.statuses, self.headers, self.n = list(statuses), {}, 0

    def request(self, *a, **k):
        self.n += 1
        return FakeResp(self.statuses.pop(0), {"Retry-After": "0"})


def test_rate_limiter_spacing():
    rl = RateLimiter(per_second=50)
    t = time.monotonic()
    for _ in range(6):
        rl.acquire()
    assert time.monotonic() - t >= 5 / 50 * 0.9


def test_weight_budget_blocks_until_window_frees():
    wb = WeightBudget(per_minute=10, window_s=0.3)
    t = time.monotonic()
    wb.acquire(6); wb.acquire(4)
    assert time.monotonic() - t < 0.1
    wb.acquire(5)  # precisa esperar a janela
    assert time.monotonic() - t >= 0.25


def test_retries_on_429_then_success():
    s = FakeSession([429, 503, 200])
    c = HttpClient(max_retries=5, session=s, backoff_base_s=0)
    assert c.get("http://x").status == 200 and s.n == 3


def test_404_is_not_retried():
    s = FakeSession([404])
    c = HttpClient(max_retries=5, session=s, backoff_base_s=0)
    assert c.get("http://x").status == 404 and s.n == 1


def test_gives_up_after_max_retries():
    s = FakeSession([500, 500, 500])
    c = HttpClient(max_retries=2, session=s, backoff_base_s=0)
    assert c.get("http://x").status == 500 and s.n == 3
