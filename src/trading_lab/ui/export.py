"""Exportação de resultados: CSV, JSON e PDF.

O PDF é montado com fpdf2 a partir de blocos simples (títulos, parágrafos, pares chave-valor,
tabelas e gráficos de linha desenhados com primitivas vetoriais). Todos os números vêm do
objeto passado (lido do banco/motor); este módulo não calcula métricas.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any, Iterable

import numpy as np
import pandas as pd

Block = tuple[str, Any]

# cores do PDF (impressão: fundo branco)
INK, MUTED, GRID = (25, 25, 25), (102, 102, 102), (220, 220, 220)
SERIES = [(37, 125, 224), (244, 114, 48), (0, 184, 148), (242, 166, 0)]

_REPL = {"—": "-", "–": "-", "→": "->", "≥": ">=", "≤": "<=", "≠": "!=", "≈": "~", "×": "x", "−": "-",
         "…": "...", "“": '"', "”": '"', "‘": "'", "’": "'", "•": "-", "∞": "inf", "σ": "sigma", "Φ": "Phi",
         "✓": "ok", "✗": "x", "⚠": "!", "·": "-", "α": "alfa", "√": "sqrt", "≻": ">"}


def _latin(text: Any) -> str:
    s = "" if text is None else str(text)
    for a, b in _REPL.items():
        s = s.replace(a, b)
    return s.encode("latin-1", "replace").decode("latin-1")


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return f if math.isfinite(f) else None
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, pd.DataFrame):
        return _jsonable(o.to_dict(orient="records"))
    if isinstance(o, pd.Series):
        return _jsonable(o.to_dict())
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.isoformat()
    if isinstance(o, np.ndarray):
        return _jsonable(o.tolist())
    return o


def to_json(obj: Any) -> bytes:
    """JSON UTF-8 com valores não finitos como null."""
    return json.dumps(_jsonable(obj), ensure_ascii=False, indent=2, default=str).encode("utf-8")


def to_csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")


def _fmt_cell(v) -> str:
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "n/d"
    if isinstance(v, float):
        return f"{v:,.4g}" if abs(v) < 1e5 else f"{v:,.0f}"
    return _latin(v)


def to_pdf(title: str, blocks: Iterable[Block], subtitle: str = "") -> bytes:
    """Blocos: ("h", texto) | ("p", texto) | ("kv", [(chave, valor)]) | ("table", DataFrame)
    | ("chart", {"title", "x": lista de datas/números, "series": {nome: valores}, "log": bool})."""
    from fpdf import FPDF

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(True, margin=12)
    pdf.set_margins(12, 12, 12)
    pdf.add_page()
    W = pdf.w - 24
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(*INK)
    pdf.multi_cell(W, 8, _latin(title))
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*MUTED)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    pdf.multi_cell(W, 5, _latin(f"AI Trading Research Lab - gerado em {stamp}. {subtitle}"))
    pdf.ln(2)
    for kind, val in blocks:
        if kind == "h":
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 12)
            pdf.set_text_color(*INK)
            pdf.multi_cell(W, 7, _latin(val))
        elif kind == "p":
            pdf.set_font("Helvetica", "", 9)
            pdf.set_text_color(*INK)
            pdf.multi_cell(W, 4.6, _latin(val))
            pdf.ln(1)
        elif kind == "kv":
            pdf.set_font("Helvetica", "", 9)
            for k, v in val:
                pdf.set_text_color(*MUTED)
                pdf.cell(70, 5, _latin(k))
                pdf.set_text_color(*INK)
                pdf.multi_cell(W - 70, 5, _fmt_cell(v))
            pdf.ln(1)
        elif kind == "table":
            _table(pdf, val, W)
        elif kind == "chart":
            _chart(pdf, val, W)
    out = pdf.output()
    return bytes(out)


def _table(pdf, df: pd.DataFrame, W: float, max_rows: int = 400) -> None:
    if df is None or df.empty:
        pdf.set_font("Helvetica", "I", 9)
        pdf.cell(W, 5, "(sem linhas)", new_x="LMARGIN", new_y="NEXT")
        return
    df = df.head(max_rows)
    cols = [str(c) for c in df.columns]
    lens = [max([len(_latin(c))] + [len(_fmt_cell(v)) for v in df[c].tolist()[:50]]) for c in df.columns]
    tot = sum(min(x, 40) + 2 for x in lens)
    widths = [W * (min(x, 40) + 2) / tot for x in lens]
    size = 8 if len(cols) <= 10 else 6.5
    pdf.set_font("Helvetica", "B", size)
    pdf.set_fill_color(240, 240, 240)
    pdf.set_text_color(*INK)

    def header():
        for c, w in zip(cols, widths):
            pdf.cell(w, 5.5, _latin(c)[: int(w / (size * 0.22))], border="B", fill=True)
        pdf.ln()

    header()
    pdf.set_font("Helvetica", "", size)
    for _, row in df.iterrows():
        if pdf.get_y() > pdf.h - 18:
            pdf.add_page()
            pdf.set_font("Helvetica", "B", size)
            header()
            pdf.set_font("Helvetica", "", size)
        for v, w in zip(row.tolist(), widths):
            pdf.cell(w, 5, _fmt_cell(v)[: int(w / (size * 0.2))], border="B")
        pdf.ln()
    pdf.ln(2)


def _chart(pdf, spec: dict, W: float) -> None:
    series = {k: np.asarray(v, dtype=float) for k, v in spec.get("series", {}).items() if len(v)}
    if not series:
        return
    H = 70
    if pdf.get_y() + H + 14 > pdf.h - 12:
        pdf.add_page()
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(*INK)
    pdf.cell(W, 6, _latin(spec.get("title", "")), new_x="LMARGIN", new_y="NEXT")
    x0, y0, w, h = pdf.l_margin + 18, pdf.get_y() + 2, W - 22, H
    log = bool(spec.get("log"))
    allv = np.concatenate([s[np.isfinite(s)] for s in series.values()])
    if log:
        allv = allv[allv > 0]
    if allv.size == 0:
        return
    tr = (lambda a: np.log10(a)) if log else (lambda a: a)
    lo, hi = float(tr(allv).min()), float(tr(allv).max())
    if hi == lo:
        hi = lo + 1
    pdf.set_draw_color(*GRID)
    pdf.set_line_width(0.2)
    pdf.set_font("Helvetica", "", 7)
    pdf.set_text_color(*MUTED)
    for i in range(5):
        yy = y0 + h - h * i / 4
        pdf.line(x0, yy, x0 + w, yy)
        val = lo + (hi - lo) * i / 4
        lab = 10 ** val if log else val
        pdf.set_xy(pdf.l_margin, yy - 2)
        pdf.cell(17, 4, f"{lab:,.4g}", align="R")
    xs = spec.get("x")
    n = max(len(s) for s in series.values())
    if xs is not None and len(xs) >= 2:
        pdf.set_xy(x0, y0 + h + 1)
        pdf.cell(w / 2, 4, _latin(str(xs[0])[:10]))
        pdf.cell(w / 2, 4, _latin(str(xs[-1])[:10]), align="R")
    for k, (name, s) in enumerate(series.items()):
        col = SERIES[k % len(SERIES)]
        pdf.set_draw_color(*col)
        pdf.set_line_width(0.5)
        step = max(1, len(s) // 1500)
        idx = np.arange(0, len(s), step)
        pts = []
        for i in idx:
            v = s[i]
            if not np.isfinite(v) or (log and v <= 0):
                continue
            px = x0 + w * (i / max(n - 1, 1))
            py = y0 + h - h * (float(tr(v)) - lo) / (hi - lo)
            pts.append((px, py))
        if len(pts) > 1:
            pdf.polyline(pts)
        lx, ly = x0 + 4 + k * 60, y0 + h + 7
        pdf.set_line_width(0.8)
        pdf.line(lx, ly, lx + 6, ly)
        pdf.set_xy(lx + 7, ly - 2)
        pdf.set_text_color(*INK)
        pdf.cell(52, 4, _latin(name))
    pdf.set_text_color(*INK)
    pdf.set_y(y0 + h + 11)
