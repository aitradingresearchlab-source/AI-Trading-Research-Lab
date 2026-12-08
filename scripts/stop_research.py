"""Interrompe as pesquisas em andamento (Windows, macOS e Linux).

* Programa de 7 dias: grava research/PROGRAM_7D/STOP (o passo em curso termina; nada novo começa).
* Rotina diária com IA (`lab daily`): pede parada de toda execução 'running' (o vigia encerra o Claude Code).
* Com --forcar: encerra também o laço `lab program scheduler` e seus subprocessos (o dia fica 'failed' e é
  retomado do último checkpoint depois de `lab program resume`).

Não toca em dados, resultados ou critérios. Uso: python scripts/stop_research.py [--forcar]
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trading_lab.core.config import load_config  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--forcar", action="store_true", help="encerra também o laço do agendador em execução")
    a = ap.parse_args()
    cfg = load_config()

    from trading_lab.research.program import Program

    p = Program(cfg)
    if p.initialized:
        p.request_stop("scripts/stop_research.py")
        print(f"Programa de 7 dias: STOP gravado em {p.stop_path}")
    else:
        print("Programa de 7 dias: não inicializado (nada a parar).")

    from trading_lab.research import daily as D

    conn = D._open(cfg)
    D.refresh_runs(conn)
    ids = [r[0] for r in conn.execute("SELECT id FROM daily_runs WHERE status='running'")]
    for rid in ids:
        D.request_control(conn, rid, "stop", "human:stop_research")
        print(f"Rotina diária: parada pedida para a execução #{rid}")
    if not ids:
        print("Rotina diária: nenhuma execução em andamento.")

    if a.forcar:
        import psutil

        me = psutil.Process().pid
        n = 0
        for proc in psutil.process_iter(["pid", "cmdline"]):
            args = proc.info.get("cmdline") or []
            is_lab = any(x == "trading_lab" or Path(x).stem.lower() == "lab" for x in args)
            if proc.info["pid"] != me and is_lab and "program" in args and {"scheduler", "run-due"} & set(args):
                for ch in proc.children(recursive=True):
                    with contextlib.suppress(psutil.Error):
                        ch.kill()
                with contextlib.suppress(psutil.Error):
                    proc.kill()
                n += 1
        print(f"Processos do agendador encerrados: {n}")
    print("Para retomar: lab program resume (e iniciar_pesquisa.bat no Windows).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
