"""Protocolo de validação: critérios CONGELADOS antes do teste.

O protocolo é a seção [validation] da configuração no momento do REGISTRO da hipótese.
Ele é validado, serializado de forma canônica, identificado por sha256 e gravado na tabela
`validation_protocols` (só inserção; gatilhos SQL impedem UPDATE/DELETE). Cada hipótese
aponta para o protocolo com que foi registrada e é julgada SEMPRE por ele: editar
config/lab.toml depois não muda o veredito de nenhuma hipótese já registrada.

Este módulo não importa nada de `research`, `mcp_server` ou `cli` (independência do agente
que gera estratégias; verificado em tests/test_validation.py).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from ..core.errors import ConfigError
from ..core.hashing import hash_obj, stable_json
from ..storage.db import append_audit, utc_now_iso

PROTOCOL_VERSION = "1"

# chave -> (tipo, mínimo, máximo); None = sem limite
SCHEMA: dict[str, tuple] = {
    "objective": (str, None, None),
    "mode": (str, None, None),
    "holdout_months": (int, 1, 120),
    "min_holdout_months": (int, 1, 120),
    "in_sample_years": (float, 1, 50),
    "min_trades": (int, 1, None),
    "gate1_min_sharpe": (float, None, None),
    "gate1_min_profit_factor": (float, 0, None),
    "gate1_max_plausible_sharpe": (float, 0, None),
    "gate1_min_plateau_ratio": (float, 0, 1),
    "gate1_min_positive_neighbors": (float, 0, 1),
    "permutations_in_sample": (int, 1000, None),
    "p_value_in_sample": (float, 0, 1),
    "gate2_method": (str, None, None),
    "robustness_methods": (list, None, None),
    "robustness_permutations": (int, 0, None),
    "block_length": (int, 0, None),
    "walk_forward_train_years": (float, 1, 50),
    "walk_forward_step_days": (int, 1, 3650),
    "min_oos_years": (float, 0, None),
    "gate3_min_sharpe": (float, None, None),
    "gate3_min_profit_factor": (float, 0, None),
    "min_oos_trades": (int, 1, None),
    "permutations_walk_forward": (int, 200, None),
    "permutations_walk_forward_definitive": (int, 200, None),
    "p_value_wf_1y": (float, 0, 1),
    "p_value_wf_2y": (float, 0, 1),
    "multiple_testing_method": (str, None, None),
    "dsr_min": (float, 0, 1),
    "snooping_alpha": (float, 0, 1),
    "snooping_bootstrap": (int, 100, None),
    "cost_stress_multiplier": (float, 1, None),
    "holdout_alpha": (float, 0, 1),
    "holdout_permutations": (int, 100, None),
    "monte_carlo_paths": (int, 100, None),
    "confidence_level": (float, 0, 1),
    "regime_trend_days": (int, 2, None),
    "regime_vol_days": (int, 2, None),
}
CHOICES = {"objective": ("sharpe",), "mode": ("exploratory", "definitive"),
           "gate2_method": ("bar", "block", "stationary_bootstrap"),
           "multiple_testing_method": ("holm", "bh")}

# arquivos cujo conteúdo define o cálculo da validação (hash gravado com o protocolo e o resultado)
CODE_FILES = ("validation/stats.py", "validation/permutation.py", "validation/walk_forward.py",
              "validation/gates.py", "validation/runner.py", "validation/regimes.py", "validation/protocol.py",
              "optimization/sweep.py", "backtest/core.py", "backtest/engine.py", "backtest/panel.py",
              "backtest/data.py")


def build_protocol(section: dict, *, enforce_minimums: bool = True) -> dict:
    """Valida a seção [validation] e devolve o protocolo canônico. Os mínimos do pedido
    (1.000 permutações in-sample, 200 no walk-forward, 4 anos) são impostos aqui.
    `enforce_minimums=False` existe SÓ para testes com dados sintéticos pequenos; a CLI e o
    servidor MCP sempre usam os mínimos, e o protocolo gravado mostra os números usados."""
    out = {}
    for key, (typ, lo, hi) in SCHEMA.items():
        if key not in section:
            raise ConfigError(f"validation.{key} ausente: o protocolo precisa de todos os critérios.")
        v = section[key]
        if typ is float:
            v = float(v)
        elif typ is int:
            if float(v) != int(v):
                raise ConfigError(f"validation.{key} deve ser inteiro.")
            v = int(v)
        elif typ is list:
            v = [str(x) for x in v]
        else:
            v = str(v)
        if lo is not None and v < lo and (enforce_minimums or typ not in (int, float) or lo <= 1):
            raise ConfigError(f"validation.{key}={v} abaixo do mínimo {lo}.")
        if hi is not None and v > hi:
            raise ConfigError(f"validation.{key}={v} acima do máximo {hi}.")
        if key in CHOICES and v not in CHOICES[key]:
            raise ConfigError(f"validation.{key}={v}; opções: {CHOICES[key]}")
        out[key] = v
    for m in out["robustness_methods"]:
        if m not in CHOICES["gate2_method"]:
            raise ConfigError(f"Método de robustez desconhecido: {m}")
    if enforce_minimums and (out["in_sample_years"] < 4 or out["walk_forward_train_years"] < 4):
        raise ConfigError("O protocolo exige janelas in-sample/treino de pelo menos 4 anos.")
    if out["permutations_walk_forward_definitive"] < out["permutations_walk_forward"]:
        raise ConfigError("permutations_walk_forward_definitive deve ser >= permutations_walk_forward.")
    out["protocol_version"] = PROTOCOL_VERSION
    out["minimums_enforced"] = bool(enforce_minimums)
    return out


def protocol_hash(protocol: dict) -> str:
    return hash_obj(protocol)


def validation_code_hash() -> str:
    base = Path(__file__).resolve().parents[1]
    h = hashlib.sha256()
    for rel in CODE_FILES:
        p = base / rel
        h.update(rel.encode())
        h.update(p.read_bytes() if p.exists() else b"<ausente>")
    return h.hexdigest()


def store_protocol(conn: sqlite3.Connection, protocol: dict, actor: str = "system") -> int:
    """Grava (ou reutiliza, se idêntico) o protocolo. Devolve o id."""
    ph = protocol_hash(protocol)
    row = conn.execute("SELECT id FROM validation_protocols WHERE protocol_hash=?", (ph,)).fetchone()
    if row:
        return int(row[0])
    cur = conn.execute("INSERT INTO validation_protocols (protocol_hash, protocol_json, code_hash, created_at) "
                       "VALUES (?,?,?,?)", (ph, stable_json(protocol), validation_code_hash(), utc_now_iso()))
    pid = int(cur.lastrowid)
    append_audit(conn, actor, "validation_protocol_registered", entity="validation_protocols", entity_id=pid,
                 payload={"protocol_hash": ph})
    return pid


def load_protocol(conn: sqlite3.Connection, protocol_id: int) -> dict:
    row = conn.execute("SELECT protocol_hash, protocol_json FROM validation_protocols WHERE id=?",
                       (protocol_id,)).fetchone()
    if row is None:
        raise ConfigError(f"Protocolo {protocol_id} não existe.")
    proto = json.loads(row[1])
    if protocol_hash(proto) != row[0]:
        raise ConfigError(f"Protocolo {protocol_id} corrompido: hash não confere.")
    return proto
