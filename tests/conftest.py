import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def lab_root(tmp_path, monkeypatch):
    """Raiz de projeto isolada (config copiada, dados em pasta temporária)."""
    (tmp_path / "config").mkdir()
    shutil.copy(REPO_ROOT / "config" / "lab.toml", tmp_path / "config" / "lab.toml")
    (tmp_path / "pyproject.toml").write_text("")
    monkeypatch.setenv("LAB_ROOT", str(tmp_path))
    monkeypatch.delenv("LAB_CONFIG", raising=False)
    return tmp_path


@pytest.fixture(autouse=True)
def _no_real_ai(monkeypatch):
    """Nenhum teste pode abrir o Claude Code de verdade (custo real): a rotina diária só aceita o comando falso."""
    monkeypatch.setenv("LAB_FORBID_REAL_AI", "1")
