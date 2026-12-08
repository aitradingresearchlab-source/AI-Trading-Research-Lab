"""`lab program ...`: programa autônomo de pesquisa de 7 dias (pesquisa e simulação apenas)."""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

CRON_MARK = "# ai-trading-research-lab program"


def _prog():
    from .research.program import Program

    return Program()


def _print(o) -> None:
    print(json.dumps(o, indent=2, ensure_ascii=False, default=str))


def cmd_init(args) -> int:
    p = _prog()
    st = p.init(date.fromisoformat(args.start_date) if args.start_date else None, force=args.force)
    print(f"Programa inicializado em {p.dir}")
    for d in range(1, 8):
        print(f"  Dia {d}: noite de {p.scheduled_night(d)} às {p.s['start_time']} ({p.s['timezone']})")
    print(f"Protocolo sha256: {st['protocol_sha256']}")
    return 0


def cmd_status(args) -> int:
    p = _prog()
    s = p.status()
    if args.json:
        _print(s)
        return 0
    if not s["initialized"]:
        print("Programa não inicializado: lab program init")
        return 1
    print(f"Programa {p.dir.name} — início {s['start_date']} — agora {s['now_local']}")
    print(f"Próxima ação: {s['next_action']} (dia {s['next_day']}): {s['reason']}")
    print(f"STOP: {'sim' if s['stop_file'] else 'não'} | em execução: {'sim' if s['lock_alive'] else 'não'}"
          f" | IA: {s['ai_spent']['tokens']} tokens, US$ {s['ai_spent']['cost_usd']:.2f}")
    for k, d in s["days"].items():
        hy = ", ".join(f"#{v['id']} {v['status'] or '-'}" for v in d["hypotheses"].values()) or "—"
        print(f"  Dia {k} [{d['status']}, tentativas {d['attempts']}, {d['wall_min']} min] {d['family']} "
              f"(noite {d['night']}) passos: {len(d['steps_done'])}/11 hipóteses: {hy}")
    if s["last_event"]:
        print(f"Último evento: {s['last_event']['at']} {s['last_event']['event']}")
    if s["final_report"]:
        print(f"Relatório consolidado: {s['final_report']}")
    return 0


def cmd_run_due(args) -> int:
    r = _prog().run_due()
    _print(r)
    return 0


def cmd_run_day(args) -> int:
    p = _prog()
    if p.stop_path.exists():
        print("Arquivo STOP presente; rode `lab program resume` antes.")
        return 1
    _print(p.run_day(args.day))
    return 0


def cmd_stop(args) -> int:
    p = _prog()
    p.request_stop(args.reason)
    print(f"STOP gravado em {p.stop_path}. O passo/hipótese em andamento termina e o dia fica 'stopped'; "
          "nenhum dia novo começa até `lab program resume`.")
    return 0


def cmd_resume(args) -> int:
    p = _prog()
    p.resume()
    print("STOP removido. O próximo `run-due` (agendado) retoma o dia interrompido.")
    return 0


def cmd_report(args) -> int:
    from .research.program_report import write_day_report, write_final_report

    p = _prog()
    path = write_final_report(p) if args.final else write_day_report(p, args.day)
    print(path)
    return 0


def cmd_plan(args) -> int:
    p = _prog()
    p.mem.sync(p.conn)
    cands, dropped = p.candidates(args.day, p.as_of_ms())
    print(f"Dia {args.day}: {len(cands)} candidatos elegíveis (limite diário {p.s['max_hypotheses_per_day']}), "
          f"{len(dropped)} descartados. Nada foi registrado.")
    for c in cands:
        print(f"  {c['strategy']:20s} {c['series']:28s} {c['direction']:10s} grade {c['grid_size']}")
    if args.verbose:
        for d in dropped:
            print(f"  - {d['strategy']} {d['series']} {d['direction']}: {d['reason']}")
    return 0


def cmd_memory(args) -> int:
    p = _prog()
    r = p.mem.sync(p.conn)
    c = p.mem.consult()
    print(f"Memória: {p.mem.dir} ({r['hypotheses']} hipóteses, {c['n_knowledge']} descobertas, {c['n_errors']} erros)")
    print(f"sha256 {c['sha256']}")
    print((p.mem.dir / "MEMORY.md").read_text(encoding="utf-8"))
    return 0


def run_due_command() -> list[str]:
    return [sys.executable, "-m", "trading_lab", "program", "run-due"]


def schedule_entries(cfg, every_minutes: int = 15) -> dict:
    root = Path(cfg.root)
    cmd = run_due_command()
    log = root / "research" / "PROGRAM_7D" / "logs" / "scheduler.log"
    cron = (f"*/{every_minutes} * * * * cd {shlex.quote(str(root))} && mkdir -p {shlex.quote(str(log.parent))} && "
            f"{' '.join(shlex.quote(c) for c in cmd)} >> {shlex.quote(str(log))} 2>&1 {CRON_MARK}")
    args_xml = "\n".join(f"      <string>{c}</string>" for c in cmd)
    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
  <dict>
    <key>Label</key><string>lab.ai-trading-research.program</string>
    <key>WorkingDirectory</key><string>{root}</string>
    <key>ProgramArguments</key>
    <array>
{args_xml}
    </array>
    <key>StartInterval</key><integer>{every_minutes * 60}</integer>
    <key>StandardOutPath</key><string>{log}</string>
    <key>StandardErrorPath</key><string>{log}</string>
  </dict>
</plist>
"""
    win_cmd = subprocess.list2cmdline(["cmd", "/c", f"cd /d {root} && " + subprocess.list2cmdline(cmd)])
    schtasks = (f'schtasks /Create /TN "AI Trading Research Lab - programa 7 dias" /SC MINUTE /MO {every_minutes} '
                f'/TR "{win_cmd.replace(chr(34), chr(92) + chr(34))}" /F')
    return {"command": cmd, "cron": cron, "launchd_plist": plist, "schtasks": schtasks, "log": str(log)}


def _crontab_read() -> str:
    p = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else ""


def cmd_schedule(args) -> int:
    from .core.config import load_config

    e = schedule_entries(load_config(), args.every)
    if args.install or args.uninstall:
        try:
            lines = [x for x in _crontab_read().splitlines() if CRON_MARK not in x]
        except FileNotFoundError:
            print("crontab não existe nesta máquina. Use `lab program scheduler` (laço em primeiro plano), "
                  "launchd ou o Agendador de Tarefas (veja `lab program schedule`).")
            return 1
        if args.install:
            lines.append(e["cron"])
        subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", text=True, check=True)
        print(("Instalado no crontab: " + e["cron"]) if args.install else "Entrada do programa removida do crontab.")
        return 0
    print("# O verificador roda a cada %d min; ele decide sozinho (21:00 America/Sao_Paulo, um dia por noite,\n"
          "# retomada automática de falhas). Funciona com qualquer fuso da máquina.\n" % args.every)
    print("# cron (Linux/macOS): lab program schedule --install\n" + e["cron"] + "\n")
    print("# launchd (macOS): salve em ~/Library/LaunchAgents/lab.ai-trading-research.program.plist e rode\n"
          "#   launchctl load ~/Library/LaunchAgents/lab.ai-trading-research.program.plist\n" + e["launchd_plist"])
    print("# Agendador de Tarefas (Windows):\n" + e["schtasks"])
    return 0


def cmd_scheduler(args) -> int:
    """Laço em primeiro plano (alternativa ao cron): roda `run-due` em subprocesso a cada N segundos."""
    from .core.config import load_config

    cfg = load_config()
    print(f"Verificador do programa: a cada {args.interval} s. Ctrl+C para sair (não interrompe um dia em curso: "
          "use `lab program stop`).", flush=True)
    while True:
        p = subprocess.run(run_due_command(), cwd=str(cfg.root), capture_output=True, text=True)
        print(time.strftime("%Y-%m-%dT%H:%M:%S"), (p.stdout or "").strip()[-600:], (p.stderr or "").strip()[-600:],
              flush=True)
        try:
            out = json.loads(p.stdout) if p.stdout.strip().startswith("{") else {}
        except json.JSONDecodeError:
            out = {}
        if out.get("action") == "completed" and args.exit_when_done:
            return 0
        if args.once:
            return p.returncode
        time.sleep(args.interval)


def _safe(fn):
    def run(args):
        from .core.errors import LabError
        from .research.program import ProgramError

        try:
            return fn(args)
        except (ProgramError, LabError) as e:
            print(f"Erro: {e}", file=sys.stderr)
            return 1
    return run


def register(sub) -> None:
    pr = sub.add_parser("program", help="programa autônomo de pesquisa de 7 dias (só pesquisa e simulação)")
    ps = pr.add_subparsers(dest="program_cmd", required=True)
    i = ps.add_parser("init", help="cria o programa (manifesto, estado, memória)")
    i.add_argument("--start-date", help="noite do Dia 1 (AAAA-MM-DD, fuso do programa; padrão: hoje)")
    i.add_argument("--force", action="store_true", help="reinicializa o estado (o banco não é tocado)")
    i.set_defaults(func=_safe(cmd_init))
    s = ps.add_parser("status", help="estado dos 7 dias e próxima ação")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=_safe(cmd_status))
    ps.add_parser("run-due", help="executa o que estiver devido agora (chamado pelo agendador)").set_defaults(
        func=_safe(cmd_run_due))
    rd = ps.add_parser("run-day", help="executa/retoma um dia manualmente, fora do horário")
    rd.add_argument("day", type=int, choices=range(1, 8))
    rd.set_defaults(func=_safe(cmd_run_day))
    st = ps.add_parser("stop", help="pede parada (arquivo STOP)")
    st.add_argument("--reason", default="pedido manual")
    st.set_defaults(func=_safe(cmd_stop))
    ps.add_parser("resume", help="remove o STOP e libera a retomada").set_defaults(func=_safe(cmd_resume))
    rp = ps.add_parser("report", help="regera o relatório de um dia ou o consolidado")
    rp.add_argument("day", type=int, nargs="?", default=1)
    rp.add_argument("--final", action="store_true")
    rp.set_defaults(func=_safe(cmd_report))
    pl = ps.add_parser("plan", help="mostra os candidatos de um dia sem registrar nada")
    pl.add_argument("day", type=int, choices=range(1, 8))
    pl.add_argument("--verbose", action="store_true")
    pl.set_defaults(func=_safe(cmd_plan))
    ps.add_parser("memory", help="sincroniza e mostra a memória de pesquisa").set_defaults(func=_safe(cmd_memory))
    sc = ps.add_parser("schedule", help="mostra/instala o agendamento (cron/launchd/schtasks)")
    g = sc.add_mutually_exclusive_group()
    g.add_argument("--install", action="store_true")
    g.add_argument("--uninstall", action="store_true")
    sc.add_argument("--every", type=int, default=15, help="minutos entre verificações (padrão 15)")
    sc.set_defaults(func=_safe(cmd_schedule))
    lo = ps.add_parser("scheduler", help="laço em primeiro plano que chama run-due periodicamente")
    lo.add_argument("--interval", type=int, default=300)
    lo.add_argument("--once", action="store_true")
    lo.add_argument("--exit-when-done", action="store_true")
    lo.set_defaults(func=_safe(cmd_scheduler))
