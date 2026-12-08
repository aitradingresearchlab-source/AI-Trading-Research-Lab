"""Resolução de caminhos do projeto, independente do diretório atual."""

from __future__ import annotations

import os
from pathlib import Path


def project_root() -> Path:
    """Raiz do projeto (pasta que contém pyproject.toml).

    Pode ser forçada pela variável de ambiente LAB_ROOT (útil em testes).
    """
    env = os.environ.get("LAB_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").exists():
            return parent
    return Path.cwd().resolve()


def resolve(path: str | Path, root: Path | None = None) -> Path:
    """Converte caminho relativo (à raiz do projeto) em absoluto."""
    p = Path(path)
    return p if p.is_absolute() else (root or project_root()) / p
