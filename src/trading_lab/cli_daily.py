"""Subcomandos `lab daily ...`: rotina diária de pesquisa autônoma (docs/DAILY_RESEARCH.md).

    lab daily run [--mode padrao] [--max-cost-usd 3 ...] [--detach] [--scheduled]
    lab daily status | list | show <id> | events <id>
    lab daily pause <id> | stop <id> | resume <id> [--detach]
    lab daily report <id>
    lab daily schedule [--time 02:30] [--mode economico] [--install | --uninstall]
    lab daily scheduler            laço simples que executa no horário configurado (alternativa ao cron)
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from .core.config import load_config

CRON_MARK = "# ai-trading-research-lab daily"


def _open(cfg):
    from .research.daily import _open as op

    return op(cfg)


def _overrides(args) -> dict:
    keys = ("max_hypotheses", "max_backtests", "max_sweeps", "max_sweep_combos", "max_validations", "max_tokens",
            "max_cost_usd", "max_minutes", "max_cpu_minutes", "validation_workers")
    ov = {k: getattr(args, k) for k in keys if getattr(args, k, None) is not None}
    for k in ("assets", "timeframes", "venues", "markets"):
        if getattr(args, k, None):
            ov[k] = [x.strip() for x in getattr(args, k).split(",") if x.strip()]
    return ov


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _brief(r: dict) -> dict:
    return {k: r.get(k) for k in ("id", "run_date", "mode", "status", "stage", "control", "started_by", "started_at",
                                  "finished_at", "stop_reason", "cycle_id", "cpu_seconds", "ai_cost_usd",
                                  "resumed_from", "report_path")}


def cmd_run(args) -> int:
    from .research import daily as D

    cfg = load_config()
    try:
        out = D.start(cfg, mode=args.mode, actor=args.actor, overrides=_overrides(args), detached=args.detach,
                      scheduled=args.scheduled)
    except D.DailyError as e:
        if args.scheduled and "ignorada" in str(e):
            print(str(e))
            return 0
        raise
    _print(out if args.detach else _brief(out))
    return 0


def cmd_execute(args) -> int:
    from .research import daily as D

    cfg = load_config()
    runner = D.DailyRunner(cfg, args.id)
    _print(_brief(runner.execute()))
    return 0


def cmd_status(args) -> int:
    from .research import daily as D

    conn = _open(load_config())
    cur = D.active_run(conn)
    last = D.list_runs(conn, 1)
    _print({"active": _brief(cur) if cur else None, "last": _brief(last[0]) if last else None})
    return 0


def cmd_list(args) -> int:
    from .research import daily as D

    for r in D.list_runs(_open(load_config()), args.limit):
        print(f"#{r['id']:<4} {r['run_date']} {r['mode']:<11} {r['status']:<11} {r.get('stage') or '-':<11} "
              f"ciclo={r.get('cycle_id') or '-'} {r.get('stop_reason') or ''}")
    return 0


def cmd_show(args) -> int:
    from .research import daily as D

    conn = _open(load_config())
    _print({"run": D.get_run(conn, args.id), "events": D.events(conn, args.id)})
    return 0


def cmd_control(args) -> int:
    from .research import daily as D

    _print(_brief(D.request_control(_open(load_config()), args.id, args.action, args.actor)))
    return 0


def cmd_resume(args) -> int:
    from .research import daily as D

    out = D.resume(load_config(), args.id, actor=args.actor, detached=args.detach)
    _print(out if args.detach else _brief(out))
    return 0


def cmd_report(args) -> int:
    from .research.daily_report import write_daily_report

    cfg = load_config()
    rep = write_daily_report(cfg, _open(cfg), args.id, actor=args.actor)
    _print({k: rep[k] for k in ("path", "sha256", "paths")})
    return 0


# ---------------------------------------------------------------- agendamento local
def schedule_command(cfg, mode: str | None) -> list[str]:
    cmd = [sys.executable, "-m", "trading_lab", "daily", "run", "--scheduled", "--actor", "system:schedule"]
    if mode:
        cmd += ["--mode", mode]
    return cmd


def schedule_entries(cfg, time_hhmm: str, mode: str | None) -> dict:
    """Texto pronto para cron (Linux), launchd (macOS) e Agendador de Tarefas (Windows). Não instala nada."""
    hh, mm = (int(x) for x in time_hhmm.split(":"))
    if not (0 <= hh < 24 and 0 <= mm < 60):
        raise ValueError("horário inválido; use HH:MM")
    root = Path(cfg.root)
    cmd = schedule_command(cfg, mode)
    log = root / "data" / "logs" / "daily" / "scheduled.log"
    cron = (f"{mm} {hh} * * * cd {shlex.quote(str(root))} && {' '.join(shlex.quote(c) for c in cmd)} "
            f">> {shlex.quote(str(log))} 2>&1 {CRON_MARK}")
    args_xml = "\n".join(f"      <string>{c}</string>" for c in cmd)
    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
  <dict>
    <key>Label</key><string>lab.ai-trading-research.daily</string>
    <key>WorkingDirectory</key><string>{root}</string>
    <key>ProgramArguments</key>
    <array>
{args_xml}
    </array>
    <key>StartCalendarInterval</key>
    <dict><key>Hour</key><integer>{hh}</integer><key>Minute</key><integer>{mm}</integer></dict>
    <key>StandardOutPath</key><string>{log}</string>
    <key>StandardErrorPath</key><string>{log}</string>
  </dict>
</plist>
"""
    win_cmd = subprocess.list2cmdline(["cmd", "/c", f"cd /d {root} && " + subprocess.list2cmdline(cmd)])
    schtasks = (f'schtasks /Create /TN "AI Trading Research Lab - diaria" /SC DAILY /ST {hh:02d}:{mm:02d} '
                f'/TR "{win_cmd.replace(chr(34), chr(92) + chr(34))}" /F')
    return {"time": f"{hh:02d}:{mm:02d}", "command": cmd, "cron": cron, "launchd_plist": plist, "schtasks": schtasks}


def _crontab_read() -> str:
    p = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else ""


def cmd_schedule(args) -> int:
    cfg = load_config()
    t = args.time or cfg.raw.get("daily", {}).get("schedule_time", "02:30")
    e = schedule_entries(cfg, t, args.mode)
    (Path(cfg.root) / "data" / "logs" / "daily").mkdir(parents=True, exist_ok=True)
    if args.install or args.uninstall:
        if os.name != "posix":
            print("Instalação automática só com cron (Linux/macOS). No Windows, rode o comando schtasks abaixo.")
            print(e["schtasks"])
            return 1
        lines = [x for x in _crontab_read().splitlines() if CRON_MARK not in x]
        if args.install:
            lines.append(e["cron"])
        subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", text=True, check=True)
        print(("Instalado no crontab: " + e["cron"]) if args.install else "Entrada removida do crontab.")
        return 0
    print("# cron (Linux/macOS): crontab -e e cole a linha abaixo, ou use --install\n" + e["cron"] + "\n")
    print("# launchd (macOS): salve em ~/Library/LaunchAgents/lab.ai-trading-research.daily.plist e rode\n"
          "#   launchctl load ~/Library/LaunchAgents/lab.ai-trading-research.daily.plist\n" + e["launchd_plist"])
    print("# Agendador de Tarefas (Windows, PowerShell ou cmd):\n" + e["schtasks"])
    return 0


def next_run_at(now: datetime, hhmm: str) -> datetime:
    hh, mm = (int(x) for x in hhmm.split(":"))
    t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return t if t > now else t + timedelta(days=1)


def cmd_scheduler(args) -> int:
    """Laço em primeiro plano: dorme até o horário, executa (uma por dia) e repete. Ctrl+C encerra."""
    cfg = load_config()
    hhmm = args.time or cfg.raw.get("daily", {}).get("schedule_time", "02:30")
    while True:
        nxt = next_run_at(datetime.now(), hhmm)
        print(f"Próxima execução: {nxt.isoformat(timespec='minutes')} (horário local)", flush=True)
        while datetime.now() < nxt:
            time.sleep(min(60.0, max(1.0, (nxt - datetime.now()).total_seconds())))
        rc = subprocess.run(schedule_command(cfg, args.mode), cwd=str(cfg.root)).returncode
        print(f"Execução terminou com código {rc}.", flush=True)
        if args.once:
            return rc


def register(sub: argparse._SubParsersAction) -> None:
    from .research.daily import MODES

    p = sub.add_parser("daily", help="rotina diária de pesquisa autônoma").add_subparsers(dest="daily_cmd", required=True)
    r = p.add_parser("run", help="executa a rotina agora (padrão: em primeiro plano)")
    r.add_argument("--mode", choices=MODES)
    for k, tp in (("max_hypotheses", int), ("max_backtests", int), ("max_sweeps", int), ("max_sweep_combos", int),
                  ("max_validations", int), ("max_tokens", int), ("max_cost_usd", float), ("max_minutes", int),
                  ("max_cpu_minutes", int), ("validation_workers", int)):
        r.add_argument("--" + k.replace("_", "-"), dest=k, type=tp, help="só pode reduzir o valor do modo")
    for k in ("assets", "timeframes", "venues", "markets"):
        r.add_argument("--" + k, help="subconjunto do universo de [daily], separado por vírgulas")
    r.add_argument("--detach", action="store_true", help="executa em processo separado e retorna")
    r.add_argument("--scheduled", action="store_true", help="execução agendada: ignora se já houve execução hoje")
    r.add_argument("--actor", default="human:cli")
    r.set_defaults(func=cmd_run)
    x = p.add_parser("execute", help=argparse.SUPPRESS)   # usado pelo processo separado
    x.add_argument("id", type=int)
    x.set_defaults(func=cmd_execute)
    p.add_parser("status", help="execução em andamento e a última").set_defaults(func=cmd_status)
    ls = p.add_parser("list", help="execuções")
    ls.add_argument("--limit", type=int, default=20)
    ls.set_defaults(func=cmd_list)
    sh = p.add_parser("show", help="execução e eventos")
    sh.add_argument("id", type=int)
    sh.set_defaults(func=cmd_show)
    for action, h in (("pause", "pausa (pode ser retomada)"), ("stop", "interrompe")):
        c = p.add_parser(action, help=h)
        c.add_argument("id", type=int)
        c.add_argument("--actor", default="human:cli")
        c.set_defaults(func=cmd_control, action=action)
    rs = p.add_parser("resume", help="retoma execução pausada, interrompida ou com falha")
    rs.add_argument("id", type=int)
    rs.add_argument("--detach", action="store_true")
    rs.add_argument("--actor", default="human:cli")
    rs.set_defaults(func=cmd_resume)
    rp = p.add_parser("report", help="(re)gera o relatório diário de uma execução")
    rp.add_argument("id", type=int)
    rp.add_argument("--actor", default="human:cli")
    rp.set_defaults(func=cmd_report)
    sc = p.add_parser("schedule", help="agendamento local (cron/launchd/schtasks)")
    sc.add_argument("--time", help="HH:MM local (padrão: [daily].schedule_time)")
    sc.add_argument("--mode", choices=MODES)
    g = sc.add_mutually_exclusive_group()
    g.add_argument("--install", action="store_true", help="instala no crontab do usuário")
    g.add_argument("--uninstall", action="store_true", help="remove do crontab")
    sc.set_defaults(func=cmd_schedule)
    sr = p.add_parser("scheduler", help="laço de agendamento em primeiro plano (alternativa ao cron)")
    sr.add_argument("--time")
    sr.add_argument("--mode", choices=MODES)
    sr.add_argument("--once", action="store_true", help="executa uma vez no próximo horário e sai")
    sr.set_defaults(func=cmd_scheduler)
