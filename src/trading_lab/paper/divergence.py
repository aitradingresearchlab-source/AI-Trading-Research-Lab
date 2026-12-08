"""Relatório de divergência entre backtest e paper trading, gerado SOMENTE do banco e do motor.

Compara a sessão de paper trading com:

1. o **backtest do mesmo período** (motor, mesmos dados, mesmos parâmetros e configuração, sem o modelo de
   execução conservador): a diferença mede o efeito da execução simulada (latência, impacto, liquidez, pisos de
   custo, limites pré-ordem e kill switch);
2. a **expectativa histórica** congelada no início da sessão (retornos por barra do backtest até o início e as
   métricas fora da amostra da validação): mede se o desempenho prospectivo está dentro do que o histórico
   sugeria.

Todo número vem do banco (`live_*`) ou de `run_backtest`. Nenhum valor é estimado ou preenchido.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

import numpy as np

from ..backtest.config import BacktestConfig
from ..backtest.data import load_market_data
from ..backtest.engine import run_backtest
from ..core.errors import LabError
from ..core.hashing import hash_obj
from ..data.symbols import interval_ms, ms_to_iso
from ..storage.db import append_audit
from ..strategies import get_strategy
from . import live as L

DISCLAIMER = ("A aprovação nos quatro gates é apenas autorização para avaliação prospectiva, nunca garantia de "
              "rentabilidade. Significância estatística não é garantia de rentabilidade. Nenhuma ordem real foi "
              "enviada: todas as ordens, execuções e posições deste relatório são simuladas, com capital virtual.")


def _cost_breakdown(fills: list[dict]) -> dict:
    lat = imp = base = fee = 0.0
    for f in fills:
        a = abs(f["qty"])
        lat += a * abs(f["ref_price"] - f["open_price"])
        imp += a * f["ref_price"] * f["impact_bps"] / 1e4
        base += a * f["ref_price"] * f["slippage_bps"] / 1e4
        fee += f["fee"]
    return {"fees": fee, "slippage_base": base, "impact": imp, "latency": lat, "total_execution": fee + base + imp + lat}


def _match_trades(live_tr: list[dict], eng_tr, iv: int) -> dict:
    """Pareia operações pela barra de entrada (mesmo lado). Diferenças de PnL vêm só do banco e do motor."""
    eng = []
    if eng_tr is not None and len(eng_tr):
        for _, r in eng_tr.iterrows():
            eng.append({"entry_ms": int(r["entry_time"].value // 1_000_000), "side": "long" if r["side"] > 0 else "short",
                        "pnl": float(r["pnl"]), "exit_reason": r["exit_reason"]})
    by = {(e["entry_ms"], e["side"]): e for e in eng}
    pairs, only_live = [], []
    for t in live_tr:
        e = by.pop((int(t["entry_ms"]), t["side"]), None)
        if e is None:
            only_live.append(t)
        else:
            pairs.append({"entry": ms_to_iso(int(t["entry_ms"])), "side": t["side"], "pnl_paper": t["pnl"],
                          "pnl_backtest": e["pnl"], "diff": t["pnl"] - e["pnl"], "exit_paper": t["exit_reason"],
                          "exit_backtest": e["exit_reason"]})
    return {"matched": pairs, "only_paper": [{"entry": ms_to_iso(int(t["entry_ms"])), "side": t["side"],
                                              "pnl": t["pnl"], "exit_reason": t["exit_reason"]} for t in only_live],
            "only_backtest": [{"entry": ms_to_iso(e["entry_ms"]), "side": e["side"], "pnl": e["pnl"],
                               "exit_reason": e["exit_reason"]} for e in by.values()],
            "sum_diff_matched": float(sum(p["diff"] for p in pairs))}


def divergence_data(conn, cfg, sid: int) -> dict:
    s = L.get_session(conn, sid)
    iv = interval_ms(s["series"].split("/")[3])
    eq = L.equity_curve(conn, sid)
    ref = dict(s["reference"])
    ref.pop("hist_log_returns", None)
    fills = L.rows(conn, "live_fills", sid)
    orders = L.rows(conn, "live_orders", sid)
    events = L.rows(conn, "live_order_events", sid)
    trades = L.rows(conn, "live_trades", sid, "seq")
    risk = L.rows(conn, "live_risk_events", sid)
    comps = L.rows(conn, "live_comparisons", sid)
    marks = L.rows(conn, "live_equity", sid, "bar_ms")
    ev_count: dict[str, int] = {}
    for e in events:
        ev_count[e["event"]] = ev_count.get(e["event"], 0) + 1
    unexec = sum(abs(f["requested_qty"]) - abs(f["qty"]) for f in fills if abs(f["requested_qty"]) > abs(f["qty"]))
    paper = {"bars": len(eq) - 1, "initial": s["initial_capital"], "final": float(eq.iloc[-1]),
             "total_return": float(eq.iloc[-1] / eq.iloc[0] - 1.0),
             "max_drawdown": float((1.0 - eq / eq.cummax()).max()) if len(eq) else 0.0,
             "n_trades": len(trades), "n_orders": len(orders), "n_fills": len(fills),
             "order_events": ev_count, "unexecuted_qty": float(unexec),
             "costs": _cost_breakdown(fills), "funding": float(marks[-1]["funding_cum"]) if marks else 0.0,
             "open_position_qty": s["position_qty"]}
    engine, eng_tr, engine_error, tracking = None, None, None, None
    if marks:
        last_bar = int(marks[-1]["bar_ms"])
        try:
            md = load_market_data(cfg.data_dir, s["series"], conn=conn, as_of=last_bar + iv)
            res = run_backtest(md, get_strategy(s["strategy"]), s["params"], BacktestConfig(**s["config"]),
                               start=ms_to_iso(s["start_ms"]), end=ms_to_iso(last_bar + iv))
            e = res.sim.equity
            eng_tr = res.sim.trades[res.sim.trades["exit_reason"] != "aberta"] if len(res.sim.trades) else None
            engine = {"result_hash": res.result_hash, "dataset_ids": res.data.get("dataset_ids"),
                      "bars": len(e) - 1, "final": float(e.iloc[-1]), "total_return": res.metrics.get("total_return"),
                      "max_drawdown": res.metrics.get("max_drawdown"), "n_trades": res.metrics.get("n_trades"),
                      "costs": {k: float(v) for k, v in res.sim.costs.items()}, "warnings": res.warnings}
            common = eq.index.intersection(e.index)
            if len(common):
                d = (eq.loc[common] / e.loc[common] - 1.0).to_numpy(dtype=float)
                tracking = {"bars_compared": int(len(common)), "final": float(d[-1]),
                            "max_abs": float(np.max(np.abs(d))), "mean": float(np.mean(d))}
        except (LabError, ValueError) as exc:
            engine_error = f"{type(exc).__name__}: {exc}"
    last_cmp = comps[-1] if comps else None
    return {"session": {k: s[k] for k in ("id", "hypothesis_id", "strategy", "series", "status", "stop_reason",
                                          "initial_capital", "created_at", "created_by", "start", "last_bar_ms",
                                          "params", "config", "exec", "limits")},
            "last_bar": ms_to_iso(s["last_bar_ms"]) if s["last_bar_ms"] else None,
            "authorization": s["authorization"], "reference": ref, "paper": paper, "backtest_same_period": engine,
            "backtest_error": engine_error, "tracking": tracking,
            "trades": _match_trades(trades, eng_tr, iv), "prospective_vs_expected": last_cmp,
            "comparisons_n": len(comps), "risk_events": risk, "disclaimer": DISCLAIMER}


def _f(x, nd=4):
    if x is None:
        return "—"
    if isinstance(x, float):
        if not math.isfinite(x):
            return "—"
        return f"{x:,.{nd}f}"
    return str(x)


def _pct(x):
    return "—" if x is None or (isinstance(x, float) and not math.isfinite(x)) else f"{100 * x:.2f}%"


def render_markdown(d: dict) -> str:
    s, p, e = d["session"], d["paper"], d["backtest_same_period"]
    out = [f"# Divergência backtest × paper trading: sessão {s['id']}", "",
           f"> {d['disclaimer']}", "",
           f"- Hipótese: {s['hypothesis_id']} · estratégia `{s['strategy']}` · série `{s['series']}`",
           f"- Status da sessão: **{s['status']}**" + (f" (motivo: {s['stop_reason']})" if s["stop_reason"] else ""),
           f"- Início: {s['start']} · última barra processada: {d['last_bar'] or '—'} · barras: {p['bars']}",
           f"- Autorização: {d['authorization']}", "",
           "## 1. Patrimônio: paper × backtest do mesmo período", ""]
    out += ["| | Paper (execução conservadora) | Backtest (motor) |", "|---|---|---|",
            f"| Patrimônio final | {_f(p['final'], 2)} | {_f(e['final'], 2) if e else '—'} |",
            f"| Retorno total | {_pct(p['total_return'])} | {_pct(e['total_return']) if e else '—'} |",
            f"| Drawdown máximo | {_pct(p['max_drawdown'])} | {_pct(e['max_drawdown']) if e else '—'} |",
            f"| Operações encerradas | {p['n_trades']} | {e['n_trades'] if e else '—'} |",
            f"| Taxas | {_f(p['costs']['fees'], 2)} | {_f(e['costs']['fees'], 2) if e else '—'} |",
            f"| Slippage (+ impacto + latência no paper) | {_f(p['costs']['slippage_base'] + p['costs']['impact'] + p['costs']['latency'], 2)} | {_f(e['costs']['slippage'], 2) if e else '—'} |",
            f"| Funding (pago > 0) | {_f(p['funding'], 2)} | {_f(e['costs']['funding'], 2) if e else '—'} |", ""]
    if e:
        out += [f"Backtest de referência: hash `{e['result_hash']}`, datasets {e['dataset_ids']}."]
    if d["backtest_error"]:
        out += [f"Backtest do período indisponível: {d['backtest_error']}"]
    t = d["tracking"]
    if t:
        out += ["", f"Diferença paper/backtest − 1 em {t['bars_compared']} marcações: final {_pct(t['final'])}, "
                    f"média {_pct(t['mean'])}, máxima em módulo {_pct(t['max_abs'])}."]
    c = p["costs"]
    out += ["", "## 2. Decomposição dos custos de execução do paper", "",
            "| Componente | Valor |", "|---|---|",
            f"| Taxas | {_f(c['fees'], 2)} |", f"| Slippage base | {_f(c['slippage_base'], 2)} |",
            f"| Impacto de mercado | {_f(c['impact'], 2)} |", f"| Latência | {_f(c['latency'], 2)} |",
            f"| Total | {_f(c['total_execution'], 2)} |", "",
            f"Ordens: {p['n_orders']} · execuções: {p['n_fills']} · eventos: "
            + ", ".join(f"{k}={v}" for k, v in sorted(p["order_events"].items()))
            + f" · quantidade não executada por liquidez: {_f(p['unexecuted_qty'], 6)}", ""]
    tr = d["trades"]
    out += ["## 3. Operações pareadas pela barra de entrada", "",
            f"Pareadas: {len(tr['matched'])} · só no paper: {len(tr['only_paper'])} · só no backtest: "
            f"{len(tr['only_backtest'])} · soma das diferenças de PnL pareadas: {_f(tr['sum_diff_matched'], 2)}", ""]
    if tr["matched"]:
        out += ["| Entrada | Lado | PnL paper | PnL backtest | Diferença | Saída paper | Saída backtest |",
                "|---|---|---|---|---|---|---|"]
        out += [f"| {m['entry']} | {m['side']} | {_f(m['pnl_paper'], 2)} | {_f(m['pnl_backtest'], 2)} | "
                f"{_f(m['diff'], 2)} | {m['exit_paper']} | {m['exit_backtest']} |" for m in tr["matched"][:200]]
    ref, cmp_ = d["reference"], d["prospective_vs_expected"]
    out += ["", "## 4. Desempenho prospectivo × expectativa histórica", "",
            f"Expectativa congelada no início da sessão: backtest `{ref.get('backtest_result_hash')}` "
            f"({ref.get('hist_n_bars')} barras até o início), validação {ref.get('validation', {}).get('status')} "
            f"(hash `{ref.get('validation', {}).get('result_hash')}`).", ""]
    if cmp_:
        out += ["| Medida | Valor |", "|---|---|",
                f"| Barras prospectivas | {cmp_['n_bars']} |",
                f"| Log-retorno prospectivo | {_f(cmp_['prospective_logret'])} |",
                f"| Log-retorno esperado (média histórica × barras) | {_f(cmp_['expected_logret'])} |",
                f"| Desvio esperado | {_f(cmp_['expected_sd'])} |", f"| z | {_f(cmp_['z_score'], 2)} |",
                f"| Percentil na distribuição histórica de janelas de mesmo tamanho | {_f(cmp_['percentile'])} |",
                f"| Drawdown máximo paper / histórico | {_pct(cmp_['live_max_drawdown'])} / {_pct(cmp_['hist_max_drawdown'])} |",
                f"| Classificação | **{cmp_['status']}** |", "",
                "A expectativa histórica inclui o período usado para escolher a estratégia: tende a ser otimista. "
                "`insuficiente` significa barras de menos para qualquer conclusão."]
    else:
        out += ["Nenhuma comparação registrada ainda (sem barras processadas)."]
    out += ["", "## 5. Eventos de risco e falhas operacionais", ""]
    if d["risk_events"]:
        out += ["| Quando | Tipo | Severidade | Ação | Detalhe |", "|---|---|---|---|---|"]
        out += [f"| {r['created_at']} | {r['kind']} | {r['severity']} | {r['action']} | "
                f"{str(r['detail']).replace('|', '/')} |" for r in d["risk_events"]]
    else:
        out += ["Nenhum evento de risco registrado."]
    ex = d["session"]["exec"]
    out += ["", "## 6. Premissas do modelo de execução (conservadoras, não calibradas)", "",
            f"Latência {ex['latency_ms']} ms (preço pessimista entre abertura e extremo da barra), taxa {ex['fee_bps']} bps, "
            f"slippage {ex['slippage_bps']} bps, impacto {ex['impact_coef_bps']} bps × √participação, participação "
            f"máxima {ex['max_participation']} do volume da barra, ordens sem negociação canceladas após "
            f"{ex['max_order_age_bars']} barra(s). Sem dados intrabarra: as premissas são limites pessimistas, não "
            "estimativas de preço real.", "", "---", d["disclaimer"]]
    return "\n".join(out) + "\n"


def write_divergence_report(cfg, conn, sid: int, *, actor: str) -> dict:
    from ..ui import export

    d = divergence_data(conn, cfg, sid)
    md = render_markdown(d)
    out = Path(cfg.data_dir) / "reports" / "paper"
    out.mkdir(parents=True, exist_ok=True)
    base = out / f"divergencia_sessao{sid}_{d['last_bar'] or 'inicio'}".replace(":", "")
    data_md = md.encode("utf-8")
    paths = {"md": str(base.with_suffix(".md")), "json": str(base.with_suffix(".json"))}
    base.with_suffix(".md").write_bytes(data_md)
    base.with_suffix(".json").write_bytes(export.to_json(d))
    try:
        blocks = [("h", line.lstrip("# ")) if line.startswith("#") else ("p", line)
                  for line in md.splitlines() if line.strip() and not line.startswith("|---")]
        base.with_suffix(".pdf").write_bytes(export.to_pdf(f"Divergência backtest x paper: sessão {sid}", blocks))
        paths["pdf"] = str(base.with_suffix(".pdf"))
    except Exception as e:  # noqa: BLE001 - PDF é opcional; Markdown e JSON são o registro
        paths["pdf_error"] = f"{type(e).__name__}: {e}"
    sha = hashlib.sha256(data_md).hexdigest()
    append_audit(conn, actor, "live_paper_divergence_report", entity="live_sessions", entity_id=sid,
                 payload={"paths": paths, "sha256": sha, "content_hash": hash_obj(md)})
    conn.commit()
    return {"path": paths["md"], "sha256": sha, "paths": paths, "markdown": md, "data": d}
