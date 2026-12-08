"""Relatórios individuais (PDF/JSON) montados SÓ a partir dos registros gravados.

Cada função devolve (título, blocos do PDF, objeto JSON). Nenhum número é recalculado aqui além
de formatação; curvas vêm dos arquivos Parquet gravados pelo motor/validador.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from ..backtest.report import DISCLAIMER as BT_DISCLAIMER
from ..backtest.report import ROWS
from ..validation.gates import GATE_NAMES
from ..validation.runner import DISCLAIMER as VAL_DISCLAIMER
from .theme import fnum


def backtest_report(cfg, conn, bt_id: int) -> tuple[str, list, dict]:
    from ..backtest.metrics import drawdown_series
    from ..backtest.store import get_backtest, load_equity, load_trades

    row = get_backtest(conn, int(bt_id))
    if row is None:
        raise KeyError(f"Backtest {bt_id} não existe.")
    title = f"Backtest #{row['id']} - {row['strategy']} - {row['series']}"
    b = row["benchmarks"]
    table = pd.DataFrame([{"Métrica": label, "Estratégia": fnum(row["metrics"].get(k), kind if kind != "num1" else "num"),
                           "Buy and Hold": fnum(b.get("buy_and_hold", {}).get("metrics", {}).get(k),
                                                kind if kind != "num1" else "num"),
                           "Sem exposição": fnum(b.get("zero_exposure", {}).get("metrics", {}).get(k),
                                                 kind if kind != "num1" else "num")}
                          for label, k, kind in ROWS])
    blocks: list = [
        ("p", BT_DISCLAIMER),
        ("kv", [("Série (dados reais)", row["series"]), ("dataset_id", row["dataset_id"]),
                ("funding dataset_id", row.get("funding_dataset_id")),
                ("Janela", f"{pd.to_datetime(row['window_start'], unit='ms', utc=True):%Y-%m-%d} a "
                           f"{pd.to_datetime(row['window_end'], unit='ms', utc=True):%Y-%m-%d}"),
                ("Parâmetros", row["params"]), ("Amostra", row["sample"]),
                ("Motor", row["engine_version"]), ("Hash do resultado", row["result_hash"]),
                ("Solicitado por", row["requested_by"]), ("Gravado em", row["created_at"])]),
        ("h", "Métricas (calculadas pelo motor)"), ("table", table)]
    eq = None
    if row.get("equity_path") and (Path(cfg.data_dir) / row["equity_path"]).exists():
        eq = load_equity(cfg.data_dir, row)
        x = [str(t)[:10] for t in eq["time"]]
        blocks.append(("chart", {"title": "Patrimônio (escala log)", "x": x, "log": True,
                                 "series": {"Estratégia": eq["equity"].tolist(),
                                            "Buy and Hold": eq["buy_and_hold"].tolist()}}))
        blocks.append(("chart", {"title": "Drawdown (%)", "x": x, "series": {
            "Estratégia": (-drawdown_series(eq["equity"].to_numpy()) * 100).tolist(),
            "Buy and Hold": (-drawdown_series(eq["buy_and_hold"].to_numpy()) * 100).tolist()}}))
    per = row.get("periodic", {})
    if per.get("strategy", {}).get("annual"):
        bh = {x["period"]: x["return"] for x in per.get("buy_and_hold", {}).get("annual", [])}
        blocks += [("h", "Retornos anuais"), ("table", pd.DataFrame([
            {"Ano": x["period"], "Estratégia": fnum(x["return"], "pct"), "Buy and Hold": fnum(bh.get(x["period"]), "pct")}
            for x in per["strategy"]["annual"]]))]
    if row.get("warnings"):
        blocks += [("h", "Avisos do motor"), *[("p", f"- {w}") for w in row["warnings"]]]
    trades = None
    if row.get("trades_path") and (Path(cfg.data_dir) / row["trades_path"]).exists():
        trades = load_trades(cfg.data_dir, row)
        blocks += [("h", f"Operações ({len(trades)})"), ("table", trades.head(200))]
    obj = {k: v for k, v in row.items() if not k.endswith("_path")}
    obj["disclaimer"] = BT_DISCLAIMER
    if trades is not None:
        obj["trades"] = trades
    return title, blocks, obj


def hypothesis_report(conn, hid: int) -> tuple[str, list, dict]:
    from ..validation.store import get_hypothesis, get_result

    h = get_hypothesis(conn, int(hid))
    r = get_result(conn, int(hid))
    title = f"Hipótese #{h['id']} - {h['strategy']} - {h['series']} - {h['status']}"
    blocks: list = [
        ("p", VAL_DISCLAIMER),
        ("kv", [("Status", h["status"]), ("Motivo", h.get("status_reason")), ("Hipótese", h["statement"]),
                ("Hipótese nula", h["null_hypothesis"]), ("Contraparte", h["counterparty"]),
                ("Série", h["series"]), ("Grade", f"{h['grid_size']} combinações: {h['search_space']}"),
                ("Semente", h["seed"]), ("Protocolo", f"#{h['protocol_id']} (modo {h['protocol']['mode']})"),
                ("Registrada por", h["registered_by"]), ("Registrada em", h["registered_at"]),
                ("Hash do registro", h["registration_hash"]),
                ("Hash do resultado", (r or {}).get("result_hash"))])]
    obj: dict = {"hypothesis": {k: v for k, v in h.items() if not k.endswith("_json")}, "result": None,
                 "disclaimer": VAL_DISCLAIMER}
    if r:
        gates = pd.DataFrame([{"Gate": g["gate"], "Nome": GATE_NAMES[g["gate"]], "Resultado": g["outcome"],
                               "Estatística (Sharpe)": fnum(g["statistic"]), "p-valor": fnum(g["p_value"], "p"),
                               "N": g["n_permutations"] or "",
                               "Motivos": "; ".join(g["details"].get("reasons", []))} for g in r["gates"]])
        blocks += [("h", "Gates"), ("table", gates)]
        c = r["summary"].get("controls", {})
        kv = []
        if c.get("multiple_testing"):
            mt = c["multiple_testing"]
            kv.append(("Gate 2: p ajustado", f"{fnum(mt.get('gate2_adjusted'), 'p')} ({mt.get('method')}, família "
                                             f"{mt.get('family_size')})"))
        if c.get("dsr"):
            kv.append(("Deflated Sharpe Ratio", fnum(c["dsr"].get("dsr"))))
        for k, lab in (("reality_check", "Reality Check de White (p)"), ("spa", "SPA de Hansen (p)")):
            if c.get(k):
                kv.append((lab, fnum(c[k].get("p_value"), "p")))
        for m, d in c.get("null_comparison", {}).items():
            kv.append((f"Gate 2 sob nula '{m}' (p)", f"{fnum(d.get('p_value'), 'p')} (N = {d.get('n')})"))
        if kv:
            blocks += [("h", "Controles adicionais"), ("kv", kv)]
        if r["folds"]:
            blocks += [("h", "Walk-forward (dobras)"), ("table", pd.DataFrame(r["folds"]).drop(
                columns=["id", "hypothesis_id"], errors="ignore"))]
        art = Path(r["artifacts_dir"]) if r.get("artifacts_dir") else None
        if art and (art / "oos_equity.parquet").exists():
            oe = pd.read_parquet(art / "oos_equity.parquet")
            blocks.append(("chart", {"title": "Patrimônio fora da amostra (walk-forward)",
                                     "x": [str(t)[:10] for t in pd.to_datetime(oe["close_time"], unit="ms", utc=True)],
                                     "series": {"OOS": oe["equity"].tolist()}}))
        obj["result"] = {k: v for k, v in r.items() if not k.endswith("_json")}
    return title, blocks, obj


def table_report(title: str, df: pd.DataFrame, intro: str = "") -> tuple[str, list, dict]:
    blocks = ([("p", intro)] if intro else []) + [("table", df)]
    return title, blocks, {"title": title, "rows": df}
