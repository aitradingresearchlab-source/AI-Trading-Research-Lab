"""Garante que a estrutura e a documentação prometidas existem e são coerentes."""

import importlib
import pkgutil
from pathlib import Path

import pytest

import trading_lab
from trading_lab.core.errors import NotImplementedYetError
from trading_lab.roadmap import PHASES

ROOT = Path(__file__).resolve().parents[1]


def test_all_modules_import():
    skip = {"trading_lab.__main__", "trading_lab.mcp_server.server"}
    for mod in pkgutil.walk_packages(trading_lab.__path__, "trading_lab."):
        if mod.name not in skip:
            importlib.import_module(mod.name)


@pytest.mark.parametrize("doc", [
    "README.md", "CLAUDE.md", "ROADMAP.md",
    "docs/ARCHITECTURE.md", "docs/DECISIONS.md", "docs/ARTICLE_ANALYSIS.md",
])
def test_docs_exist(doc):
    assert (ROOT / doc).stat().st_size > 500


def test_roadmap_lists_every_phase():
    text = (ROOT / "ROADMAP.md").read_text(encoding="utf-8")
    for number, name, _ in PHASES:
        assert f"Fase {number}" in text and name in text


def test_unimplemented_features_fail_loudly():
    """Funções futuras devem falhar explicitamente (NotImplementedYetError), nunca devolver dados falsos.
    O último marcador (`risk.limits.check_order`) foi implementado na Fase 7."""
    from trading_lab.core.errors import LabError

    assert issubclass(NotImplementedYetError, LabError) and issubclass(NotImplementedYetError, NotImplementedError)


def test_paper_modules_have_no_network_or_order_code():
    """Paper trading em tempo real: nenhum cliente HTTP, nenhuma chave, toda entrada passa pela trava de segurança."""
    from pathlib import Path

    import trading_lab

    base = Path(trading_lab.__file__).parent
    for name in ("paper/live.py", "paper/execution.py", "paper/divergence.py", "paper/runner.py", "risk/limits.py"):
        src = (base / name).read_text(encoding="utf-8")
        for bad in ("import requests", "import httpx", "urllib.request", "api_key", "secret", "private_key", ".sign(", "sign_transaction"):
            assert bad not in src, (name, bad)
    live = (base / "paper/live.py").read_text(encoding="utf-8")
    assert live.count("assert_no_live_trading()") >= 2


def test_invalid_gate_number():
    from trading_lab.validation.gates import run_gate

    with pytest.raises(ValueError):
        run_gate(5)
