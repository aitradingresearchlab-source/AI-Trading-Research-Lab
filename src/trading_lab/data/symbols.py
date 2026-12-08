"""Ativos, mercados, timeframes e símbolos nativos por exchange.

Uma série é identificada por (venue, market, symbol, timeframe) usando o
SÍMBOLO NATIVO da exchange. "BTC" na Binance perp (BTCUSDT, cotado em USDT) e
"BTC" na Hyperliquid perp (BTC, cotado em USDC) são séries DIFERENTES: moeda de
cotação, livro de ofertas, funding e horários de manutenção diferem.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

VENUES = ("binance", "hyperliquid")
MARKETS = ("spot", "perp")

INTERVAL_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}
FUNDING = "funding"  # "timeframe" usado para séries de funding rate


def interval_ms(timeframe: str) -> int:
    try:
        return INTERVAL_MS[timeframe]
    except KeyError as exc:
        raise ValueError(f"Timeframe não suportado: {timeframe!r}. Use {sorted(INTERVAL_MS)}") from exc


@dataclass(frozen=True)
class Instrument:
    venue: str
    market: str
    asset: str          # ativo canônico (BTC, ETH, SOL) — só para agrupar/filtrar
    symbol: str         # símbolo nativo usado nos arquivos e no Parquet
    api_symbol: str     # identificador na API (pode diferir: Hyperliquid spot usa "@142")
    base: str
    quote: str
    note: str = ""

    @property
    def key(self) -> str:
        return f"{self.venue}/{self.market}/{self.symbol}"


# Hyperliquid spot: BTC/ETH/SOL são tokens embrulhados da Unit (UBTC, UETH, USOL),
# não os ativos nativos. O índice "@N" é resolvido pelo spotMeta no registro.
HYPERLIQUID_SPOT_TOKENS = {"BTC": "UBTC", "ETH": "UETH", "SOL": "USOL"}


def default_instruments(asset: str, hl_spot_ids: dict[str, str] | None = None) -> list[Instrument]:
    """Instrumentos por ativo. `hl_spot_ids` mapeia 'UBTC/USDC' -> '@142' (do registro)."""
    a = asset.upper()
    out = [
        Instrument("binance", "spot", a, f"{a}USDT", f"{a}USDT", a, "USDT"),
        Instrument("binance", "perp", a, f"{a}USDT", f"{a}USDT", a, "USDT", "USDⓈ-M perpétuo"),
        Instrument("hyperliquid", "perp", a, a, a, a, "USDC", "perpétuo, margem em USDC"),
    ]
    token = HYPERLIQUID_SPOT_TOKENS.get(a)
    if token and hl_spot_ids and f"{token}/USDC" in hl_spot_ids:
        out.append(Instrument("hyperliquid", "spot", a, f"{token}-USDC", hl_spot_ids[f"{token}/USDC"],
                              token, "USDC", f"token embrulhado (Unit) {token}, não {a} nativo"))
    return out


def to_ms(value: str | int | datetime) -> int:
    """Converte data ISO (UTC), datetime ou epoch ms em epoch ms UTC."""
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.astimezone(timezone.utc).timestamp() * 1000)


def ms_to_iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)
