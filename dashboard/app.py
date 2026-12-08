"""Dashboard do AI Trading Research Lab (Streamlit + Plotly).

Executar:  streamlit run dashboard/app.py

Regras: o dashboard só exibe dados reais do banco/disco e resultados calculados pelo motor Python.
Quando não há dados, mostra um estado vazio informativo; nunca números ou gráficos de exemplo.
Nenhuma ação daqui envia ordens reais: o modo "live" é bloqueado no código (core/safety.py).
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

import lab_ui  # noqa: E402

from trading_lab import __version__  # noqa: E402
from trading_lab.core.config import load_config  # noqa: E402
from trading_lab.core.errors import ConfigError  # noqa: E402
from trading_lab.ui import theme  # noqa: E402

st.set_page_config(page_title="AI Trading Research Lab", page_icon=":material/monitoring:", layout="wide",
                   initial_sidebar_state="collapsed")
theme.register_plotly_template()
st.markdown(theme.CSS, unsafe_allow_html=True)

try:
    cfg = load_config()
except ConfigError as exc:
    st.error(f"Configuração inválida: {exc}. Corrija config/local.toml (ou apague-o para voltar aos padrões).")
    st.stop()

from trading_lab.status import lab_status  # noqa: E402
from trading_lab.ui.queries import open_db  # noqa: E402

lab_ui.CFG = cfg
lab_ui.CONN = open_db(cfg)
lab_ui.STATUS = status = lab_status(cfg)

VIEWS = Path(__file__).resolve().parent / "views"
DESK = VIEWS / "desk"
pages = {
    "Research Lab": [
        st.Page(VIEWS / "overview.py", title="Overview", icon=":material/dashboard:", default=True),
        st.Page(VIEWS / "market.py", title="Market Data (pesquisa)", icon=":material/candlestick_chart:"),
        st.Page(VIEWS / "strategies.py", title="Strategy Explorer", icon=":material/library_books:"),
        st.Page(VIEWS / "backtest_lab.py", title="Backtest Lab", icon=":material/science:"),
        st.Page(VIEWS / "validation.py", title="Validation Center", icon=":material/verified:"),
        st.Page(VIEWS / "paper.py", title="Paper Trading", icon=":material/account_balance_wallet:"),
        st.Page(VIEWS / "research_agent.py", title="Research Agent", icon=":material/smart_toy:"),
        st.Page(VIEWS / "daily.py", title="Rotina diária", icon=":material/event_repeat:"),
        st.Page(VIEWS / "risk.py", title="Risk Management", icon=":material/shield:"),
        st.Page(VIEWS / "settings.py", title="System Settings", icon=":material/settings:"),
    ],
    "Live Trading Desk (Hyperliquid, simulado)": [
        st.Page(DESK / "live_desk.py", title="Live Trading Desk", icon=":material/monitor_heart:", url_path="desk"),
        st.Page(DESK / "market_radar.py", title="Market Radar", icon=":material/radar:", url_path="desk_radar"),
        st.Page(DESK / "market_intel.py", title="Market Intelligence", icon=":material/query_stats:",
                url_path="desk_intel"),
        st.Page(DESK / "signal_center.py", title="Signal Center", icon=":material/sensors:", url_path="desk_signals"),
        st.Page(DESK / "positions.py", title="Live Positions", icon=":material/stacked_line_chart:",
                url_path="desk_positions"),
        st.Page(DESK / "trade_history.py", title="Trade History", icon=":material/history:", url_path="desk_history"),
        st.Page(DESK / "performance.py", title="Performance Center", icon=":material/leaderboard:",
                url_path="desk_performance"),
        st.Page(DESK / "ai_agents.py", title="AI Agent Activity", icon=":material/psychology:", url_path="desk_ai"),
        st.Page(DESK / "api_costs.py", title="API Cost Monitor", icon=":material/payments:", url_path="desk_costs"),
        st.Page(DESK / "system_health.py", title="System Health", icon=":material/health_and_safety:",
                url_path="desk_health"),
    ],
}
page = st.navigation(pages, position="top")

# faixa de estado do sistema (valores reais de lab_status e da tabela de sinalizadores)
paused = running = None
if lab_ui.CONN is not None:
    from trading_lab.jobs import research_paused, running_count

    paused, running = research_paused(lab_ui.CONN), running_count(lab_ui.CONN)
db_ok = status["database_exists"]
audit = status.get("audit_chain_ok")
dot = lambda c: f'<span class="lab-dot" style="background:{c}"></span>'  # noqa: E731
parts = [
    f"<b>AI Trading Research Lab</b> v{theme.esc(__version__)}",
    f"{dot(theme.GOOD)}modo <b>{theme.esc(status['execution_mode'])}</b> · ordens reais bloqueadas",
    (f"{dot(theme.GOOD)}banco OK" if db_ok else f"{dot(theme.WARN)}banco não criado"),
]
if db_ok:
    parts.append(f"{dot(theme.GOOD)}auditoria íntegra" if audit else
                 f"{dot(theme.CRITICAL)}auditoria inconsistente (entrada {status.get('audit_chain_first_bad_id')})")
if paused is not None:
    parts.append(f"{dot(theme.WARN)}pesquisa <b>pausada</b>" if paused else f"{dot(theme.GOOD)}pesquisa ativa")
    parts.append(f"tarefas ativas <b>{running}</b>")
if len(cfg.sources) > 1:
    parts.append("config: lab.toml + local.toml")
st.markdown(f'<div class="lab-banner">{" · ".join(parts)}</div>', unsafe_allow_html=True)

lab_ui.show_flash()
try:
    page.run()
finally:
    if lab_ui.CONN is not None:
        lab_ui.CONN.close()
        lab_ui.CONN = None
