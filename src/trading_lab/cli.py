"""Linha de comando do laboratório.

    lab doctor            verifica ambiente, dependências, configuração e segurança
    lab doctor --network  também testa acesso às APIs públicas (Binance, Hyperliquid)
    lab init              cria pastas de dados e o banco SQLite
    lab status            mostra o estado atual (contagens reais do banco)
    lab version
    lab data download|update|list|inspect|validate|report   (Fase 1)
    lab registry refresh|list                             (Fase 1)
    lab strategies list                                   (Fase 2)
    lab backtest run|list|show|report|verify              (Fase 2)
    lab daily run|status|list|pause|stop|resume|schedule  (Fase 6, rotina diária)
"""

from __future__ import annotations

import argparse
import importlib
import json
import platform
import sys

from . import __version__
from .core.config import load_config
from .core.errors import LabError
from .storage.db import init_db

CORE_PACKAGES = ["numpy", "pandas", "scipy", "pyarrow", "requests", "plotly", "streamlit"]
OPTIONAL_PACKAGES = ["vectorbt", "mcp", "pytest"]


def _check_import(name: str) -> tuple[bool, str]:
    try:
        mod = importlib.import_module(name)
        return True, getattr(mod, "__version__", "?")
    except Exception as exc:  # noqa: BLE001 - relatar qualquer falha de importação
        return False, type(exc).__name__


def _check_network(cfg) -> list[tuple[str, bool, str]]:
    import requests

    d = cfg.data
    timeout = float(d.get("request_timeout_s", 20))
    checks = [
        ("Binance spot REST", "GET", f"{d['binance_spot_rest']}/api/v3/ping", None),
        ("Binance futures REST", "GET", f"{d['binance_futures_rest']}/fapi/v1/ping", None),
        ("Binance bulk (data.binance.vision)", "GET", f"{d['binance_bulk']}/?prefix=data/spot/", None),
        ("Hyperliquid info", "POST", d["hyperliquid_info"], {"type": "meta"}),
    ]
    results = []
    for label, method, url, body in checks:
        try:
            resp = requests.request(method, url, json=body, timeout=timeout)
            results.append((label, resp.ok, f"HTTP {resp.status_code}"))
        except requests.RequestException as exc:
            results.append((label, False, type(exc).__name__))
    return results


def cmd_doctor(args) -> int:
    ok_all = True
    print(f"AI Trading Research Lab v{__version__}")
    py_ok = sys.version_info >= (3, 11)
    ok_all &= py_ok
    print(f"[{'OK' if py_ok else 'ERRO'}] Python {platform.python_version()} (mínimo 3.11)")

    for name in CORE_PACKAGES:
        ok, info = _check_import(name)
        ok_all &= ok
        print(f"[{'OK' if ok else 'ERRO'}] {name} {info}")
    for name in OPTIONAL_PACKAGES:
        ok, info = _check_import(name)
        print(f"[{'OK' if ok else 'opcional'}] {name} {info if ok else 'não instalado'}")

    try:
        cfg = load_config()
        print(f"[OK] Configuração: {', '.join(str(s) for s in cfg.sources)}")
        print(f"[OK] Modo de execução: {cfg.execution['mode']} (operações reais desativadas)")
    except LabError as exc:
        print(f"[ERRO] Configuração: {exc}")
        return 1

    db = cfg.database_path
    print(f"[{'OK' if db.exists() else 'AVISO'}] Banco: {db}"
          + ("" if db.exists() else "  -> rode `lab init`"))

    net_failed = []
    if args.network:
        for label, ok, info in _check_network(cfg):
            print(f"[{'OK' if ok else 'FALHOU'}] {label}: {info}")
            if not ok:
                net_failed.append(label)

    if not ok_all:
        print("\nResultado: há itens com ERRO acima.")
        return 1
    if net_failed:
        print(f"\nResultado: ambiente instalado, mas com falhas de rede ({', '.join(net_failed)}).")
        return 2
    print("\nResultado: ambiente pronto.")
    return 0


def cmd_init(args) -> int:
    cfg = load_config()
    for sub in ("raw", "parquet", "registry", "reports"):
        (cfg.data_dir / sub).mkdir(parents=True, exist_ok=True)
    version = init_db(cfg.database_path)
    print(f"Banco pronto em {cfg.database_path} (esquema v{version}).")
    return 0


def cmd_status(args) -> int:
    from .status import lab_status

    print(json.dumps(lab_status(load_config()), indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lab", description="AI Trading Research Lab")
    sub = p.add_subparsers(dest="command", required=True)
    d = sub.add_parser("doctor", help="verifica o ambiente")
    d.add_argument("--network", action="store_true", help="testa acesso às APIs públicas")
    d.set_defaults(func=cmd_doctor)
    sub.add_parser("init", help="cria pastas e banco").set_defaults(func=cmd_init)
    sub.add_parser("status", help="estado atual").set_defaults(func=cmd_status)
    from .cli_backtest import register as register_backtest
    from .cli_data import register

    register(sub)
    register_backtest(sub)
    from .cli_validate import register as register_validate

    register_validate(sub)
    from .cli_daily import register as register_daily

    register_daily(sub)
    from .cli_paper import register as register_paper

    register_paper(sub)
    from .cli_program import register as register_program

    register_program(sub)
    from .cli_desk import register as register_desk

    register_desk(sub)
    sub.add_parser("version", help="versão").set_defaults(func=lambda a: print(__version__) or 0)
    return p


def main(argv: list[str] | None = None) -> int:
    from .core.logging_setup import setup_logging

    setup_logging("WARNING")
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except LabError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # python -m trading_lab.cli
    raise SystemExit(main())
