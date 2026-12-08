"""Carregamento e validação da configuração (TOML, biblioteca padrão).

Ordem de precedência: config/lab.toml  <  config/local.toml  <  arquivo em LAB_CONFIG.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import ConfigError
from .paths import project_root, resolve

REQUIRED_SECTIONS = ("lab", "execution", "data", "costs", "validation", "risk")


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"TOML inválido em {path}: {exc}") from exc


@dataclass(frozen=True)
class LabConfig:
    """Configuração imutável. Acesse as seções como dicionários: cfg.costs['taker_fee_bps']."""

    raw: dict[str, Any]
    root: Path
    sources: tuple[Path, ...] = field(default_factory=tuple)

    def section(self, name: str) -> dict[str, Any]:
        return dict(self.raw.get(name, {}))

    @property
    def lab(self) -> dict[str, Any]:
        return self.section("lab")

    @property
    def execution(self) -> dict[str, Any]:
        return self.section("execution")

    @property
    def data(self) -> dict[str, Any]:
        return self.section("data")

    @property
    def costs(self) -> dict[str, Any]:
        return self.section("costs")

    @property
    def validation(self) -> dict[str, Any]:
        return self.section("validation")

    @property
    def risk(self) -> dict[str, Any]:
        return self.section("risk")

    @property
    def data_dir(self) -> Path:
        return resolve(self.lab.get("data_dir", "data"), self.root)

    @property
    def database_path(self) -> Path:
        return resolve(self.lab.get("database", "data/lab.db"), self.root)

    @property
    def random_seed(self) -> int:
        return int(self.lab.get("random_seed", 42))


def validate(raw: dict[str, Any]) -> None:
    missing = [s for s in REQUIRED_SECTIONS if s not in raw]
    if missing:
        raise ConfigError(f"Seções ausentes na configuração: {missing}")

    v = raw["validation"]
    for key in ("p_value_in_sample", "p_value_wf_1y", "p_value_wf_2y"):
        if not 0 < float(v.get(key, -1)) < 1:
            raise ConfigError(f"validation.{key} deve estar entre 0 e 1.")
    for key in ("permutations_in_sample", "permutations_walk_forward"):
        if int(v.get(key, 0)) < 1:
            raise ConfigError(f"validation.{key} deve ser >= 1.")

    for key, value in raw["costs"].items():
        if key.endswith("_bps") and float(value) < 0:
            raise ConfigError(f"costs.{key} não pode ser negativo.")

    r = raw["risk"]
    if float(r.get("max_leverage", 0)) <= 0:
        raise ConfigError("risk.max_leverage deve ser > 0.")
    for key in ("max_position_pct", "max_daily_loss_pct", "max_drawdown_kill_pct"):
        if not 0 < float(r.get(key, -1)) <= 1:
            raise ConfigError(f"risk.{key} deve estar em (0, 1].")


def load_config(path: str | Path | None = None, root: Path | None = None) -> LabConfig:
    """Carrega config/lab.toml, aplica config/local.toml e LAB_CONFIG (se existirem)."""
    root = root or project_root()
    base_path = resolve(path or "config/lab.toml", root)
    if not base_path.exists():
        raise ConfigError(f"Arquivo de configuração não encontrado: {base_path}")

    raw = _read_toml(base_path)
    sources = [base_path]
    candidates = [root / "config" / "local.toml"]
    env_path = os.environ.get("LAB_CONFIG")
    if env_path and resolve(env_path, root) != base_path:
        candidates.append(resolve(env_path, root))
    for extra in candidates:
        if extra.exists():
            raw = _deep_merge(raw, _read_toml(extra))
            sources.append(extra)

    validate(raw)
    # Importação tardia evita ciclo; a checagem de segurança roda SEMPRE ao carregar.
    from .safety import assert_execution_mode_allowed

    assert_execution_mode_allowed(raw["execution"].get("mode"))
    return LabConfig(raw=raw, root=root, sources=tuple(sources))
