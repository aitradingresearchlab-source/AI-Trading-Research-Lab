"""Identidade visual e utilidades das páginas do Hyperliquid Live Trading Desk.

Paleta: preto com marrom, laranja, cobre, vermelho e branco; verde = positivo, vermelho = negativo. Os pares de cores
de dados foram conferidos com o validador de paleta (dataviz, modo escuro, superfície #0e0907): positivo/negativo
#0fb88a/#ff5a4f e carteira principal/sandbox #f0731a/#4fa3e0 passam em todas as verificações (faixa de luminosidade,
croma, separação para daltonismo, separação normal, contraste). Laranja #ff7a1a e cobre são acentos da interface,
não cores de série. Positivo/negativo sempre vêm com sinal (+/−) ou rótulo, nunca só a cor. Os números exibidos vêm do banco do desk
(`data/desk.db`) e do motor Python; a interface não calcula métricas nem cria sinais.
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any

import streamlit as st

BG, PANEL, PANEL2, BORDER = "#0e0907", "#160f0b", "#1d140e", "#3a2618"
ORANGE, COPPER, RED, WHITE, MUTED = "#ff7a1a", "#c8743a", "#ff3b30", "#f5efe9", "#9b8676"
UP, DOWN, WARN = "#0fb88a", "#ff5a4f", "#ffb020"
SERIES_PRINCIPAL, SERIES_SANDBOX = "#f0731a", "#4fa3e0"   # séries de dados (validadas; ORANGE é só acento)
MONO = "ui-monospace, 'Cascadia Mono', Consolas, 'SFMono-Regular', Menlo, monospace"

CSS = f"""
<style>
.stApp {{ background: radial-gradient(1200px 600px at 50% -10%, #2a160b 0%, {BG} 55%) fixed; color: {WHITE}; }}
.stApp, .stApp p, .stApp span, .stApp div, .stApp label {{ font-family: {MONO}; }}
.stApp [data-testid="stIconMaterial"], .stApp span.material-symbols-rounded {{ font-family: "Material Symbols Rounded" !important; }}
.stApp [data-testid="stMultiSelectTagsContainer"] > span > span {{ background: rgba(200,116,58,.22) !important;
  border: 1px solid {COPPER}; color: {WHITE} !important; }}
.stApp [data-baseweb="select"] > div:focus-within, .stApp input:focus {{ border-color: {ORANGE} !important; }}
.stApp button[data-variant="segmented_control"][aria-checked="true"] {{
  color: {ORANGE} !important; border-color: {ORANGE} !important; background: rgba(255,122,26,.12) !important; }}
.stApp [data-baseweb="tab-highlight"] {{ background-color: {ORANGE} !important; }}
.stApp [data-baseweb="tab"][aria-selected="true"] p {{ color: {ORANGE}; }}
.stApp [data-testid="stProgress"] div[role="progressbar"] > div > div {{ background-color: {ORANGE} !important; }}
header[data-testid="stHeader"] {{ background: transparent; }}
.block-container {{ padding-top: 2.2rem; padding-bottom: 1rem; max-width: 100%; }}
div[data-testid="stVerticalBlockBorderWrapper"] {{ background: linear-gradient(180deg, {PANEL} 0%, #120c08 100%);
  border: 1px solid {BORDER} !important; border-radius: 10px; box-shadow: inset 0 1px 0 rgba(255,122,26,.08); }}
.stButton > button {{ background: #1a110c; color: {WHITE}; border: 1px solid {BORDER}; border-radius: 6px;
  font-family: {MONO}; font-size: 12px; letter-spacing: .04em; transition: all .15s ease; }}
.stButton > button:hover {{ border-color: {ORANGE}; color: {ORANGE}; box-shadow: 0 0 12px rgba(255,122,26,.25); }}
.stButton > button[kind="primary"] {{ background: linear-gradient(180deg, #ff8a2a, #d9600c); color: #120b07; border: 0; }}
div[data-testid="stMetric"] {{ background: {PANEL2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 10px; }}
div[data-testid="stMetricValue"] {{ color: {WHITE}; font-size: 20px; }}
div[data-testid="stMetricLabel"] p {{ color: {MUTED}; font-size: 10.5px; text-transform: uppercase; letter-spacing: .08em; }}
.stDataFrame, .stTable {{ border: 1px solid {BORDER}; border-radius: 8px; }}
.dk-top {{ display:flex; align-items:center; justify-content:space-between; gap:16px; padding:10px 14px;
  border:1px solid {BORDER}; border-radius:10px; background:linear-gradient(90deg,#1b0f08,#120b07 60%,#1b0f08);
  box-shadow: 0 0 30px rgba(255,122,26,.06); margin-bottom:8px; }}
.dk-brand {{ font-size:20px; font-weight:800; letter-spacing:.04em; color:{WHITE}; }}
.dk-brand em {{ color:{ORANGE}; font-style:normal; }}
.dk-sub {{ color:{MUTED}; font-size:11px; letter-spacing:.06em; }}
.dk-eq {{ text-align:right; }} .dk-eq .v {{ font-size:28px; font-weight:800; color:{WHITE}; }}
.dk-eq .l {{ color:{MUTED}; font-size:10.5px; letter-spacing:.08em; }}
.dk-chip {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:10.5px; letter-spacing:.05em;
  border:1px solid {BORDER}; margin-right:6px; }}
.dk-panel-title {{ color:{MUTED}; font-size:10.5px; letter-spacing:.14em; text-transform:uppercase; margin:0 0 6px 0; }}
.dk-row {{ display:grid; grid-template-columns: 1.1fr 1fr .9fr .9fr; gap:6px; align-items:center; padding:6px 8px;
  border-bottom:1px solid rgba(58,38,24,.6); font-size:12px; }}
.dk-row:hover {{ background: rgba(255,122,26,.05); }}
.dk-coin {{ font-weight:700; color:{WHITE}; }} .dk-muted {{ color:{MUTED}; font-size:10.5px; }}
.dk-up {{ color:{UP}; }} .dk-down {{ color:{DOWN}; }} .dk-warn {{ color:{WARN}; }} .dk-or {{ color:{ORANGE}; }}
.dk-bar {{ height:3px; border-radius:2px; background:#2a1a10; overflow:hidden; margin-top:3px; }}
.dk-bar > i {{ display:block; height:100%; }}
.dk-kv {{ display:flex; justify-content:space-between; font-size:12px; padding:3px 0; border-bottom:1px dashed rgba(58,38,24,.6); }}
.dk-kv span:first-child {{ color:{MUTED}; }}
.dk-log {{ font-size:11.5px; padding:4px 6px; border-left:2px solid {BORDER}; margin:3px 0; background:rgba(22,15,11,.6); }}
.dk-na {{ color:{MUTED}; border-bottom:1px dotted {MUTED}; cursor:help; }}
.dk-banner {{ padding:8px 12px; border-radius:8px; border:1px solid; font-size:12px; margin:6px 0; }}
@keyframes dkpulse {{ 0% {{ opacity:.45; }} 50% {{ opacity:1; }} 100% {{ opacity:.45; }} }}
.dk-live {{ animation: dkpulse 1.6s ease-in-out infinite; }}
</style>
"""


def inject() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def esc(s: Any) -> str:
    return html.escape(str(s))


def na(reason: str) -> str:
    return f'<span class="dk-na" title="{esc(reason)}">N/A</span>'


def missing(v: Any) -> bool:
    return v is None or (isinstance(v, float) and not math.isfinite(v))


def fpx(v: Any) -> str:
    if missing(v):
        return "N/A"
    v = float(v)
    return f"{v:,.1f}" if v >= 1000 else f"{v:,.3f}" if v >= 1 else f"{v:.5g}"


def fpct(v: Any, digits: int = 2, signed: bool = True) -> str:
    return "N/A" if missing(v) else f"{v * 100:{'+' if signed else ''}.{digits}f}%"


def fusd(v: Any, signed: bool = False) -> str:
    if missing(v):
        return "N/A"
    a, s = abs(float(v)), ("+" if signed and v > 0 else "-" if v < 0 else "")
    if a >= 1e9:
        return f"{s}${a / 1e9:.2f}B"
    if a >= 1e6:
        return f"{s}${a / 1e6:.2f}M"
    if a >= 1e3:
        return f"{s}${a / 1e3:.1f}K"
    return f"{s}${a:,.2f}"


def fnum(v: Any, digits: int = 2) -> str:
    return "N/A" if missing(v) else f"{float(v):.{digits}f}"


def color(v: Any) -> str:
    return "dk-muted" if missing(v) else "dk-up" if v > 0 else "dk-down" if v < 0 else ""


def panel_title(text: str) -> None:
    st.markdown(f'<div class="dk-panel-title">{esc(text)}</div>', unsafe_allow_html=True)


def banner(text: str, kind: str = "warn") -> None:
    c = {"warn": WARN, "error": RED, "ok": UP, "info": COPPER}[kind]
    st.markdown(f'<div class="dk-banner" style="border-color:{c};color:{c}">{text}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------- conexão e configuração
def cfg():
    import lab_ui

    return lab_ui.CFG


def desk_conn():
    """Conexão de leitura/escrita do banco do desk (criado se não existir: só tabelas, nenhum dado)."""
    from trading_lab.desk import store as S

    return S.open_desk(cfg())


def lab_conn():
    import lab_ui

    return lab_ui.CONN


def desk_cfg() -> dict:
    return cfg().raw.get("desk", {})


def watchlist(conn) -> list[str]:
    from trading_lab.desk import store as S

    return S.kv_get(conn, "watchlist") or list(desk_cfg().get("assets", []))


# ---------------------------------------------------------------- cabeçalho e controles
def topbar(conn, page: str) -> None:
    from trading_lab.desk.ai import ai_status
    from trading_lab.desk.engine import portfolio_state
    from trading_lab.desk import services
    from trading_lab.desk import store as S

    svc = services.status(cfg())
    pf = portfolio_state(conn, cfg(), "principal")
    sb = portfolio_state(conn, cfg(), "sandbox")
    ai = ai_status(conn, cfg())
    m = conn.execute("SELECT * FROM conn_metrics ORDER BY ts_ms DESC LIMIT 1").fetchone()
    col_ok = svc["collector"]["alive"] and svc["collector"].get("status") == "connected"
    chips = [
        (f'{"● LIVE" if col_ok else "● OFFLINE"} DADOS', UP if col_ok else RED, col_ok),
        (f'MOTOR {"ON" if svc["engine"]["alive"] else "OFF"}', UP if svc["engine"]["alive"] else MUTED, False),
        (f'PAPER {"ON" if S.kv_get(conn, "paper_enabled") else "OFF"}', ORANGE if S.kv_get(conn, "paper_enabled") else MUTED, False),
        (f'IA {ai["mode"]} {"ON" if ai["enabled"] else "OFF"}', ORANGE if ai["enabled"] else MUTED, False),
    ]
    if m and m["ping_rtt_ms"] is not None:
        chips.append((f'PING {m["ping_rtt_ms"]:.0f} ms', MUTED, False))
    if S.kv_get(conn, "emergency"):
        chips.append(("EMERGÊNCIA", RED, True))
    if S.kv_get(conn, "kill_switch"):
        chips.append(("KILL SWITCH", RED, True))
    chip_html = "".join(f'<span class="dk-chip {"dk-live" if live else ""}" style="color:{c};border-color:{c}">'
                        f'{esc(t)}</span>' for t, c, live in chips)
    st.markdown(f"""<div class="dk-top"><div><div class="dk-brand">AI TRADING LAB <em>// HYPERLIQUID DESK</em></div>
      <div class="dk-sub">{esc(page)} · dados públicos da Hyperliquid · execução 100% simulada · ordens reais desativadas</div>
      <div style="margin-top:6px">{chip_html}</div></div>
      <div class="dk-eq"><div class="l">PATRIMÔNIO VIRTUAL · PRINCIPAL</div><div class="v">{fusd(pf['equity'])}</div>
      <div class="l">sandbox {fusd(sb['equity'])} · PnL n/realiz. <span class="{color(pf['unrealized'] + sb['unrealized'])}">
      {fusd(pf['unrealized'] + sb['unrealized'], True)}</span></div></div></div>""", unsafe_allow_html=True)


def controls(conn, key: str) -> None:
    """Botões funcionais (gravam em desk_kv ou iniciam/param os serviços). Nada roda sem clique."""
    from trading_lab.desk import services
    from trading_lab.desk import store as S

    actor = "human:dashboard"
    paused = bool(S.kv_get(conn, "engine_paused"))
    scan = bool(S.kv_get(conn, "scanner_enabled"))
    paper = bool(S.kv_get(conn, "paper_enabled"))
    ai_on = bool(S.kv_get(conn, "ai_enabled"))
    c = st.columns(7)
    if c[0].button("▶ START", key=f"{key}_start", width="stretch", help="inicia coletor e motor em segundo plano"):
        r = services.start(cfg(), actor)
        st.toast(f"Serviços: {r}")
    if c[1].button("⏸ RESUME" if paused else "⏸ PAUSE", key=f"{key}_pause", width="stretch",
                   help="pausa/retoma decisões do motor (stops seguem ativos)"):
        S.kv_set(conn, "engine_paused", not paused, actor)
        st.rerun()
    if c[2].button("■ STOP", key=f"{key}_stop", width="stretch", help="para coletor e motor (posições ficam gravadas)"):
        with st.spinner("parando serviços..."):
            r = services.stop(cfg(), actor)
        st.toast(f"Serviços: {r}")
    with c[3].popover("⛔ EMERGENCY", width="stretch"):
        st.write("Encerra todas as posições simuladas, desliga paper trading e IA. O coletor de dados continua.")
        ok = st.checkbox("Confirmo a parada de emergência", key=f"{key}_emc")
        if st.button("ACIONAR PARADA DE EMERGÊNCIA", key=f"{key}_em", type="primary", disabled=not ok):
            services.emergency(cfg(), actor, "botão Emergency Stop do dashboard")
            st.toast("Parada de emergência gravada.")
    with c[4].popover(f"AI {'ON' if ai_on else 'OFF'}", width="stretch"):
        mode = S.kv_get(conn, "ai_mode") or "FREE"
        new_mode = st.radio("Modo", ["FREE", "HYBRID", "AI_RESEARCH"], index=["FREE", "HYBRID", "AI_RESEARCH"].index(mode),
                            key=f"{key}_mode", help="FREE: nenhuma chamada paga (padrão)")
        if new_mode != mode:
            S.kv_set(conn, "ai_mode", new_mode, actor)
            if new_mode == "FREE" and ai_on:
                S.kv_set(conn, "ai_enabled", False, actor)
            st.rerun()
        if ai_on:
            if st.button("Desligar IA", key=f"{key}_aioff"):
                S.kv_set(conn, "ai_enabled", False, actor)
                st.rerun()
        else:
            ack = st.checkbox("Entendo que chamadas ao Claude podem gerar custo, até os limites de US$/dia, semana e mês",
                              key=f"{key}_aiack", disabled=new_mode == "FREE")
            if st.button("Ligar IA", key=f"{key}_aion", disabled=new_mode == "FREE" or not ack or
                         bool(S.kv_get(conn, "emergency"))):
                S.kv_set(conn, "ai_enabled", True, actor)
                st.rerun()
    if c[5].button(f"SCANNER {'ON' if scan else 'OFF'}", key=f"{key}_scan", width="stretch",
                   help="liga/desliga a coleta de mercado e o scanner de sinais"):
        S.kv_set(conn, "scanner_enabled", not scan, actor)
        st.rerun()
    if c[6].button(f"PAPER {'ON' if paper else 'OFF'}", key=f"{key}_paper", width="stretch",
                   help="liga/desliga a execução simulada das instâncias", disabled=bool(S.kv_get(conn, "emergency"))):
        S.kv_set(conn, "paper_enabled", not paper, actor)
        st.rerun()
    em = S.kv_get(conn, "emergency")
    if em:
        banner(f"PARADA DE EMERGÊNCIA ATIVA desde {_ts(em.get('at_ms'))} ({esc(em.get('reason'))}). Para liberar: "
               "<code>lab desk reset-emergency --reason \"...\"</code> ou System Health.", "error")
    ks = S.kv_get(conn, "kill_switch")
    if ks:
        banner(f"KILL SWITCH: {esc(ks.get('reason'))}. Entradas bloqueadas até reset humano (System Health).", "error")


def _ts(ms: Any) -> str:
    import datetime as dt

    if not ms:
        return "N/A"
    return dt.datetime.fromtimestamp(int(ms) / 1000, dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


ts = _ts


def services_gate(conn) -> bool:
    """Mostra um aviso se o coletor não está rodando. Devolve True se há algum dado de mercado gravado."""
    from trading_lab.desk import services

    svc = services.status(cfg())
    has = conn.execute("SELECT COUNT(*) FROM mkt_ctx").fetchone()[0] > 0
    if not svc["collector"]["alive"]:
        banner("Serviço de dados parado: os números abaixo são os últimos gravados (veja a idade de cada um). "
               "Clique em START ou rode <code>iniciar_live_desk.bat</code>.", "warn")
    if not has:
        st.info("Nenhum dado de mercado gravado ainda. Inicie o Live Desk (START) e aguarde alguns segundos.")
    return has


def radar_component(height: int = 460) -> None:
    import streamlit.components.v1 as components

    from trading_lab.desk.api import radar_payload

    try:
        initial = radar_payload(cfg())
    except Exception as e:  # noqa: BLE001
        initial = {"ok": False, "reason": str(e)}
    port = int(desk_cfg().get("api_port", 8765))
    src = (Path(__file__).parent / "components" / "neural_radar.html").read_text(encoding="utf-8")
    src = (src.replace("__API__", f"http://127.0.0.1:{port}").replace("__HEIGHT__", str(height))
           .replace("__INITIAL__", json.dumps(initial, default=str)))
    components.html(src, height=height + 4)


def plotly_layout(fig, height: int = 420, **kw):
    fig.update_layout(template=None, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(14,9,7,.6)", height=height,
                      font=dict(family=MONO, color=WHITE, size=11), margin=dict(l=8, r=64, t=36, b=8),
                      legend=dict(orientation="h", y=1.04, x=0, bgcolor="rgba(0,0,0,0)", font=dict(size=10)),
                      hoverlabel=dict(bgcolor="#1d140e", bordercolor=ORANGE, font=dict(family=MONO, color=WHITE)),
                      **kw)
    fig.update_xaxes(gridcolor="rgba(58,38,24,.55)", zerolinecolor=BORDER, linecolor=BORDER, tickfont=dict(color=MUTED),
                     showspikes=True, spikecolor=COPPER, spikethickness=1, spikedash="dot")
    fig.update_yaxes(gridcolor="rgba(58,38,24,.55)", zerolinecolor=BORDER, linecolor=BORDER, tickfont=dict(color=MUTED),
                     side="right")
    return fig


def show(fig, key: str) -> None:
    st.plotly_chart(fig, theme=None, width="stretch", key=key,
                    config={"displaylogo": False, "scrollZoom": True,
                            "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"]})
