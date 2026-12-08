"""Relatórios de uma rodada de pesquisa (chamado por scripts/research_run.py report).

Lê apenas o banco (hypotheses, validation_results, backtests, audit_log, token_usage), os
artefatos gravados pelo motor (curvas de patrimônio em Parquet) e o state.json/events.jsonl da
rodada. As métricas de estratégia vêm do motor e da validação; aqui só há agregação descritiva
(correlação de retornos diários, retornos por regime com `validation.regimes`). Nada é estimado
ou preenchido: valor ausente aparece como "n/d".
"""

from __future__ import annotations

import csv
import json
import math
import platform
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

DISCLAIMER = ("Significância estatística não é garantia de rentabilidade. APROVADO_EXPLORATORIO não é APROVADO; "
              "nenhuma aprovação aqui autoriza operação real.")


def iso(epoch: float | None) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if epoch else "n/d"


def f(x, kind: str = "num", nd: int = 2) -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "n/d"
    if kind == "pct":
        return f"{100 * x:.{nd}f}%"
    if kind == "int":
        return f"{int(x)}"
    if kind == "p":
        return f"{x:.4f}"
    return f"{x:.{nd}f}"


def md_table(header: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c).replace("|", "/") for c in r) + " |" for r in rows]
    return "\n".join(out)


# ---------------------------------------------------------------------- coleta
def collect(run) -> dict:
    from trading_lab.backtest.store import get_backtest, load_equity
    from trading_lab.validation import stats
    from trading_lab.validation.store import family_p_values, list_hypotheses

    conn, cfg = run.conn, run.cfg
    hyps = []
    for h in run.prereg["hypotheses"]:
        rec = run.state["hypotheses"].get(h["key"], {})
        hid = rec.get("hypothesis_id")
        d = {"key": h["key"], "pre": h, "rec": rec, "hypothesis_id": hid}
        if hid is not None:
            row = conn.execute("SELECT status, status_reason, registration_hash, registered_at, finished_at, grid_size "
                               "FROM hypotheses WHERE id=?", (hid,)).fetchone()
            d.update(dict(zip(["status", "status_reason", "registration_hash", "registered_at", "finished_at",
                               "grid_size"], row)))
            vr = conn.execute("SELECT status, reason, summary_json, result_hash, elapsed_s, created_at, artifacts_dir "
                              "FROM validation_results WHERE hypothesis_id=? ORDER BY id DESC LIMIT 1", (hid,)).fetchone()
            if vr:
                d["validation"] = {"status": vr[0], "reason": vr[1], "summary": json.loads(vr[2]),
                                   "result_hash": vr[3], "elapsed_s": vr[4], "created_at": vr[5], "artifacts_dir": vr[6]}
        bts = {}
        for name, bid in (rec.get("analysis") or {}).get("backtests", {}).items():
            row = get_backtest(conn, bid)
            if row:
                row["equity_df"] = load_equity(cfg.data_dir, row)
                bts[name] = row
        d["backtests"] = bts
        hyps.append(d)
    # família inteira do banco (Holm), como `lab validate multiple-testing`
    allh = list_hypotheses(conn)
    ids = [x["id"] for x in allh]
    fam = {}
    for g in (2, 4):
        pv = family_p_values(conn, g)
        adj = stats.adjust([pv[i] for i in ids], "holm")
        fam[g] = {i: (pv[i], a) for i, a in zip(ids, adj)}
    t0 = run.state.get("run_started_epoch")
    tok = conn.execute("SELECT COUNT(*), COALESCE(SUM(cost_usd),0) FROM token_usage WHERE updated_at >= ?",
                       (iso(t0),)).fetchone() if t0 else (None, None)
    events = [json.loads(x) for x in run.events_path.read_text(encoding="utf-8").splitlines()] \
        if run.events_path.exists() else []
    return {"hyps": hyps, "family": fam, "family_rows": allh, "tokens": tok, "events": events}


def gate_row(s: dict, g: int) -> dict:
    for x in s.get("gates", []):
        if x["gate"] == g:
            return x
    return {}


def furthest_passed(s: dict) -> int:
    ok = [x["gate"] for x in s.get("gates", []) if x.get("outcome") == "PASSOU"]
    return max(ok) if ok else 0


def failed_gate(s: dict) -> str:
    for x in s.get("gates", []):
        if x.get("outcome") not in ("PASSOU", "NAO_EXECUTADO", None):
            return f"Gate {x['gate']} ({x['outcome']})"
    if s.get("additional_failures"):
        return "controles adicionais"
    return "n/d"


def daily_returns(eq: pd.DataFrame) -> pd.Series:
    s = eq.set_index(pd.to_datetime(eq["time"], utc=True))["equity"].resample("1D").last().dropna()
    return s.pct_change().dropna()


def regimes_for(run, d: dict, bt: dict) -> dict | None:
    """Retornos do backtest por regime (tendência e volatilidade) com `validation.regimes.classify`."""
    from trading_lab.backtest.data import load_market_data
    from trading_lab.validation.regimes import by_regime, classify
    from trading_lab.backtest.metrics import periods_per_year

    hyp_as_of = run.conn.execute("SELECT data_as_of FROM hypotheses WHERE id=?", (d["hypothesis_id"],)).fetchone()[0]
    md = load_market_data(run.cfg.data_dir, d["pre"]["series"], as_of=int(hyp_as_of), conn=run.conn)
    c = md.candles.reset_index(drop=True)
    proto = d["validation"]["summary"].get("protocol") or {}
    td = int(proto.get("regime_trend_days", run.cfg.validation.get("regime_trend_days", 200)))
    vd = int(proto.get("regime_vol_days", run.cfg.validation.get("regime_vol_days", 30)))
    lab = classify(c["close"].to_numpy(dtype=float), md.interval, td, vd)
    eq = bt["equity_df"]
    e = eq["equity"].to_numpy(dtype=float)
    r = e[1:] / e[:-1] - 1
    ct = c["close_time"].to_numpy(dtype="int64")
    tt = pd.to_datetime(eq["time"], utc=True)
    t = ((tt - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(milliseconds=1)).to_numpy(dtype="int64")[1:]
    idx = np.searchsorted(ct, t)
    ok = idx < len(ct)
    ppy = periods_per_year(md.interval)
    return {"trend_days": td, "vol_days": vd,
            **{k: by_regime(r[ok], v[idx[ok]], ppy) for k, v in lab.items()}}


# ---------------------------------------------------------------------- escrita
def write_reports(run) -> None:
    data = collect(run)
    hyps, fam = data["hyps"], data["family"]
    out = run.dir
    st, pre = run.state, run.prereg
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    statuses = [d.get("status") for d in hyps]
    count = {k: statuses.count(k) for k in ("APROVADO", "APROVADO_EXPLORATORIO", "REPROVADO", "INCONCLUSIVO", "ERRO")}
    pending = [d["key"] for d in hyps if d.get("status") not in
               ("APROVADO", "APROVADO_EXPLORATORIO", "REPROVADO", "INCONCLUSIVO", "ERRO")]
    reach = {g: sum(1 for d in hyps if d.get("validation") and
                    gate_row(d["validation"]["summary"], g).get("outcome") == "PASSOU") for g in (1, 2, 3, 4)}

    # regimes e correlação (só backtests descritivos gravados)
    for d in hyps:
        bt = d["backtests"].get("in_sample")
        d["regimes_is"] = regimes_for(run, d, bt) if bt is not None and d.get("validation") else None
    rets = {d["key"]: daily_returns(d["backtests"]["in_sample"]["equity_df"])
            for d in hyps if "in_sample" in d["backtests"]}
    keys = list(rets)
    corr = {}
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            j = pd.concat([rets[a], rets[b]], axis=1, join="inner").dropna()
            if len(j) >= 250:
                corr[(a, b)] = (float(j.iloc[:, 0].corr(j.iloc[:, 1])), len(j))

    # ------------------------------------------------ CSVs
    def base_cols(d):
        s = (d.get("validation") or {}).get("summary") or {}
        ism, oos = s.get("is_metrics") or {}, s.get("oos_metrics") or {}
        mt = (s.get("controls") or {}).get("multiple_testing") or {}
        g2 = gate_row(s, 2)
        bt = d["backtests"].get("in_sample")
        m = (bt or {}).get("metrics") or {}
        return {
            "key": d["key"], "hypothesis_id": d["hypothesis_id"], "category": d["pre"]["category"],
            "strategy": d["pre"]["strategy"], "series": d["pre"]["series"], "direction": d["pre"]["direction"],
            "status": d.get("status"), "furthest_gate_passed": furthest_passed(s),
            "selected_params": json.dumps(s.get("selected_params"), ensure_ascii=False),
            "grid_size": d.get("grid_size"),
            "is_sharpe": ism.get("sharpe"), "is_profit_factor": ism.get("profit_factor"),
            "is_trades": ism.get("n_trades"), "is_total_return": ism.get("total_return"),
            "is_max_drawdown": m.get("max_drawdown"),
            "gate2_p": g2.get("p_value"), "gate2_p_holm_family": fam[2].get(d["hypothesis_id"], (None, None))[1],
            "oos_sharpe": oos.get("sharpe"), "oos_profit_factor": oos.get("profit_factor"),
            "oos_trades": oos.get("n_trades"),
            "dsr": ((s.get("controls") or {}).get("dsr") or {}).get("dsr"),
            "reason": d.get("status_reason"), "result_hash": (d.get("validation") or {}).get("result_hash"),
            "registration_hash": d.get("registration_hash"),
            "backtest_ids": json.dumps({k: v["id"] for k, v in d["backtests"].items()}),
        }

    rank = {"APROVADO": 0, "APROVADO_EXPLORATORIO": 1, "INCONCLUSIVO": 2, "REPROVADO": 3, "ERRO": 4}
    rows = [base_cols(d) for d in hyps]
    rows.sort(key=lambda r: (rank.get(r["status"], 5), -r["furthest_gate_passed"],
                             -(r["is_sharpe"] if r["is_sharpe"] is not None else -1e9)))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    cols = ["rank"] + [k for k in rows[0] if k != "rank"]
    with (out / "STRATEGY_LEADERBOARD.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    rej = [r for r in rows if r["status"] in ("REPROVADO", "INCONCLUSIVO", "ERRO")]
    by_key = {d["key"]: d for d in hyps}
    with (out / "REJECTED_STRATEGIES.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["key", "hypothesis_id", "category", "strategy", "series", "direction",
                                           "status", "failed_at", "furthest_gate_passed", "reason",
                                           "selected_params", "is_sharpe", "gate2_p", "oos_sharpe", "result_hash"])
        w.writeheader()
        for r in rej:
            s = ((by_key[r["key"]].get("validation") or {}).get("summary")) or {}
            w.writerow({k: r.get(k) for k in w.fieldnames if k != "failed_at"} | {"failed_at": failed_gate(s)})

    # ------------------------------------------------ VALIDATION_REPORT.md
    V = [f"# VALIDATION_REPORT — {pre['run']}", "",
         f"Gerado em {now} a partir do banco (`validation_results`, `gate_results`). Protocolo #{pre['settings']['protocol_id']} "
         f"(`{pre['settings']['protocol_sha256'][:12]}`), modo **{pre['settings']['protocol_mode']}**: o status máximo "
         "possível é APROVADO_EXPLORATORIO e o holdout final não foi avaliado (permanece intocado).", "",
         f"> {DISCLAIMER}", "",
         "## Resultado por hipótese", "",
         md_table(["#", "hipótese", "estratégia", "série", "status", "falhou em", "motivo", "hash do resultado"],
                  [[d["key"], d["hypothesis_id"], d["pre"]["strategy"], d["pre"]["series"], d.get("status"),
                    failed_gate((d.get("validation") or {}).get("summary") or {}) if d.get("status") != "APROVADO_EXPLORATORIO" else "—",
                    d.get("status_reason"), ((d.get("validation") or {}).get("result_hash") or "n/d")[:12]]
                   for d in hyps]), "",
         "## Funil", "",
         md_table(["etapa", "hipóteses"], [["registradas", len(hyps)], ["passaram no gate 1", reach[1]],
                                          ["passaram no gate 2", reach[2]], ["passaram no gate 3", reach[3]],
                                          ["passaram no gate 4", reach[4]],
                                          ["APROVADO_EXPLORATORIO", count["APROVADO_EXPLORATORIO"]],
                                          ["APROVADO", count["APROVADO"]]]), ""]
    for d in hyps:
        v = d.get("validation")
        V += [f"## {d['key']} · hipótese #{d['hypothesis_id']} · {d['pre']['strategy']} · {d['pre']['series']}", ""]
        if not v:
            V += ["Sem resultado de validação (não executada nesta rodada).", ""]
            continue
        s = v["summary"]
        lay = s.get("layout") or {}
        V += [f"Status **{v['status']}**: {v['reason']}", "",
              f"Janelas: in-sample {lay.get('is_start_ms', 'n/d')} → {lay.get('is_end_ms', 'n/d')}; fora da amostra até "
              f"{lay.get('holdout_start_ms', 'n/d')}; holdout reservado {lay.get('holdout_start_ms', 'n/d')} → "
              f"{lay.get('data_end_ms', 'n/d')} (não usado). Grade: {s.get('grid_size', 'n/d')} combinações; "
              f"escolhidos no in-sample: `{json.dumps(s.get('selected_params'), ensure_ascii=False)}`. "
              f"Tempo de validação: {f(v['elapsed_s'], 'num', 1)} s.", ""]
        V.append(md_table(["gate", "resultado", "estatística", "p", "N perm.", "motivos"],
                          [[g["gate"], g.get("outcome"), f(g.get("statistic"), "num", 3), f(g.get("p_value"), "p"),
                            g.get("n_permutations") or "—", "; ".join(g.get("reasons") or []) or "—"]
                           for g in s.get("gates", [])]))
        ism, oos = s.get("is_metrics") or {}, s.get("oos_metrics") or {}
        V += ["", md_table(["janela", "Sharpe", "profit factor", "operações", "retorno total"],
                           [["in-sample", f(ism.get("sharpe"), "num", 3), f(ism.get("profit_factor"), "num", 3),
                             f(ism.get("n_trades"), "int"), f(ism.get("total_return"), "pct")],
                            ["fora da amostra", f(oos.get("sharpe"), "num", 3), f(oos.get("profit_factor"), "num", 3),
                             f(oos.get("n_trades"), "int"), f(oos.get("total_return"), "pct")]]), ""]
        c = s.get("controls") or {}
        lines = []
        if c.get("multiple_testing"):
            mt = c["multiple_testing"]
            lines.append(f"Holm (família de {mt.get('family_size')} no momento da validação): gate 2 bruto "
                         f"{f(mt.get('gate2_raw'), 'p')}, ajustado {f(mt.get('gate2_adjusted'), 'p')}.")
        if c.get("dsr"):
            lines.append(f"Deflated Sharpe: {f(c['dsr'].get('dsr'), 'num', 3)} (tentativas acumuladas "
                         f"{c['dsr'].get('n_trials')}).")
        if c.get("spa"):
            lines.append(f"SPA de Hansen p = {f(c['spa'].get('p_value'), 'p')}; Reality Check p = "
                         f"{f((c.get('reality_check') or {}).get('p_value'), 'p')}.")
        if c.get("null_comparison"):
            nc = c["null_comparison"]
            lines.append("Nulas alternativas (informativas): " + "; ".join(
                f"{k} p = {f(x.get('p_value'), 'p')}" for k, x in nc.items()))
        if c.get("cost_stress"):
            lines.append("Estresse de custos fora da amostra (Sharpe): " + "; ".join(
                f"{k}x {f(x.get('sharpe'), 'num', 3)}" for k, x in c["cost_stress"].items()))
        if c.get("parameter_stability"):
            ps = c["parameter_stability"]
            lines.append(f"Estabilidade dos parâmetros no walk-forward: {ps.get('distinct_param_sets')} conjuntos "
                         f"distintos em {ps.get('folds')} dobras; mais frequente "
                         f"`{json.dumps(ps.get('most_frequent'))}` ({f(ps.get('most_frequent_share'), 'pct', 0)}).")
        if s.get("sensitivity"):
            for p, x in s["sensitivity"].items():
                prof = ", ".join(f"{q['value']}: {f(q['objective'], 'num', 2)}" for q in x.get("profile", []))
                lines.append(f"Sensibilidade de `{p}` (Sharpe in-sample, demais parâmetros fixos): {prof}.")
        V += [f"- {x}" for x in lines] + [""]
    fr = data["family_rows"]
    V += ["## Correção para múltiplos testes (família inteira do banco, Holm)", "",
          f"A família inclui todas as {len(fr)} hipóteses registradas no laboratório, inclusive as de rodadas "
          "anteriores e as reprovadas antes do gate 2 (p = 1).", "",
          md_table(["#", "status", "estratégia", "série", "G2 p", "G2 p ajustado"],
                   [[x["id"], x["status"], x["strategy"], x["series"], f(fam[2][x["id"]][0], "p"),
                     f(fam[2][x["id"]][1], "p")] for x in fr]), ""]
    (out / "VALIDATION_REPORT.md").write_text("\n".join(V), encoding="utf-8")

    # ------------------------------------------------ RISK_REPORT.md
    R = [f"# RISK_REPORT — {pre['run']}", "",
         f"Gerado em {now}. Fonte: backtests descritivos gravados pelo motor com os parâmetros escolhidos no in-sample "
         "(IDs na tabela). Janela in-sample para todas; fora da amostra só para quem chegou ao gate 3. Nenhum "
         "backtest usa o holdout. Capital simulado 10.000 na moeda de cotação (USDT), alavancagem 1x.", "",
         f"> {DISCLAIMER}", "",
         "## Drawdown, exposição e custos (in-sample)", ""]
    rr = []
    for d in hyps:
        bt = d["backtests"].get("in_sample")
        if not bt:
            rr.append([d["key"], d["pre"]["series"], "sem backtest", "", "", "", "", "", "", "", ""])
            continue
        m = bt["metrics"]
        rr.append([d["key"], d["pre"]["series"], bt["id"], f(m.get("max_drawdown"), "pct"),
                   f(m.get("max_drawdown_duration_days"), "num", 0), f(m.get("annualized_volatility"), "pct", 1),
                   f(m.get("exposure_time_pct"), "pct", 1) if (m.get("exposure_time_pct") or 0) <= 1 else
                   f(m.get("exposure_time_pct"), "num", 1) + "%",
                   f(m.get("avg_gross_exposure"), "num", 2), f(m.get("costs_pct_of_initial"), "pct", 1),
                   f(m.get("funding_paid"), "num", 0), f(m.get("turnover"), "num", 0)])
    R += [md_table(["#", "série", "backtest", "DD máx.", "duração DD (dias)", "vol. anual", "tempo exposto",
                    "exposição bruta média", "custos / capital", "funding pago", "giro (x capital)"], rr), "",
          "Funding pago positivo = custo; negativo = recebido. Custos incluem taxa e slippage.", "",
          "## Benchmark (comprado 1x na mesma série e janela, mesmos custos e funding)", ""]
    br = []
    for d in hyps:
        bt = d["backtests"].get("in_sample")
        if not bt:
            continue
        m, b = bt["metrics"], (bt["benchmarks"].get("buy_and_hold") or {}).get("metrics", {})
        p = (bt["benchmarks"].get("buy_and_hold_price_only") or {}).get("metrics", {})
        br.append([d["key"], f(m.get("sharpe"), "num", 2), f(b.get("sharpe"), "num", 2), f(p.get("sharpe"), "num", 2),
                   f(m.get("total_return"), "pct", 0), f(b.get("total_return"), "pct", 0), f(p.get("total_return"), "pct", 0),
                   f(m.get("max_drawdown"), "pct", 0), f(b.get("max_drawdown"), "pct", 0),
                   f(b.get("funding_paid"), "num", 0)])
    R += [md_table(["#", "Sharpe estratégia", "Sharpe comprado", "Sharpe comprado sem funding", "retorno estratégia",
                    "retorno comprado", "retorno comprado sem funding", "DD estratégia", "DD comprado",
                    "funding pago pelo comprado"], br), "",
          "O comprado 1x no perpétuo mantém a quantidade fixa e paga funding sobre o valor nocional crescente. Nas "
          "janelas que incluem 2021 o funding acumulado somado à queda de 2022 zerou o patrimônio (liquidação "
          "simulada pelo motor), por isso o retorno do comprado com funding chega a −100%. A coluna \"sem funding\" "
          "é a referência só de preço, calculada pelo motor; ela não é um resultado alcançável no perpétuo.", "",
          "## Sensibilidade a custos (in-sample, taxa e slippage em dobro)", ""]
    cr = []
    for d in hyps:
        a, b = d["backtests"].get("in_sample"), d["backtests"].get("in_sample_custos_2x")
        if a and b:
            cr.append([d["key"], a["id"], b["id"], f(a["metrics"].get("sharpe"), "num", 3), f(b["metrics"].get("sharpe"), "num", 3),
                       f(a["metrics"].get("total_return"), "pct", 1), f(b["metrics"].get("total_return"), "pct", 1)])
    R += [md_table(["#", "backtest 1x", "backtest 2x", "Sharpe 1x", "Sharpe 2x", "retorno 1x", "retorno 2x"], cr), "",
          "## Estabilidade por ano (in-sample)", ""]
    yr = []
    for d in hyps:
        bt = d["backtests"].get("in_sample")
        if not bt:
            continue
        ann = (bt.get("periodic") or {}).get("strategy", {}).get("annual", [])
        vals = [x["return"] for x in ann if x.get("return") is not None]
        yr.append([d["key"], "; ".join(f"{x['period']}: {f(x['return'], 'pct', 0)}" for x in ann),
                   f"{sum(1 for v in vals if v > 0)}/{len(vals)}"])
    R += [md_table(["#", "retorno por ano civil", "anos positivos"], yr), "",
          "Anos parciais (início e fim da janela) entram como estão.", "",
          "## Desempenho por regime de mercado (in-sample)", "",
          "Regimes de `validation.regimes`: tendência = preço acima/abaixo da média de 200 dias; volatilidade = vol. de "
          "30 dias acima/abaixo da mediana expandida; sempre com informação até a barra anterior.", ""]
    rg = []
    for d in hyps:
        reg = d.get("regimes_is")
        if not reg:
            continue
        for kind in ("trend", "volatility"):
            for lab, x in reg[kind].items():
                rg.append([d["key"], kind, lab, f(x.get("share"), "pct", 0), f(x.get("mean_annualized"), "pct", 1),
                           f(x.get("sharpe"), "num", 2)])
    R += [md_table(["#", "tipo", "regime", "fração das barras", "retorno médio anualizado", "Sharpe"], rg), ""]
    oo = [d for d in hyps if "fora_da_amostra" in d["backtests"]]
    if oo:
        R += ["## Fora da amostra (só hipóteses que chegaram ao gate 3)", ""]
        R.append(md_table(["#", "backtest", "Sharpe", "retorno", "DD máx.", "Sharpe comprado"],
                          [[d["key"], d["backtests"]["fora_da_amostra"]["id"],
                            f(d["backtests"]["fora_da_amostra"]["metrics"].get("sharpe"), "num", 3),
                            f(d["backtests"]["fora_da_amostra"]["metrics"].get("total_return"), "pct", 1),
                            f(d["backtests"]["fora_da_amostra"]["metrics"].get("max_drawdown"), "pct", 1),
                            f(((d["backtests"]["fora_da_amostra"]["benchmarks"].get("buy_and_hold") or {})
                               .get("metrics") or {}).get("sharpe"), "num", 3)] for d in oo]))
        R.append("")
    R += ["## Concentração e correlação", "",
          "Cada hipótese opera um único contrato. Hipóteses por ativo-base: " + "; ".join(
              f"{a}: {sum(1 for d in hyps if a in d['pre']['series'])}" for a in ("BTCUSDT", "ETHUSDT", "SOLUSDT")) + ".", "",
          "Correlação dos retornos diários dos backtests in-sample, só em pares com pelo menos 250 dias em comum "
          "(as janelas in-sample diferem por série e aquecimento):", ""]
    R.append(md_table(["par", "correlação", "dias em comum"],
                      [[f"{a} × {b}", f(c, "num", 2), n] for (a, b), (c, n) in sorted(corr.items())]) if corr
             else "Nenhum par com sobreposição suficiente.")
    R += ["", "Nenhuma carteira combinada foi montada: sem estratégia aprovada, não há base para alocação."]
    (out / "RISK_REPORT.md").write_text("\n".join(R), encoding="utf-8")

    # ------------------------------------------------ SYSTEM_PERFORMANCE.md
    steps = st.get("steps", {})
    ev = data["events"]
    errs = [e for e in ev if e["event"] in ("validation_exception",)]
    stops = [e for e in ev if e["event"] == "stopped"]
    t_end = max((datetime.fromisoformat(e["at"].replace("Z", "+00:00")).timestamp() for e in ev), default=None)
    tok_n, tok_usd = data["tokens"]
    S = [f"# SYSTEM_PERFORMANCE — {pre['run']}", "", f"Gerado em {now}. Máquina: {platform.platform()}, "
         f"Python {platform.python_version()}, {__import__('os').cpu_count()} núcleos.", "",
         "## Tempo", "",
         md_table(["etapa", "tempo de parede (s)", "CPU (s)", "observação"],
                  [["preflight: suíte de testes", f(st.get("preflight", {}).get("pytest_wall_s"), "num", 0), "n/d",
                    st.get("preflight", {}).get("pytest", "")],
                   ["registro das hipóteses", f(steps.get("register", {}).get("wall_s"), "num", 1),
                    f(steps.get("register", {}).get("cpu_s"), "num", 1), ""],
                   ["validação (soma das hipóteses)", f(steps.get("validate", {}).get("wall_s"), "num", 1),
                    f(steps.get("validate", {}).get("cpu_s"), "num", 1),
                    f"pico de memória {f(steps.get('validate', {}).get('max_rss_mb'), 'num', 0)} MB"],
                   ["backtests descritivos", f(steps.get("analyze", {}).get("wall_s"), "num", 1),
                    f(steps.get("analyze", {}).get("cpu_s"), "num", 1), ""]]), "",
         f"Início da rodada (preflight): {iso(st.get('run_started_epoch'))}. Último evento registrado: {iso(t_end)}. "
         f"Prazo máximo: {iso(st.get('deadline_epoch'))}.", "",
         md_table(["#", "hipótese", "tempo de validação (s)", "CPU (s)", "status"],
                  [[d["key"], d["hypothesis_id"], f(d["rec"].get("validation_wall_s"), "num", 1),
                    f(d["rec"].get("validation_cpu_s"), "num", 1), d.get("status")] for d in hyps]), "",
         "## Custos", "",
         f"Chamadas registradas em `token_usage` desde o início da rodada: {tok_n}; custo registrado: US$ {f(tok_usd, 'num', 4)}. "
         "A rodada não abriu o Claude Code headless nem a rotina diária; o trabalho de agente foi feito na sessão "
         "interativa já em curso, cujo consumo não passa pelo `token_usage` do laboratório. Nenhum serviço pago "
         "externo foi contratado.", "",
         "## Erros e interrupções", ""]
    S += [f"- {e['at']} {e.get('key')}: {e.get('error')}" for e in errs] or ["- Nenhuma exceção durante a validação."]
    S += [f"- {e['at']} parada: {e.get('reason')} (pendente a partir de {e.get('pending')})" for e in stops]
    S += ["", "Pendentes (sem veredito): " + (", ".join(pending) if pending else "nenhum") + "."]
    (out / "SYSTEM_PERFORMANCE.md").write_text("\n".join(S), encoding="utf-8")

    # ------------------------------------------------ JSON + resumo
    js = {"run": pre["run"], "generated_at": now, "prereg_sha256": st.get("prereg_sha256"),
          "prereg_audit_hash": st.get("prereg_audit_hash"), "settings": pre["settings"],
          "started_at": iso(st.get("run_started_epoch")), "deadline": iso(st.get("deadline_epoch")),
          "last_event_at": iso(t_end), "counts": count, "pending": pending, "funnel": reach, "steps": steps,
          "api_cost": {"token_usage_rows": tok_n, "usd": tok_usd},
          "hypotheses": [{**{k: v for k, v in r.items()}, "rationale": by_key[r["key"]]["pre"]["economic_rationale"],
                          "validation_reason": (by_key[r["key"]].get("validation") or {}).get("reason")} for r in rows],
          "correlations": [{"a": a, "b": b, "corr": c, "days": n} for (a, b), (c, n) in sorted(corr.items())],
          "disclaimer": DISCLAIMER}
    (out / f"{pre['run']}.json").write_text(json.dumps(js, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    st_ = pre["settings"]
    M = [f"# {pre['run']}", "", f"Gerado em {now} a partir do banco e dos artefatos da rodada. Pré-registro "
         f"`PREREGISTRATION.json` (sha256 `{st.get('prereg_sha256')}`) gravado no `audit_log` antes de qualquer teste.", "",
         f"> {DISCLAIMER}", "",
         "## Resultado", "",
         md_table(["status", "hipóteses"], [[k, v] for k, v in count.items()] + [["pendentes", len(pending)]]), "",
         ("**Nenhuma estratégia foi aprovada.** Isso é um resultado legítimo da rodada: as hipóteses foram "
          "pré-registradas e julgadas pelo protocolo gravado, sem alteração de critérios."
          if count["APROVADO"] + count["APROVADO_EXPLORATORIO"] == 0 else
          "Há hipóteses com APROVADO_EXPLORATORIO: isso autoriza apenas mais pesquisa, não paper trading "
          "(que exige APROVADO no modo definitivo) nem operação real."), "",
         md_table(["#", "hipótese", "categoria", "estratégia", "série", "direção", "status", "motivo"],
                  [[d["key"], d["hypothesis_id"], d["pre"]["category"], d["pre"]["strategy"], d["pre"]["series"],
                    d["pre"]["direction"], d.get("status"), d.get("status_reason")] for d in hyps]), "",
         "## Configuração", "",
         f"- Mercado: {st_['venue_market']}; ativos {', '.join(st_['assets'])}; timeframes {', '.join(st_['timeframes'])}.",
         f"- Capital: {st_['initial_capital']} na moeda de cotação. {st_['capital_currency_note']}",
         f"- Alavancagem simulada {st_['leverage']}x. Custos: {st_['costs']}.",
         f"- Dados: {st_['history']}. Corte `as_of` {st_['data_as_of']}. {st_['data_end_note']}",
         f"- Protocolo #{st_['protocol_id']} `{st_['protocol_sha256'][:12]}`, modo {st_['protocol_mode']}. "
         f"{st_['protocol_mode_consequence']}",
         f"- Duração máxima {st_['max_duration_hours']} h; orçamento adicional de API US$ {st_['extra_api_budget_usd']}.", "",
         "## Tempo, recursos e custos", "",
         f"Início (preflight) {iso(st.get('run_started_epoch'))}; último evento {iso(t_end)}. Validação: "
         f"{f(steps.get('validate', {}).get('wall_s'), 'num', 1)} s de parede e "
         f"{f(steps.get('validate', {}).get('cpu_s'), 'num', 1)} s de CPU. Backtests descritivos: "
         f"{f(steps.get('analyze', {}).get('wall_s'), 'num', 1)} s. Custo de API registrado no laboratório: "
         f"US$ {f(tok_usd, 'num', 4)} ({tok_n} chamadas). Detalhes em SYSTEM_PERFORMANCE.md.", "",
         "## Arquivos", "",
         "- `PREREGISTRATION.json`: hipóteses, regras e critérios, escritos antes dos testes.",
         "- `VALIDATION_REPORT.md`: gates, controles, sensibilidade e correção de Holm.",
         "- `RISK_REPORT.md`: drawdown, exposição, custos, funding, benchmark, regimes e correlação.",
         "- `SYSTEM_PERFORMANCE.md`: tempo, CPU, memória, custos e erros.",
         "- `STRATEGY_LEADERBOARD.csv`, `REJECTED_STRATEGIES.csv`, `RESEARCH_RUN_001.json`.",
         "- `state.json` (checkpoint), `events.jsonl` (eventos), `validate.log` (saída da validação).", ""]
    notes = out / "NOTES.md"
    if notes.exists():
        M += [notes.read_text(encoding="utf-8")]
    (out / f"{pre['run']}.md").write_text("\n".join(M), encoding="utf-8")
    run.state["report_generated_at"] = now
    run.save()
    print("Relatórios gravados em", out)
