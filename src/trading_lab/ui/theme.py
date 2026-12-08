"""Identidade visual do dashboard: tema escuro (inspirado em terminais de mercado), template Plotly,
CSS e componentes de apresentação (cartões de indicador, selos de status, estados vazios).

Paleta categórica validada (validador de paleta do skill de dataviz) sobre a superfície #131722:
as cores seguem sempre a mesma ordem e a mesma entidade, nunca a posição no ranking.
"""

from __future__ import annotations

import html
import math
from typing import Any

BG = "#131722"
PANEL = "#1e222d"
PANEL_2 = "#171b26"
GRID = "#2a2e39"
BORDER = "#2a2e39"
TEXT = "#d1d4dc"
MUTED = "#787b86"
UP = "#26a69a"
DOWN = "#ef5350"
ACCENT = "#2962ff"
SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
GOOD, WARN, SERIOUS, CRITICAL = "#0aac23", "#fbb315", "#f18a59", "#dc3c3d"
NEUTRAL = "#787b86"
# sequencial (uma matiz, escuro -> claro sobre fundo escuro) e divergente (dois polos + cinza neutro)
SEQ = [[0.0, "#16233f"], [0.5, "#2f6fd6"], [1.0, "#9cc4ff"]]
DIVERGING = [[0.0, "#e76624"], [0.5, "#3a3f4b"], [1.0, "#338ced"]]

STATUS_STYLE = {
    "APROVADO": (GOOD, "✓"), "APROVADO_EXPLORATORIO": (GOOD, "✓"), "PASSOU": (GOOD, "✓"),
    "INCONCLUSIVO": (WARN, "?"), "EM_TESTE": (ACCENT, "…"), "REGISTRADA": (NEUTRAL, "○"),
    "REPROVADO": (CRITICAL, "✗"), "FALHOU": (CRITICAL, "✗"), "ERRO": (CRITICAL, "!"),
    "NAO_EXECUTADO": (NEUTRAL, "–"), "ok": (GOOD, "✓"), "warn": (WARN, "!"), "fail": (CRITICAL, "✗"),
    "empty": (NEUTRAL, "–"), "completed": (GOOD, "✓"), "running": (ACCENT, "…"), "queued": (NEUTRAL, "○"),
    "failed": (CRITICAL, "✗"), "cancelled": (NEUTRAL, "–"), "aborted": (NEUTRAL, "–"),
    "proposed": (NEUTRAL, "○"), "testing": (ACCENT, "…"), "rejected": (CRITICAL, "✗"),
    "survived": (GOOD, "✓"), "archived": (NEUTRAL, "–"),
}

FONT = "-apple-system, BlinkMacSystemFont, 'Trebuchet MS', Roboto, Ubuntu, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace"


# ---------------------------------------------------------------- Plotly
def register_plotly_template() -> None:
    import plotly.graph_objects as go
    import plotly.io as pio

    axis = dict(automargin=True, gridcolor=GRID, zerolinecolor=GRID, linecolor=BORDER, tickcolor=BORDER, tickfont=dict(color=MUTED),
                title=dict(font=dict(color=MUTED, size=11)), showspikes=True, spikecolor=MUTED, spikethickness=1,
                spikedash="dot", spikemode="across")
    pio.templates["lab_dark"] = go.layout.Template(layout=dict(
        paper_bgcolor=BG, plot_bgcolor=BG, colorway=SERIES,
        font=dict(family=FONT, color=TEXT, size=12),
        title=dict(font=dict(size=13, color=TEXT), x=0, xanchor="left", y=0.98, yanchor="top"),
        xaxis=axis, yaxis=axis,
        legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="left", x=0, bgcolor="rgba(0,0,0,0)",
                    font=dict(color=TEXT, size=11)),
        hoverlabel=dict(bgcolor=PANEL, bordercolor=BORDER, font=dict(family=MONO, color=TEXT, size=11)),
        hovermode="x unified", margin=dict(l=8, r=8, t=40, b=8),
        coloraxis=dict(colorbar=dict(outlinewidth=0, tickfont=dict(color=MUTED))),
    ))
    pio.templates.default = "lab_dark"


def style(fig, height: int = 360, title: str | None = None, **layout):
    fig.update_layout(template="lab_dark", height=height, **({"title": title} if title else {}), **layout)
    return fig


# ---------------------------------------------------------------- formatação
def is_missing(v: Any) -> bool:
    return v is None or (isinstance(v, float) and not math.isfinite(v))


def fnum(v: Any, kind: str = "num", digits: int | None = None) -> str:
    """Formata um valor gravado; ausente -> 'n/d'. Não arredonda para esconder sinais."""
    if is_missing(v):
        return "n/d"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if kind == "pct":
        return f"{x * 100:,.{2 if digits is None else digits}f}%"
    if kind == "int":
        return f"{int(round(x)):,}"
    if kind == "big":   # notação compacta para volumes
        for div, suf in ((1e12, " tri"), (1e9, " bi"), (1e6, " mi"), (1e3, " mil")):
            if abs(x) >= div:
                return f"{x / div:,.2f}{suf}"
        return f"{x:,.0f}"
    if kind == "p":
        return f"{x:.4f}" if x >= 0.0001 else f"{x:.1e}"
    d = 3 if digits is None else digits
    return f"{x:,.{d}f}" if abs(x) < 1000 else f"{x:,.0f}"


# ---------------------------------------------------------------- CSS / HTML
CSS = f"""
<style>
:root {{ --lab-bg:{BG}; --lab-panel:{PANEL}; --lab-border:{BORDER}; --lab-text:{TEXT}; --lab-muted:{MUTED}; }}
.block-container {{ padding-top: 3.6rem; padding-bottom: 2rem; max-width: 1680px; }}
h1, h2, h3, h4 {{ letter-spacing: -0.01em; font-weight: 600; }}
h1 {{ font-size: 1.45rem !important; }} h2 {{ font-size: 1.15rem !important; }} h3 {{ font-size: 1.0rem !important; }}
[data-testid="stMetric"] {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px; padding: 10px 14px; }}
[data-testid="stMetricLabel"] p {{ color: {MUTED}; font-size: 0.72rem; text-transform: uppercase; letter-spacing: .06em; }}
[data-testid="stMetricValue"] {{ font-family: {MONO}; font-size: 1.35rem; }}
[data-testid="stDataFrame"] {{ border: 1px solid {BORDER}; border-radius: 6px; }}
[data-testid="stExpander"] details {{ border-color: {BORDER}; background: {PANEL_2}; }}
.stTabs [data-baseweb="tab-list"] {{ gap: 2px; border-bottom: 1px solid {BORDER}; }}
.stTabs [data-baseweb="tab"] {{ padding: 6px 14px; }}
.lab-header {{ display:flex; align-items:baseline; justify-content:space-between; gap:16px; flex-wrap:wrap;
  border-bottom: 1px solid {BORDER}; padding-bottom: 8px; margin-bottom: 14px; }}
.lab-header .t {{ font-size: 1.3rem; font-weight: 600; color: {TEXT}; }}
.lab-header .s {{ color: {MUTED}; font-size: .82rem; }}
.lab-kpis {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; margin: 4px 0 14px; }}
.lab-kpi {{ background:{PANEL}; border:1px solid {BORDER}; border-radius:6px; padding:10px 12px; min-width:0; }}
.lab-kpi .l {{ color:{MUTED}; font-size:.68rem; text-transform:uppercase; letter-spacing:.07em; white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis; }}
.lab-kpi .v {{ font-family:{MONO}; font-size:1.28rem; color:{TEXT}; margin-top:2px; white-space:nowrap; overflow:hidden;
  text-overflow:ellipsis; }}
.lab-kpi .d {{ color:{MUTED}; font-size:.72rem; margin-top:2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.lab-badge {{ display:inline-flex; align-items:center; gap:5px; padding:1px 8px; border-radius:10px; font-size:.74rem;
  font-weight:600; border:1px solid; white-space:nowrap; }}
.lab-empty {{ border:1px dashed {BORDER}; border-radius:8px; padding:22px 20px; background:{PANEL_2}; margin: 6px 0 12px; }}
.lab-empty .t {{ font-weight:600; color:{TEXT}; margin-bottom:4px; }}
.lab-empty .m {{ color:{MUTED}; font-size:.88rem; line-height:1.45; }}
.lab-empty code {{ font-size:.82rem; }}
.lab-note {{ color:{MUTED}; font-size:.78rem; border-left:2px solid {BORDER}; padding-left:8px; margin:4px 0 10px; }}
.lab-banner {{ display:flex; gap:14px; align-items:center; flex-wrap:wrap; background:{PANEL_2}; border:1px solid {BORDER};
  border-radius:6px; padding:6px 12px; font-size:.78rem; color:{MUTED}; margin-bottom:10px; }}
.lab-banner b {{ color:{TEXT}; font-weight:600; }}
.lab-dot {{ display:inline-block; width:7px; height:7px; border-radius:50%; margin-right:5px; vertical-align:middle; }}
.lab-funnel-row {{ display:grid; grid-template-columns: 120px 1fr 48px; align-items:center; gap:8px; margin:3px 0; }}
.lab-funnel-row .n {{ color:{MUTED}; font-size:.8rem; }}
.lab-funnel-row .bar {{ height:16px; border-radius:0 4px 4px 0; background:{SERIES[0]}; }}
.lab-funnel-row .c {{ font-family:{MONO}; font-size:.85rem; text-align:right; }}
</style>
"""


def esc(s: Any) -> str:
    return html.escape("" if s is None else str(s))


def badge(status: str | None) -> str:
    if not status:
        return ""
    color, icon = STATUS_STYLE.get(status, (NEUTRAL, "•"))
    return (f'<span class="lab-badge" style="color:{color};border-color:{color}55;background:{color}14">'
            f"{icon} {esc(status)}</span>")


def kpis(items: list[tuple[str, str, str | None]]) -> str:
    """Linha de cartões: (rótulo, valor já formatado, detalhe)."""
    small = ' style="font-size:.98rem"'
    cells = "".join(f'<div class="lab-kpi"><div class="l" title="{esc(l)}">{esc(l)}</div>'
                    f'<div class="v" title="{esc(v)}"{small if len(str(v)) > 12 else ""}>{esc(v)}</div>'
                    f'<div class="d" title="{esc(d or "")}">{esc(d or "")}</div></div>' for l, v, d in items)
    return f'<div class="lab-kpis">{cells}</div>'


def empty_state(title: str, message: str, command: str | None = None) -> str:
    cmd = f'<div class="m" style="margin-top:8px">Pelo terminal: <code>{esc(command)}</code></div>' if command else ""
    return f'<div class="lab-empty"><div class="t">{esc(title)}</div><div class="m">{esc(message)}</div>{cmd}</div>'


def note(text: str) -> str:
    return f'<div class="lab-note">{esc(text)}</div>'


def header(title: str, subtitle: str = "") -> str:
    return f'<div class="lab-header"><div class="t">{esc(title)}</div><div class="s">{esc(subtitle)}</div></div>'


def funnel_html(stages: list[tuple[str, int]]) -> str:
    if not stages:
        return ""
    top = max(stages[0][1], 1)
    rows = []
    for name, n in stages:
        w = 100 * n / top
        color = GOOD if name == "Aprovadas" and n else SERIES[0]
        rows.append(f'<div class="lab-funnel-row"><div class="n">{esc(name)}</div>'
                    f'<div><div class="bar" style="width:{max(w, 0.6):.1f}%;background:{color};'
                    f'opacity:{1 if n else 0.25}"></div></div><div class="c">{n}</div></div>')
    return "".join(rows)


def pill(text: str, color: str, icon: str = "•") -> str:
    return (f'<span class="lab-badge" style="color:{color};border-color:{color}55;background:{color}14">'
            f"{icon} {esc(text)}</span>")
