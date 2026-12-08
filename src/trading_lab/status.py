"""Resumo do estado do laboratório (usado pela CLI, pelo dashboard e pelo MCP).

Só reporta o que existe de fato no disco/banco. Nunca preenche lacunas.
"""

from __future__ import annotations

from typing import Any

from . import __version__
from .core.config import LabConfig
from .core.safety import ALLOWED_EXECUTION_MODES, LIVE_TRADING_ENABLED
from .storage.db import connect, table_counts, verify_audit_chain


def lab_status(cfg: LabConfig) -> dict[str, Any]:
    db_path = cfg.database_path
    out: dict[str, Any] = {
        "version": __version__,
        "execution_mode": cfg.execution.get("mode"),
        "allowed_modes": sorted(ALLOWED_EXECUTION_MODES),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "database": str(db_path),
        "database_exists": db_path.exists(),
        "parquet_files": len(list((cfg.data_dir / "parquet").rglob("*.parquet")))
        if (cfg.data_dir / "parquet").exists() else 0,
    }
    if db_path.exists():
        conn = connect(db_path)
        try:
            out["counts"] = table_counts(conn)
            ok, bad_id = verify_audit_chain(conn)
            out["audit_chain_ok"] = ok
            out["audit_chain_first_bad_id"] = bad_id
        finally:
            conn.close()
    return out
