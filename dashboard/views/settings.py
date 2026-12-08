"""SYSTEM SETTINGS: APIs e fontes de dados, limites de processamento, orçamento de pesquisa, custos,
parâmetros de validação, risco, banco e auditoria. Gravação em config/local.toml (validada e auditada)."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

import lab_ui as ui
from trading_lab.core.errors import LabError
from trading_lab.ui import settings as S
from trading_lab.ui import theme

ui.header("System Settings", "Configuração do laboratório sem editar código · gravada em config/local.toml")
cfg = ui.cfg()
conn = ui.CONN
cur = S.current_values(cfg)
over = S.overridden(cfg)
st.caption("Fontes carregadas: " + " → ".join(str(p.relative_to(cfg.root)) if p.is_relative_to(cfg.root) else str(p)
                                              for p in cfg.sources)
           + f" · {len(over)} valor(es) sobrescrito(s) localmente")


def form(section_key: str, fields: list[S.Field], *, confirm: str | None = None, intro: str | None = None) -> None:
    with st.form(f"st_form_{section_key}"):
        if intro:
            st.caption(intro)
        values = {}
        cols = st.columns(2)
        for i, f in enumerate(fields):
            col = cols[i % 2]
            v = cur.get(f.path)
            lab = f.label + (" ●" if f.path in over else "")
            help_ = (f.help + " " if f.help else "") + f"Chave: [{f.section}] {f.key}" + \
                (" · sobrescrito em local.toml" if f.path in over else "")
            k = f"st_{f.path}"
            if f.kind == "bool":
                values[f.path] = col.toggle(lab, value=bool(v), help=help_, key=k)
            elif f.kind == "int":
                values[f.path] = col.number_input(lab, value=int(v), step=1, help=help_, key=k,
                                                  min_value=int(f.lo) if f.lo is not None else None,
                                                  max_value=int(f.hi) if f.hi is not None else None)
            elif f.kind == "float":
                values[f.path] = col.number_input(lab, value=float(v), help=help_, key=k, format="%.4f",
                                                  min_value=float(f.lo) if f.lo is not None else None,
                                                  max_value=float(f.hi) if f.hi is not None else None)
            elif f.kind == "choice":
                opts = list(f.choices)
                values[f.path] = col.selectbox(lab, opts, index=opts.index(v) if v in opts else 0, help=help_, key=k)
            elif f.kind == "multichoice":
                values[f.path] = col.multiselect(lab, list(f.choices), default=[x for x in (v or []) if x in f.choices],
                                                 help=help_, key=k)
            elif f.kind == "list":
                values[f.path] = col.text_input(lab, value=", ".join(v or []), help=help_, key=k)
            else:
                values[f.path] = col.text_input(lab, value="" if v is None else str(v), help=help_, key=k)
        ok = st.checkbox(confirm, key=f"st_confirm_{section_key}") if confirm else True
        b1, b2 = st.columns([1, 5])
        saved = b1.form_submit_button("Salvar", type="primary", icon=":material/save:")
    if saved:
        if not ok:
            st.error("Marque a confirmação para salvar.")
            return
        try:
            changes = {}
            for p, val in values.items():
                c = S.coerce(S.FIELDS[p], val)
                if c != cur.get(p):
                    changes[p] = c
            if not changes:
                st.info("Nenhuma alteração.")
                return
            diff = S.save(cfg, changes, conn=conn)
            st.cache_data.clear()
            ui.flash("success", "Configuração salva em config/local.toml: " + "; ".join(
                f"{k}: {a} → {b}" for k, (a, b) in diff.items()))
            st.rerun()
        except LabError as exc:
            st.error(f"Não salvo: {exc}")


def by(*sections: str) -> list[S.Field]:
    return [f for f in S.EDITABLE if f.section in sections]


tabs = st.tabs(["APIs e fontes de dados", "Processamento", "Orçamento de pesquisa", "Custos", "Validação",
                "Risco e execução", "Banco e auditoria", "Arquivo local"])

with tabs[0]:
    st.markdown("###### Fontes públicas (sem chave)")
    ui.note("O laboratório usa apenas endpoints públicos de dados de mercado. Não há chaves de API, segredos ou "
            "endpoints autenticados de corretoras: nenhuma credencial é pedida nem armazenada.")
    api_fields = [f for f in by("data") if f.key in ("binance_bulk", "binance_spot_rest", "binance_futures_rest",
                                                    "hyperliquid_info", "request_timeout_s", "max_retries")]
    form("apis", api_fields + by("data.rate_limits"))
    if st.button("Testar conectividade das APIs", icon=":material/network_check:", key="st_net"):
        from trading_lab.cli import _check_network

        with st.spinner("Consultando endpoints públicos…"):
            res = _check_network(cfg)
        ui.table(pd.DataFrame([{"API": a, "OK": ok, "Resposta": info} for a, ok, info in res]), key="st_net_t")
    st.markdown("###### Universo de dados")
    form("data", [f for f in by("data") if f.key in ("assets", "timeframes", "history_start", "keep_raw")],
         intro="Usado por `lab data download/update` e pela tarefa Atualizar dados de mercado.")

with tabs[1]:
    form("proc", by("lab") + [S.FIELDS["research.max_concurrent_jobs"]],
         intro="workers = processos para permutações (não muda resultados: sementes por permutação). "
               "Tarefas simultâneas limita validações/downloads em segundo plano.")

with tabs[2]:
    form("budget", [S.FIELDS["research.max_hypotheses_per_day"]],
         intro="Orçamento de pesquisa: limite diário de hipóteses registradas (dashboard e servidor MCP). Cada "
               "registro aumenta a família da correção para múltiplos testes; um orçamento menor protege contra "
               "data snooping.")
    if conn is not None:
        from trading_lab.jobs import hypotheses_today, research_limits

        lim = research_limits(cfg)
        st.metric("Registros hoje (UTC)", f"{hypotheses_today(conn)} / {lim['max_hypotheses_per_day']}")
    st.markdown("###### Sistema multiagente (ciclos de pesquisa)")
    form("agents", [S.FIELDS["research.job_timeout_minutes"]] + by("agents"),
         intro="Limites congelados no início de cada ciclo (tempo, hipóteses, backtests, varreduras, validações, "
               "tokens e custo de API). Durante um ciclo em andamento, estas seções e as de validação, custos, "
               "risco e paper ficam bloqueadas. Preços por modelo: [agents.pricing] em config/lab.toml.")
    st.markdown("###### Rotina diária de pesquisa")
    form("daily", by("daily"),
         intro="Universo, horário e atualização de dados da rotina diária (página Rotina diária). O executável do "
               "Claude Code ([daily].ai_command) só pode ser mudado em config/lab.toml.")
    for m, label in (("economico", "Modo econômico"), ("padrao", "Modo padrão"), ("aprofundado", "Modo aprofundado")):
        with st.expander(label):
            form(f"daily_{m}", by(f"daily.modes.{m}"),
                 intro="Valores acima dos tetos de [agents] são cortados no início da execução (o corte aparece "
                       "no relatório). Nenhum destes campos altera os critérios de validação.")

with tabs[3]:
    form("costs", by("costs"), intro="Custos padrão aplicados a novos backtests e a hipóteses registradas depois da "
                                     "mudança. Revise com a tabela de taxas vigente de cada corretora.")

with tabs[4]:
    st.warning("Os critérios abaixo são o protocolo VIGENTE. Mudanças valem só para hipóteses registradas depois: "
               "cada hipótese é julgada pelo protocolo congelado no seu registro. Os mínimos obrigatórios (1.000 "
               "permutações in-sample, 200 no walk-forward, 4 anos) não podem ser reduzidos.")
    form("validation", by("validation"),
         confirm="Confirmo que esta mudança não visa fazer uma hipótese específica passar e que será documentada "
                 "(ADR).")

with tabs[5]:
    form("risk", by("risk", "execution"),
         intro="Limites do paper trading/gerenciador de risco e modo de execução. 'live' não é uma opção: ordens "
               "reais são bloqueadas no código.")
    st.markdown("###### Paper trading em tempo real")
    form("paper", by("paper", "paper.execution", "paper.limits", "paper.runner"),
         intro="Modelo de execução conservador, limites e kill switch das sessões de paper trading (capital "
               "virtual). Cada sessão congela os valores do momento em que foi aberta. Quem pode ir para o paper "
               "([paper].eligible_statuses) não é editável aqui.")

with tabs[6]:
    from trading_lab.storage.db import SCHEMA_VERSION, init_db, table_counts, verify_audit_chain

    if conn is None:
        ui.empty("Banco não criado", "Crie o banco SQLite e as pastas de dados para começar.", "lab init")
        if st.button("Inicializar banco (lab init)", type="primary", key="st_init"):
            for sub in ("raw", "parquet", "registry", "reports"):
                (cfg.data_dir / sub).mkdir(parents=True, exist_ok=True)
            v = init_db(cfg.database_path)
            ui.flash("success", f"Banco criado em {cfg.database_path} (esquema v{v}).")
            st.rerun()
    else:
        ver = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        ok, bad = verify_audit_chain(conn)
        ui.kpis([("Esquema", f"v{ver}", f"código v{SCHEMA_VERSION}"),
                 ("Cadeia de auditoria", "íntegra" if ok else f"inconsistente (#{bad})", "hash encadeado"),
                 ("Entradas de auditoria", theme.fnum(conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0], "int"),
                  None),
                 ("Banco", cfg.database_path.name, str(cfg.database_path.parent))])
        tc = table_counts(conn)
        ui.table(pd.DataFrame([{"Tabela": k, "Linhas": v} for k, v in tc.items()]), key="st_counts")
        if st.button("Verificar integridade da auditoria", icon=":material/verified_user:", key="st_audit"):
            ok, bad = verify_audit_chain(conn)
            (st.success if ok else st.error)("Cadeia de auditoria íntegra." if ok else
                                             f"Inconsistência na entrada {bad}.")

with tabs[7]:
    path = S.local_path(cfg.root)
    if path.exists():
        st.code(path.read_text(encoding="utf-8"), language="toml")
        if over:
            ui.table(pd.DataFrame([{"Chave": k, "Valor local": json.dumps(v, ensure_ascii=False)}
                                   for k, v in over.items()]), key="st_over")
        confirm = st.checkbox("Confirmo voltar todos os valores editáveis aos padrões de config/lab.toml",
                              key="st_reset_ok")
        if st.button("Restaurar padrões", disabled=not confirm, icon=":material/restart_alt:", key="st_reset"):
            removed = S.reset(cfg, conn=conn)
            st.cache_data.clear()
            for k in [k for k in st.session_state if str(k).startswith("st_")]:
                del st.session_state[k]
            ui.flash("success", f"{len(removed)} valor(es) restaurado(s) aos padrões.")
            st.rerun()
    else:
        ui.empty("Sem sobrescritas locais", "config/local.toml não existe: valem os padrões de config/lab.toml.")
