"""Cliente HTTP com limitação de taxa, orçamento de peso e retentativas.

- RateLimiter: intervalo mínimo entre requisições (CDN de arquivos).
- WeightBudget: janela deslizante de 60 s com "peso" por requisição (APIs REST).
- Retentativas com espera exponencial em 429/418/5xx e erros de conexão;
  respeita o cabeçalho Retry-After. 404 NÃO é erro: significa "arquivo não existe".
- Binance: lê X-MBX-USED-WEIGHT-1M e pausa se o uso do IP passar de 80%.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass

import requests

log = logging.getLogger("trading_lab.data.http")

RETRY_STATUS = {418, 429, 500, 502, 503, 504}


class RateLimiter:
    def __init__(self, per_second: float):
        self.min_interval = 1.0 / per_second if per_second > 0 else 0.0
        self._lock = threading.Lock()
        self._next = 0.0

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._next - now
            self._next = max(now, self._next) + self.min_interval
        if wait > 0:
            time.sleep(wait)


class WeightBudget:
    """Garante que a soma dos pesos nos últimos 60 s não passe de `per_minute`."""

    def __init__(self, per_minute: float, window_s: float = 60.0):
        self.per_minute = per_minute
        self.window_s = window_s
        self._events: deque[tuple[float, float]] = deque()
        self._lock = threading.Lock()

    def _used(self, now: float) -> float:
        while self._events and now - self._events[0][0] >= self.window_s:
            self._events.popleft()
        return sum(w for _, w in self._events)

    def acquire(self, weight: float) -> None:
        weight = min(weight, self.per_minute)
        while True:
            with self._lock:
                now = time.monotonic()
                if self._used(now) + weight <= self.per_minute:
                    self._events.append((now, weight))
                    return
                sleep_for = self.window_s - (now - self._events[0][0]) + 0.05
            time.sleep(max(sleep_for, 0.05))


@dataclass
class HttpResult:
    status: int
    content: bytes
    headers: dict

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def json(self):
        import json

        return json.loads(self.content)


class HttpClient:
    def __init__(self, timeout_s: float = 30, max_retries: int = 5,
                 limiter: RateLimiter | None = None, budget: WeightBudget | None = None,
                 session: requests.Session | None = None, backoff_base_s: float = 1.0):
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.limiter = limiter
        self.budget = budget
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", "ai-trading-research-lab/0.2 (research; public data)")
        self.backoff_base_s = backoff_base_s
        self.n_requests = 0

    def request(self, method: str, url: str, *, weight: float = 1.0, **kwargs) -> HttpResult:
        attempt = 0
        while True:
            if self.limiter:
                self.limiter.acquire()
            if self.budget:
                self.budget.acquire(weight)
            try:
                self.n_requests += 1
                resp = self.session.request(method, url, timeout=self.timeout_s, **kwargs)
                status, content, headers = resp.status_code, resp.content, dict(resp.headers)
            except requests.RequestException as exc:
                status, content, headers = -1, str(exc).encode(), {}
            self._respect_binance_weight(headers)
            if status not in RETRY_STATUS and status != -1:
                return HttpResult(status, content, headers)
            attempt += 1
            if attempt > self.max_retries:
                return HttpResult(status, content, headers)
            retry_after = headers.get("Retry-After") or headers.get("retry-after")
            delay = float(retry_after) if retry_after else self.backoff_base_s * 2 ** (attempt - 1)
            log.warning("HTTP %s em %s; nova tentativa %d/%d em %.1fs",
                        status, url, attempt, self.max_retries, delay)
            time.sleep(min(delay, 120))

    def get(self, url: str, **kwargs) -> HttpResult:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> HttpResult:
        return self.request("POST", url, **kwargs)

    @staticmethod
    def _respect_binance_weight(headers: dict) -> None:
        used = headers.get("x-mbx-used-weight-1m") or headers.get("X-MBX-USED-WEIGHT-1M")
        if used and int(used) > 4800:  # 80% de 6000
            log.warning("Peso Binance alto (%s/6000); pausando 30 s", used)
            time.sleep(30)
