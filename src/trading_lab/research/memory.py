"""Memória persistente de pesquisa (`research/memory/`).

* `hypotheses.jsonl`, `rejections.jsonl`, `experiments.jsonl`: reconstruídos do banco a cada sincronização
  (o banco é a fonte; hipóteses e resultados são só inserção e não podem ser apagados);
* `knowledge.jsonl`: descobertas determinísticas, só acréscimo, cada uma com IDs de evidência;
* `errors.jsonl`: erros operacionais, só acréscimo;
* `limitations.json`: limitações conhecidas dos dados e do ambiente;
* `MEMORY.md`: índice legível.

`consult()` é chamada antes de planejar qualquer hipótese nova: devolve o que já foi testado (para não
repetir) e a cobertura por estratégia/ativo/timeframe (para priorizar o que menos se sabe). Não usa
desempenho para escolher candidatos, só a cobertura.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

FINAL = ("APROVADO", "APROVADO_EXPLORATORIO", "REPROVADO", "INCONCLUSIVO", "ERRO")

SEED_LIMITATIONS = [
    {"key": "funding_451", "text": "A API REST de futuros da Binance responde HTTP 451 neste ambiente; o funding "
     "armazenado termina em 2026-11-30 16:00 UTC e o motor recorta os perpétuos nesse ponto. Novos candles não "
     "ampliam a janela dos perpétuos enquanto o funding não for atualizado."},
    {"key": "usdt_not_usdc", "text": "Os perpétuos usados são cotados em USDT; o capital simulado é em USDT. USDC e "
     "USDT não são tratados como equivalentes."},
    {"key": "single_venue", "text": "Só a Binance tem histórico suficiente (≥ 4 anos de in-sample + 1 de fora da "
     "amostra + 12 meses de holdout). Resultados de uma exchange não são transferidos para outra."},
    {"key": "exploratory_mode", "text": "Protocolo em modo exploratório: o status máximo é APROVADO_EXPLORATORIO e o "
     "holdout final nunca é avaliado pelo programa. Aprovação não é garantia de rentabilidade."},
    {"key": "no_order_flow_in_panel", "text": "Os candles têm taker_buy_base/quote, mas o Panel do motor de validação "
     "não os carrega. Hipóteses de microestrutura (fluxo agressor, desequilíbrio de book) não são testáveis sem "
     "mudar o código de validação, o que muda o hash do protocolo; o Dia 5 usa volume_breakout (volume total)."},
    {"key": "no_orderbook_oi", "text": "Não há livro de ofertas, open interest nem liquidações armazenados; "
     "'desequilíbrios de mercado' só podem ser estudados via funding."},
    {"key": "sol_history", "text": "SOLUSDT perp começa em 2020-09-14; com aquecimento longo pode não sobrar 1 ano "
     "de fora da amostra. O gerador descarta a combinação antes do registro em vez de registrar algo inconclusivo."},
    {"key": "ephemeral_cloud", "text": "Quando o laboratório roda num contêiner de nuvem efêmero, o estado some ao "
     "reciclar o contêiner (não há remoto git). A operação contínua confiável é na máquina do usuário."},
    {"key": "holm_family_grows", "text": "A correção de Holm usa a família inteira do banco: cada hipótese nova torna "
     "o limite efetivo mais rigoroso para todas as seguintes."},
]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _furthest_gate(gates: list[dict]) -> int:
    done = [g["gate"] for g in gates or [] if g.get("outcome") not in (None, "NAO_EXECUTADO")]
    return max(done) if done else 0


def _failed_gate(gates: list[dict]) -> int | None:
    for g in gates or []:
        if g.get("outcome") == "FALHOU":
            return int(g["gate"])
    return None


def parse_series(series: str) -> dict:
    venue, market, symbol, tf = series.split("/")
    asset = symbol[:-4] if symbol.endswith(("USDT", "USDC")) else symbol
    return {"venue": venue, "market": market, "symbol": symbol, "timeframe": tf, "asset": asset}


def hypothesis_records(conn) -> list[dict]:
    rows = conn.execute(
        """SELECT h.id, h.strategy, h.series, h.status, h.status_reason, h.search_space_json, h.grid_size,
                  h.config_json, h.registered_by, h.registered_at, h.finished_at, h.statement,
                  v.summary_json, v.reason AS v_reason
           FROM hypotheses h LEFT JOIN validation_results v ON v.hypothesis_id = h.id ORDER BY h.id""").fetchall()
    out = []
    for r in rows:
        cfg = json.loads(r["config_json"])
        s = json.loads(r["summary_json"]) if r["summary_json"] else {}
        gates = s.get("gates") or []
        g = {int(x["gate"]): x for x in gates}
        mt = (s.get("controls") or {}).get("multiple_testing") or {}
        rec = {"id": r["id"], "strategy": r["strategy"], "series": r["series"], **parse_series(r["series"]),
               "direction": cfg.get("direction"), "leverage": cfg.get("leverage"), "status": r["status"],
               "reason": r["v_reason"] or r["status_reason"], "grid_size": r["grid_size"],
               "search_space": json.loads(r["search_space_json"]), "registered_by": r["registered_by"],
               "registered_at": r["registered_at"], "finished_at": r["finished_at"],
               "statement": r["statement"], "furthest_gate": _furthest_gate(gates), "failed_gate": _failed_gate(gates),
               "selected_params": s.get("selected_params"), "is_metrics": s.get("is_metrics"),
               "gate1_sharpe": (g.get(1) or {}).get("statistic"), "gate2_p": (g.get(2) or {}).get("p_value"),
               "gate2_holm": mt.get("gate2_adjusted"), "family_size_at_test": mt.get("family_size"),
               "layout": {k: (s.get("layout") or {}).get(k) for k in ("is_start_ms", "is_end_ms", "holdout_start_ms",
                                                                      "is_years", "oos_years")}}
        out.append(rec)
    return out


def experiment_records(conn) -> list[dict]:
    rows = conn.execute(
        """SELECT b.id, s.name AS strategy, b.series, b.params_json, b.config_json, b.window_start, b.window_end,
                  b.sample, b.metrics_json, b.requested_by, b.created_at
           FROM backtests b JOIN strategies s ON s.id = b.strategy_id ORDER BY b.id""").fetchall()
    out = []
    for r in rows:
        m = json.loads(r["metrics_json"] or "{}")
        cfg = json.loads(r["config_json"] or "{}")
        out.append({"id": r["id"], "strategy": r["strategy"], "series": r["series"], "sample": r["sample"],
                    "params": json.loads(r["params_json"]), "direction": cfg.get("direction"),
                    "fee_bps": cfg.get("fee_bps"), "slippage_bps": cfg.get("slippage_bps"),
                    "window_start": r["window_start"], "window_end": r["window_end"],
                    "sharpe": m.get("sharpe"), "total_return": m.get("total_return"),
                    "max_drawdown": m.get("max_drawdown"), "n_trades": m.get("n_trades"),
                    "requested_by": r["requested_by"], "created_at": r["created_at"]})
    return out


class ResearchMemory:
    def __init__(self, path: Path):
        self.dir = Path(path)
        self.dir.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- arquivos
    def _p(self, name: str) -> Path:
        return self.dir / name

    def _write_jsonl(self, name: str, rows: list[dict]) -> None:
        tmp = self._p(name + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, default=str, sort_keys=True) + "\n")
        tmp.replace(self._p(name))

    def read_jsonl(self, name: str) -> list[dict]:
        p = self._p(name)
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:  # linha truncada por queda: ignorada, nunca reescrita
                    continue
        return out

    def _append(self, name: str, rec: dict) -> None:
        with self._p(name).open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str, sort_keys=True) + "\n")

    # ---------------------------------------------------------------- escrita
    def add_knowledge(self, key: str, text: str, *, evidence: dict, day: int | None = None,
                      kind: str = "finding") -> bool:
        """Acrescenta uma descoberta (só uma vez por chave). Devolve False se a chave já existia."""
        if any(k.get("key") == key for k in self.read_jsonl("knowledge.jsonl")):
            return False
        self._append("knowledge.jsonl", {"key": key, "kind": kind, "text": text, "evidence": evidence, "day": day,
                                         "recorded_at": now_iso()})
        return True

    def add_error(self, where: str, error: str, *, day: int | None = None, detail: str | None = None) -> None:
        self._append("errors.jsonl", {"where": where, "error": error, "detail": detail, "day": day,
                                      "recorded_at": now_iso()})

    def limitations(self) -> list[dict]:
        p = self._p("limitations.json")
        cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        keys = {x["key"] for x in cur}
        changed = False
        for s in SEED_LIMITATIONS:
            if s["key"] not in keys:
                cur.append({**s, "recorded_at": now_iso()})
                changed = True
        if changed or not p.exists():
            p.write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")
        return cur

    def add_limitation(self, key: str, text: str) -> None:
        cur = self.limitations()
        if key not in {x["key"] for x in cur}:
            cur.append({"key": key, "text": text, "recorded_at": now_iso()})
            self._p("limitations.json").write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")

    # ---------------------------------------------------------------- sincronização e consulta
    def sync(self, conn) -> dict:
        hyps = hypothesis_records(conn)
        self._write_jsonl("hypotheses.jsonl", hyps)
        self._write_jsonl("rejections.jsonl", [
            {k: h[k] for k in ("id", "strategy", "series", "direction", "status", "reason", "failed_gate",
                               "gate1_sharpe", "gate2_p", "registered_by")}
            for h in hyps if h["status"] in ("REPROVADO", "INCONCLUSIVO", "ERRO")])
        self._write_jsonl("experiments.jsonl", experiment_records(conn))
        self.limitations()
        self._seed_knowledge(hyps)
        self.write_index()
        return {"hypotheses": len(hyps), "sha256": self.snapshot_hash()}

    def _seed_knowledge(self, hyps: list[dict]) -> None:
        """Fatos determinísticos sobre o que já estava no banco antes do programa (ex.: RESEARCH RUN 001)."""
        done = [h for h in hyps if h["status"] in FINAL]
        if not done:
            return
        ids = [h["id"] for h in done]
        by_gate: dict[str, list[int]] = {}
        for h in done:
            by_gate.setdefault(str(h["failed_gate"]), []).append(h["id"])
        approved = [h["id"] for h in done if h["status"].startswith("APROVADO")]
        self.add_knowledge(
            f"baseline_{max(ids)}",
            f"Antes desta consulta havia {len(done)} hipóteses com veredito (#{min(ids)}–#{max(ids)}); "
            f"aprovadas: {len(approved)}. Falha por gate: "
            + ", ".join(f"gate {k}: {len(v)}" for k, v in sorted(by_gate.items())) + ".",
            evidence={"hypothesis_ids": ids, "by_failed_gate": by_gate, "approved": approved}, kind="baseline")

    def snapshot_hash(self) -> str:
        h = hashlib.sha256()
        for name in ("hypotheses.jsonl", "rejections.jsonl", "experiments.jsonl", "knowledge.jsonl",
                     "errors.jsonl", "limitations.json"):
            p = self._p(name)
            h.update(name.encode())
            h.update(p.read_bytes() if p.exists() else b"")
        return h.hexdigest()

    def consult(self) -> dict:
        hyps = self.read_jsonl("hypotheses.jsonl")
        tested = {(h["strategy"], h["series"], h.get("direction")) for h in hyps}
        coverage: dict[str, int] = {}
        for h in hyps:
            for k in (f"strategy:{h['strategy']}", f"asset:{h['asset']}", f"timeframe:{h['timeframe']}",
                      f"cell:{h['strategy']}|{h['asset']}|{h['timeframe']}"):
                coverage[k] = coverage.get(k, 0) + 1
        status: dict[str, int] = {}
        for h in hyps:
            status[h["status"]] = status.get(h["status"], 0) + 1
        return {"tested": tested, "coverage": coverage, "status_counts": status, "n_hypotheses": len(hyps),
                "n_knowledge": len(self.read_jsonl("knowledge.jsonl")), "n_errors": len(self.read_jsonl("errors.jsonl")),
                "limitations": [x["key"] for x in self.limitations()], "sha256": self.snapshot_hash()}

    # ---------------------------------------------------------------- índice
    def write_index(self) -> None:
        hyps = self.read_jsonl("hypotheses.jsonl")
        know = self.read_jsonl("knowledge.jsonl")
        errs = self.read_jsonl("errors.jsonl")
        lims = self.limitations()
        st: dict[str, int] = {}
        for h in hyps:
            st[h["status"]] = st.get(h["status"], 0) + 1
        lines = ["# Memória de pesquisa", "",
                 f"Atualizada em {now_iso()}. Gerada por `lab program memory`; não edite à mão os arquivos "
                 "reconstruídos do banco.", "",
                 "| Arquivo | Conteúdo | Registros |", "|---|---|---|",
                 f"| hypotheses.jsonl | todas as hipóteses do banco, com gates e métricas IS | {len(hyps)} |",
                 f"| rejections.jsonl | reprovadas, inconclusivas e com erro | "
                 f"{len(self.read_jsonl('rejections.jsonl'))} |",
                 f"| experiments.jsonl | todos os backtests gravados | {len(self.read_jsonl('experiments.jsonl'))} |",
                 f"| knowledge.jsonl | descobertas (só acréscimo, com evidência) | {len(know)} |",
                 f"| errors.jsonl | erros operacionais (só acréscimo) | {len(errs)} |",
                 f"| limitations.json | limitações conhecidas | {len(lims)} |", "",
                 "## Hipóteses por status", ""]
        lines += [f"- {k}: {v}" for k, v in sorted(st.items())] or ["- nenhuma"]
        lines += ["", "## Descobertas mais recentes", ""]
        lines += [f"- [{k.get('day') or '-'}] {k['text']}" for k in know[-15:]] or ["- nenhuma"]
        lines += ["", "## Limitações", ""] + [f"- **{x['key']}**: {x['text']}" for x in lims]
        if errs:
            lines += ["", "## Erros recentes", ""] + [f"- {e['recorded_at']} {e['where']}: {e['error']}"
                                                        for e in errs[-10:]]
        self._p("MEMORY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
