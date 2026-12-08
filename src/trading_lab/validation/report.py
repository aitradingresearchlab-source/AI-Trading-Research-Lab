"""Relatório Markdown de uma validação, gerado SÓ a partir do que foi gravado no banco."""

from __future__ import annotations

from ..backtest.report import fmt
from .gates import GATE_NAMES
from .runner import DISCLAIMER


def _f(x, kind="num"):
    if x in ("inf", "-inf"):
        return "∞" if x == "inf" else "−∞"
    return fmt(x, kind)


def render_validation(h: dict, r: dict | None) -> str:
    out = [f"# Validação da hipótese #{h['id']}: {h['strategy']} em `{h['series']}`", "",
           f"> {DISCLAIMER}", "",
           f"- **Hipótese:** {h['statement']}",
           f"- **Hipótese nula:** {h['null_hypothesis']}",
           f"- **Contraparte:** {h['counterparty']}",
           f"- **Registrada em** {h['registered_at']} por `{h['registered_by']}`; protocolo #{h['protocol_id']} "
           f"(modo {h['protocol']['mode']}); grade de {h['grid_size']} combinações; semente {h['seed']}",
           f"- **Status:** **{h['status']}**" + (f": {h['status_reason']}" if h.get("status_reason") else ""), ""]
    if r is None:
        return "\n".join(out + ["Ainda não validada.", ""])
    s = r["summary"]
    lay = s.get("layout", {})
    out += ["## Layout temporal", "",
            f"- In-sample: {lay.get('is_start_ms')} → {lay.get('is_end_ms')} ({_f(lay.get('is_years'))} anos)",
            f"- Walk-forward OOS: {lay.get('is_end_ms')} → {lay.get('holdout_start_ms')} ({_f(lay.get('oos_years'))} anos)",
            f"- Holdout final (reservado): {lay.get('holdout_start_ms')} → {lay.get('data_end_ms')}", "",
            "## Gates", "", "| Gate | Resultado | Estatística (Sharpe) | p-valor | N | Motivo |", "|---|---|---:|---:|---:|---|"]
    for g in r["gates"]:
        d = g["details"]
        out.append(f"| {g['gate']}. {GATE_NAMES[g['gate']]} | {g['outcome']} | {_f(g['statistic'])} | "
                   f"{_f(g['p_value'])} | {g['n_permutations'] or ''} | {'; '.join(d.get('reasons', []))} |")
    if s.get("selected_params"):
        m = s.get("is_metrics") or {}
        out += ["", f"**Parâmetros escolhidos no in-sample (centro do platô):** `{s['selected_params']}` — Sharpe "
                f"{_f(m.get('sharpe'))}, retorno {_f(m.get('total_return'), 'pct')}, PF {_f(m.get('profit_factor'))}, "
                f"{m.get('n_trades')} operações."]
    om = s.get("oos_metrics")
    if om:
        out += ["", f"**Walk-forward (OOS costurado, uma simulação contínua):** Sharpe {_f(om.get('sharpe'))}, retorno "
                f"{_f(om.get('total_return'), 'pct')}, PF {_f(om.get('profit_factor'))}, {om.get('n_trades')} operações."]
    c = s.get("controls", {})
    out += ["", "## Controles adicionais", ""]
    if "dsr" in c:
        d = c["dsr"]
        out.append(f"- Deflated Sharpe Ratio (in-sample, {d['n_trials']} tentativas acumuladas): {_f(d['dsr'])} "
                   f"(PSR vs 0: {_f(d['psr_vs_zero'])})")
    if "spa" in c:
        out.append(f"- Data snooping na grade: SPA de Hansen p = {_f(c['spa']['p_value'])}; Reality Check de White "
                   f"p = {_f(c['reality_check']['p_value'])}")
    mt = c.get("multiple_testing")
    if mt:
        out.append(f"- Múltiplos testes ({mt['method']}, família de {mt['family_size']} hipóteses): Gate 2 p "
                   f"{_f(mt['gate2_raw'])} → {_f(mt['gate2_adjusted'])}; Gate 4 p {_f(mt['gate4_raw'])} → "
                   f"{_f(mt['gate4_adjusted'])}")
    if c.get("cost_stress"):
        out.append("- Estresse de custos (OOS): " + "; ".join(
            f"x{k}: Sharpe {_f(v.get('sharpe'))}" for k, v in c["cost_stress"].items()))
    if c.get("null_comparison"):
        out += ["", "### Comparação de hipóteses nulas (Gate 2)", "", "| Método | N | p-valor | média nula | 5% / 50% / 95% |",
                "|---|---:|---:|---:|---|"]
        for k, v in c["null_comparison"].items():
            q = v.get("q05_q50_q95") or []
            out.append(f"| {k} | {v['n']} | {_f(v['p_value'])} | {_f(v.get('mean'))} | "
                       f"{' / '.join(_f(x) for x in q)} |")
    for key, label in (("is_sharpe_ci", "IC do Sharpe in-sample"), ("oos_sharpe_ci", "IC do Sharpe OOS")):
        if c.get(key) and c[key].get("analytic"):
            ci = c[key]
            out.append(f"- {label} ({_f(ci['level'], 'pct')}): analítico [{_f(ci['analytic'][0])}, "
                       f"{_f(ci['analytic'][1])}], bootstrap [{_f(ci['bootstrap'][0])}, {_f(ci['bootstrap'][1])}]")
    if c.get("monte_carlo", {}).get("paths"):
        mc = c["monte_carlo"]
        out.append(f"- Monte Carlo OOS ({mc['paths']} caminhos): retorno total {', '.join(_f(x, 'pct') for x in mc['total_return_q'])}"
                   f"; drawdown máx. {', '.join(_f(x, 'pct') for x in mc['max_drawdown_q'])}; P(perda) "
                   f"{_f(mc['prob_loss'], 'pct')}")
    if c.get("regimes"):
        out += ["", "### Regimes (OOS)", "", "| Dimensão | Regime | Barras | Retorno | Sharpe |", "|---|---|---:|---:|---:|"]
        for dim, regs in c["regimes"].items():
            for k, v in regs.items():
                out.append(f"| {dim} | {k} | {v['bars']} | {_f(v['total_return'], 'pct')} | {_f(v['sharpe'])} |")
    if r.get("folds"):
        out += ["", "### Dobras do walk-forward", "", "| Dobra | Teste | Parâmetros | Sharpe treino | Retorno teste | Ops |",
                "|---:|---|---|---:|---:|---:|"]
        from ..data.symbols import ms_to_iso
        for f in r["folds"]:
            out.append(f"| {f['fold']} | {ms_to_iso(f['test_start'])[:10]} | {f['params_json']} | "
                       f"{_f(f['train_objective'])} | {_f(f['test_return'], 'pct')} | {f['test_trades']} |")
    if s.get("holdout"):
        ho = s["holdout"]
        out += ["", f"**Holdout final:** {ho.get('outcome')} — {ho.get('reason') or ''} Sharpe {_f(ho.get('sharpe'))}, "
                f"p {_f(ho.get('p_value'))}"]
    out += ["", f"Hash do resultado: `{r['result_hash']}`; código de validação `{r['code_hash'][:12]}`; "
            f"artefatos em `{r['artifacts_dir']}`.", ""]
    return "\n".join(out)
