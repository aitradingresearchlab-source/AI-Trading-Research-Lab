"""Portão de IA do desk: modos FREE / HYBRID / AI_RESEARCH e limites rígidos de gasto.

* FREE (padrão): nenhuma chamada paga. O portão recusa antes de montar qualquer comando.
* HYBRID: no máximo uma consulta automática por `hybrid_interval_minutes` (resumo de mercado com números já
  calculados pelo Python; a resposta é texto de interpretação, nunca sinal ou ordem) + consultas manuais.
* AI_RESEARCH: pedido manual dispara `lab daily run --mode economico --max-cost-usd <restante>` (rotina diária
  existente, com os agentes e o servidor MCP), com teto igual ao menor orçamento restante.

Antes de cada chamada: custo MÁXIMO estimado = (tokens de entrada estimados x preço de entrada + `max_output_tokens`
x preço de saída) x `safety_factor`, com preços de `[agents.pricing.<model>]`. Bloqueia se gasto + estimativa
passar do limite do dia (UTC), da semana (ISO, UTC) ou do mês (UTC). O gasto conta o custo real quando conhecido
e, enquanto não, a estimativa máxima (reserva). Custos estimados e reais ficam em colunas separadas (`ai_ledger`).
O `--max-budget-usd` do Claude Code recebe a mesma estimativa máxima, como segunda trava.
Respostas iguais dentro de `cache_ttl_hours` saem do cache (custo 0) e nada é reenviado.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import store as S

MODES = ("FREE", "HYBRID", "AI_RESEARCH")
CHARS_PER_TOKEN = 3.0      # estimativa conservadora (mais tokens que a média para texto em português)


class AIBlocked(Exception):
    pass


def ai_cfg(cfg) -> dict:
    return cfg.raw.get("desk", {}).get("ai", {})


def limits(conn: sqlite3.Connection, cfg) -> dict:
    """Limites efetivos: os de config são tetos; o dashboard só pode reduzi-los."""
    a = ai_cfg(cfg)
    out = {}
    for k in ("daily", "weekly", "monthly"):
        cap = float(a.get(f"{k}_limit_usd", {"daily": 1.0, "weekly": 5.0, "monthly": 20.0}[k]))
        ov = S.kv_get(conn, f"ai_limit_{k}", None)
        out[k] = min(cap, float(ov)) if ov is not None else cap
    return out


def period_starts(now_ms: int) -> dict:
    d = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc)
    day = d.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - timedelta(days=day.weekday())
    month = day.replace(day=1)
    return {k: int(v.timestamp() * 1000) for k, v in (("daily", day), ("weekly", week), ("monthly", month))}


def spent(conn: sqlite3.Connection, since_ms: int) -> dict:
    r = conn.execute("SELECT COALESCE(SUM(COALESCE(actual_cost_usd, est_max_cost_usd)), 0), "
                     "COALESCE(SUM(actual_cost_usd), 0), COALESCE(SUM(est_max_cost_usd), 0) FROM ai_ledger "
                     "WHERE ts_ms>=? AND status IN ('running','completed','error')", (since_ms,)).fetchone()
    return {"counted": float(r[0]), "actual": float(r[1]), "estimated": float(r[2])}


def price(cfg, model: str) -> dict | None:
    return (cfg.raw.get("agents", {}).get("pricing", {}) or {}).get(model)


def estimate_max_cost(cfg, prompt: str, *, max_output_tokens: int | None = None) -> dict:
    a = ai_cfg(cfg)
    model = a.get("model", "claude-haiku-5-5")
    p = price(cfg, model)
    if p is None:
        raise AIBlocked(f"modelo {model} sem preço em [agents.pricing]: custo não estimável, chamada bloqueada")
    tin = int(len(prompt) / CHARS_PER_TOKEN) + int(a.get("overhead_input_tokens", 40000))
    tout = int(max_output_tokens or a.get("max_output_tokens", 1500))
    cost = (tin * float(p["input"]) + tout * float(p["output"])) / 1e6 * float(a.get("safety_factor", 1.5))
    return {"model": model, "input_tokens": tin, "output_tokens": tout, "est_max_cost_usd": round(cost, 6)}


def check_budget(conn: sqlite3.Connection, cfg, est: float, now_ms: int | None = None) -> tuple[bool, str]:
    now = now_ms or S.now_ms()
    lim = limits(conn, cfg)
    for k, since in period_starts(now).items():
        sp = spent(conn, since)["counted"]
        if sp + est > lim[k] + 1e-12:
            return False, (f"limite {k} de US$ {lim[k]:.2f}: gasto contado US$ {sp:.4f} + estimativa máxima "
                           f"US$ {est:.4f} ultrapassaria o limite")
    return True, "dentro dos limites"


def claude_available(cfg) -> tuple[bool, str]:
    cmd = ai_cfg(cfg).get("command", "claude")
    found = shutil.which(cmd)
    if not found:
        return False, f"Claude Code ('{cmd}') não encontrado no PATH"
    if os.name == "nt" and found.lower().endswith((".cmd", ".bat")):
        return False, f"'{found}' é um wrapper .cmd (npm); use o instalador nativo (claude.exe)"
    return True, found


def ai_status(conn: sqlite3.Connection, cfg) -> dict:
    enabled = bool(S.kv_get(conn, "ai_enabled"))
    mode = S.kv_get(conn, "ai_mode") or "FREE"
    avail, where = claude_available(cfg)
    last = conn.execute("SELECT * FROM ai_ledger WHERE status IN ('completed','cached','error') ORDER BY id DESC "
                        "LIMIT 1").fetchone()
    now = S.now_ms()
    per = {k: spent(conn, v) for k, v in period_starts(now).items()}
    if not enabled or mode == "FREE":
        state = "Claude DESATIVADO (FREE MODE: nenhuma chamada paga)" if mode == "FREE" else \
            f"Claude DESATIVADO (modo {mode} selecionado, mas IA desligada)"
    elif not avail:
        state = f"Claude DESCONECTADO: {where}"
    else:
        state = f"Claude disponível ({mode}); chamadas só dentro dos limites"
    return {"enabled": enabled, "mode": mode, "available": avail, "where": where, "state": state,
            "model": ai_cfg(cfg).get("model"), "limits": limits(conn, cfg), "spent": per,
            "last_call": dict(last) if last else None}


class AIGateway:
    def __init__(self, cfg, conn: sqlite3.Connection, *, command: list[str] | None = None, runner=None):
        self.cfg = cfg
        self.conn = conn
        self.a = ai_cfg(cfg)
        self.command = command          # comando falso nos testes
        self.runner = runner or subprocess.run

    # ---- portão
    def _gate(self, purpose: str) -> str:
        mode = S.kv_get(self.conn, "ai_mode") or "FREE"
        if mode not in MODES:
            raise AIBlocked(f"modo de IA desconhecido: {mode}")
        if mode == "FREE":
            raise AIBlocked("FREE MODE: chamadas pagas desativadas")
        if not S.kv_get(self.conn, "ai_enabled"):
            raise AIBlocked("IA desligada (AI Off)")
        if S.kv_get(self.conn, "emergency"):
            raise AIBlocked("parada de emergência ativa")
        if purpose == "research" and mode != "AI_RESEARCH":
            raise AIBlocked("pesquisa com IA exige AI RESEARCH MODE")
        return mode

    def _ledger(self, **kw) -> int:
        cols = ", ".join(kw)
        cur = self.conn.execute(f"INSERT INTO ai_ledger ({cols}) VALUES ({', '.join('?' * len(kw))})", tuple(kw.values()))
        self.conn.commit()
        return int(cur.lastrowid)

    def _block(self, mode: str, purpose: str, reason: str, est: float = 0.0, sha: str | None = None) -> None:
        self._ledger(ts_ms=S.now_ms(), mode=mode, purpose=purpose, model=self.a.get("model"), prompt_sha256=sha,
                     est_max_cost_usd=est, status="blocked", reason=reason)
        S.event(self.conn, "ai", "warn", "ai_blocked", f"chamada de IA bloqueada ({purpose}): {reason}")
        self.conn.commit()

    def _real_command(self) -> list[str]:
        if self.command is not None:
            return list(self.command)
        if os.environ.get("LAB_FORBID_REAL_AI") == "1":
            raise AIBlocked("LAB_FORBID_REAL_AI=1: o Claude Code real está bloqueado (testes)")
        ok, where = claude_available(self.cfg)
        if not ok:
            raise AIBlocked(where)
        return [where]

    def consult(self, purpose: str, prompt: str) -> dict:
        """Consulta de texto (sem ferramentas). Devolve {'status', 'response', 'ledger_id', ...}."""
        sha = hashlib.sha256(prompt.encode()).hexdigest()
        mode = S.kv_get(self.conn, "ai_mode") or "FREE"
        try:
            mode = self._gate(purpose)
        except AIBlocked as e:
            self._block(mode, purpose, str(e), sha=sha)
            return {"status": "blocked", "reason": str(e)}
        ttl = float(self.a.get("cache_ttl_hours", 6)) * 3_600_000
        hit = self.conn.execute("SELECT response, created_ms FROM ai_cache WHERE prompt_sha256=?", (sha,)).fetchone()
        if hit and S.now_ms() - hit[1] <= ttl:
            lid = self._ledger(ts_ms=S.now_ms(), mode=mode, purpose=purpose, model=self.a.get("model"),
                               prompt_sha256=sha, est_max_cost_usd=0.0, actual_cost_usd=0.0, status="cached",
                               reason="resposta do cache", response=hit[0], finished_ms=S.now_ms())
            return {"status": "cached", "response": hit[0], "ledger_id": lid}
        try:
            est = estimate_max_cost(self.cfg, prompt)
            cmd = self._real_command()
        except AIBlocked as e:
            self._block(mode, purpose, str(e), sha=sha)
            return {"status": "blocked", "reason": str(e)}
        ok, why = check_budget(self.conn, self.cfg, est["est_max_cost_usd"])
        if not ok:
            self._block(mode, purpose, why, est["est_max_cost_usd"], sha)
            return {"status": "blocked", "reason": why, "estimate": est}
        lid = self._ledger(ts_ms=S.now_ms(), mode=mode, purpose=purpose, model=est["model"], prompt_sha256=sha,
                           est_max_cost_usd=est["est_max_cost_usd"], status="running", reason=why)
        workdir = Path(self.cfg.data_dir) / "ai_desk"       # fora do projeto: sem CLAUDE.md, hooks ou MCP do lab
        workdir.mkdir(parents=True, exist_ok=True)
        full = cmd + ["-p", prompt, "--model", est["model"], "--max-budget-usd", f"{est['est_max_cost_usd']:.4f}",
                      "--output-format", "json", "--tools", "", "--strict-mcp-config", "--no-session-persistence"]
        try:
            p = self.runner(full, cwd=str(workdir), capture_output=True, text=True,
                            timeout=float(self.a.get("call_timeout_seconds", 180)))
            out = json.loads(p.stdout or "{}")
            usage = out.get("usage") or {}
            actual = out.get("total_cost_usd")
            text = out.get("result")
            status = "completed" if p.returncode == 0 and not out.get("is_error") and text is not None else "error"
        except Exception as e:  # noqa: BLE001
            actual, usage, text, status = None, {}, None, "error"
            S.event(self.conn, "ai", "error", "ai_error", f"falha na chamada: {e}")
        self.conn.execute("UPDATE ai_ledger SET actual_cost_usd=?, input_tokens=?, output_tokens=?, status=?, "
                          "response=?, finished_ms=? WHERE id=?",
                          (float(actual) if actual is not None else None, usage.get("input_tokens"),
                           usage.get("output_tokens"), status, text, S.now_ms(), lid))
        if status == "completed":
            self.conn.execute("INSERT OR REPLACE INTO ai_cache VALUES (?, ?, ?, ?)", (sha, text, S.now_ms(), lid))
        S.event(self.conn, "ai", "info" if status == "completed" else "error", "ai_call",
                f"consulta {purpose}: {status}; estimado máx. US$ {est['est_max_cost_usd']:.4f}, real "
                f"{'US$ %.4f' % float(actual) if actual is not None else 'desconhecido'}")
        self.conn.commit()
        return {"status": status, "response": text, "ledger_id": lid, "estimate": est, "actual_cost_usd": actual}

    def start_research(self, lab_cmd: list[str] | None = None) -> dict:
        """AI RESEARCH: inicia a rotina diária existente com teto de custo = menor orçamento restante."""
        mode = S.kv_get(self.conn, "ai_mode") or "FREE"
        try:
            self._gate("research")
        except AIBlocked as e:
            self._block(mode, "research", str(e))
            return {"status": "blocked", "reason": str(e)}
        lim = limits(self.conn, self.cfg)
        now = S.now_ms()
        remaining = min(lim[k] - spent(self.conn, s)["counted"] for k, s in period_starts(now).items())
        cap = round(remaining, 4)
        if cap <= 0.01:
            reason = f"orçamento restante US$ {remaining:.4f} insuficiente"
            self._block(mode, "research", reason)
            return {"status": "blocked", "reason": reason}
        if lab_cmd is None and os.environ.get("LAB_FORBID_REAL_AI") == "1":
            self._block(mode, "research", "LAB_FORBID_REAL_AI=1")
            return {"status": "blocked", "reason": "LAB_FORBID_REAL_AI=1"}
        import sys

        cmd = (lab_cmd or [sys.executable, "-m", "trading_lab"]) + [
            "daily", "run", "--mode", "economico", "--max-cost-usd", f"{cap:.4f}", "--detach", "--actor", "desk:ai_research"]
        lid = self._ledger(ts_ms=now, mode=mode, purpose="research", model="rotina diária (agentes)",
                           est_max_cost_usd=cap, status="running", reason="teto = menor orçamento restante")
        p = self.runner(cmd, cwd=str(self.cfg.root), capture_output=True, text=True, timeout=120)
        ok = p.returncode == 0
        self.conn.execute("UPDATE ai_ledger SET status=?, response=? WHERE id=?",
                          ("running" if ok else "error", (p.stdout or p.stderr or "")[-2000:], lid))
        S.event(self.conn, "ai", "info" if ok else "error", "research_started",
                f"rotina de pesquisa com IA {'iniciada' if ok else 'falhou'}; teto US$ {cap:.4f}")
        self.conn.commit()
        return {"status": "started" if ok else "error", "cap_usd": cap, "ledger_id": lid}

    def reconcile_research(self, lab_conn: sqlite3.Connection | None) -> None:
        """Preenche o custo real das pesquisas com IA a partir de `daily_runs.ai_cost_usd` (lab.db)."""
        if lab_conn is None:
            return
        for r in self.conn.execute("SELECT id, ts_ms FROM ai_ledger WHERE purpose='research' AND status='running'"):
            run = lab_conn.execute("SELECT status, ai_cost_usd FROM daily_runs WHERE started_by='desk:ai_research' "
                                   "AND started_at >= ? ORDER BY id LIMIT 1",
                                   (datetime.fromtimestamp(r[1] / 1000 - 5, tz=timezone.utc).isoformat(timespec="seconds"),)
                                   ).fetchone()
            if run and run[0] not in ("running", "paused"):
                self.conn.execute("UPDATE ai_ledger SET status=?, actual_cost_usd=?, finished_ms=? WHERE id=?",
                                  ("completed" if run[0] == "completed" else "error", run[1], S.now_ms(), r[0]))
        self.conn.commit()

    # ---- chamado pelo motor a cada ciclo (nunca pelo dashboard)
    def tick(self, brief_prompt=None) -> dict | None:
        req = S.kv_get(self.conn, "ai_request", None)
        done = S.kv_get(self.conn, "ai_request_done", None)
        if req and req.get("id") != done:
            S.kv_set(self.conn, "ai_request_done", req.get("id"), log=False)
            if req.get("purpose") == "research":
                return self.start_research()
            return self.consult("manual", (brief_prompt or market_brief_prompt)(self.conn, self.cfg))
        mode = S.kv_get(self.conn, "ai_mode") or "FREE"
        if mode != "HYBRID" or not S.kv_get(self.conn, "ai_enabled"):
            return None
        last = self.conn.execute("SELECT MAX(ts_ms) FROM ai_ledger WHERE purpose='hybrid_auto'").fetchone()[0]
        every = float(self.a.get("hybrid_interval_minutes", 240)) * 60_000
        if last is None or S.now_ms() - last >= every:
            return self.consult("hybrid_auto", (brief_prompt or market_brief_prompt)(self.conn, self.cfg))
        return None


def market_brief_prompt(conn: sqlite3.Connection, cfg) -> str:
    """Prompt com números já calculados pelo Python (o modelo só interpreta; não recebe ordens para executar)."""
    from . import snapshot as SN

    d = cfg.raw.get("desk", {})
    coins = S.kv_get(conn, "watchlist") or d.get("assets", [])
    rows = []
    for m in SN.market(conn, coins, d):
        rows.append({k: (round(v, 6) if isinstance(v, float) else v) for k, v in m.items()
                     if k in ("coin", "price", "change_24h", "funding_1h", "oi_usd", "vol_24h_ann", "pressure",
                              "trend", "regime", "signals", "stale")})
    # carimbo truncado em 15 min: a mesma pergunta com os mesmos números no mesmo intervalo sai do cache
    return ("Você é um analista de pesquisa de um laboratório que só faz SIMULAÇÃO (nenhuma ordem real). "
            "Os números abaixo foram calculados por código determinístico a partir da API pública da Hyperliquid. "
            "Em até 150 palavras, em português, descreva o que eles mostram, diga o que é inferência e o que é "
            "observação, e não dê recomendação de compra ou venda nem probabilidades.\n"
            f"Dados ({S.now_ms() // 900_000 * 900_000}): {json.dumps(rows, ensure_ascii=False, default=str)}")
