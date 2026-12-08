"""Ajusta, NESTA cópia local no Windows, os arquivos que o Claude Code lê para chamar o laboratório.

* `.mcp.json`: o servidor MCP `trading-lab` passa a usar `.venv/Scripts/python.exe` (no Linux/macOS é
  `.venv/bin/python`).
* `.claude/settings.json`: os hooks (`lab_guard.py`: guarda de arquivos protegidos e contabilidade de tokens/custo)
  passam a usar o Python do ambiente virtual em vez de `python3`, que no Windows costuma não existir ou abrir a
  Microsoft Store.

Idempotente. Rodado por setup_windows.bat. Não muda critérios, dados ou resultados.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIN_PY = ".venv/Scripts/python.exe"


def main() -> int:
    mcp = ROOT / ".mcp.json"
    d = json.loads(mcp.read_text(encoding="utf-8"))
    d["mcpServers"]["trading-lab"]["command"] = WIN_PY
    mcp.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    st = ROOT / ".claude" / "settings.json"
    s = json.loads(st.read_text(encoding="utf-8"))
    n = 0
    for groups in s.get("hooks", {}).values():
        for g in groups:
            for h in g.get("hooks", []):
                cmd = h.get("command", "")
                if "lab_guard.py" in cmd and not cmd.startswith(f'"$CLAUDE_PROJECT_DIR/{WIN_PY}"'):
                    arg = cmd.split("lab_guard.py", 1)[1].strip().strip('"').strip()
                    h["command"] = (f'"$CLAUDE_PROJECT_DIR/{WIN_PY}" "$CLAUDE_PROJECT_DIR/.claude/hooks/lab_guard.py" '
                                    f"{arg}")
                    n += 1
    st.write_text(json.dumps(s, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f".mcp.json -> {WIN_PY}; hooks ajustados: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
