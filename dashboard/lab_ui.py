"""Utilidades compartilhadas pelas páginas do dashboard (estado da execução, exportação, componentes)."""

from __future__ import annotations

import re
from typing import Any, Callable

import pandas as pd
import streamlit as st

from trading_lab.ui import export, theme

# preenchidos por app.py a cada execução
CFG = None
CONN = None
STATUS: dict = {}


def cfg():
    return CFG


def db():
    """Conexão da execução atual ou estado vazio (e interrompe a página) se o banco não existe."""
    if CONN is None:
        st.markdown(theme.empty_state(
            "Banco de dados ainda não criado",
            "O laboratório ainda não foi inicializado: não há registros para exibir. Inicialize o banco em "
            "System Settings → Banco e auditoria, ou pelo terminal.", "lab init"), unsafe_allow_html=True)
        st.stop()
    return CONN


def fresh_conn():
    """Conexão nova (para geradores de arquivo que rodam em outra thread)."""
    from trading_lab.storage.db import connect

    return connect(CFG.database_path)


def header(title: str, subtitle: str = "") -> None:
    st.markdown(theme.header(title, subtitle), unsafe_allow_html=True)


def empty(title: str, message: str, command: str | None = None) -> None:
    st.markdown(theme.empty_state(title, message, command), unsafe_allow_html=True)


def note(text: str) -> None:
    st.markdown(theme.note(text), unsafe_allow_html=True)


def kpis(items: list[tuple[str, str, str | None]]) -> None:
    st.markdown(theme.kpis(items), unsafe_allow_html=True)


def chart(fig, key: str | None = None) -> None:
    st.plotly_chart(fig, theme=None, width="stretch", key=key,
                    config={"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d"]})


def table(df: pd.DataFrame, height: int | str = "auto", key: str | None = None, **kw) -> Any:
    return st.dataframe(df, hide_index=True, width="stretch", height=height, key=key, **kw)


def slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_.-]+", "_", s).strip("_")[:80]


def exports(stem: str, *, df: pd.DataFrame | None = None, obj: Any = None,
            pdf: Callable[[], tuple[str, list]] | None = None, key: str | None = None) -> None:
    """Botões de exportação. `pdf` é um gerador (título, blocos) executado só quando o usuário clica."""
    key = key or slug(stem)
    cols = st.columns([1, 1, 1, 5])
    if df is not None:
        cols[0].download_button("CSV", export.to_csv(df), file_name=f"{slug(stem)}.csv", mime="text/csv",
                                key=f"csv_{key}", icon=":material/table_view:", width="stretch",
                                on_click="ignore")
    if obj is not None or df is not None:
        payload = obj if obj is not None else df
        cols[1].download_button("JSON", export.to_json(payload), file_name=f"{slug(stem)}.json",
                                mime="application/json", key=f"json_{key}", icon=":material/data_object:",
                                width="stretch", on_click="ignore")
    if pdf is not None:
        def build() -> bytes:
            title, blocks = pdf()
            return export.to_pdf(title, blocks)

        cols[2].download_button("PDF", build, file_name=f"{slug(stem)}.pdf", mime="application/pdf",
                                key=f"pdf_{key}", icon=":material/picture_as_pdf:", width="stretch",
                                on_click="ignore")


def fmt_df(df: pd.DataFrame, spec: dict[str, str]) -> pd.DataFrame:
    """Cópia com colunas formatadas como texto ('pct', 'num', 'p', 'int'); ausentes -> 'n/d'."""
    out = df.copy()
    for c, kind in spec.items():
        if c in out:
            out[c] = out[c].map(lambda v, k=kind: theme.fnum(v, k))
    return out


def badges_html(values: list[str]) -> str:
    return " ".join(theme.badge(v) for v in values if v)


def flash(kind: str, text: str) -> None:
    """Mensagem que sobrevive a um st.rerun()."""
    st.session_state.setdefault("_flash", []).append((kind, text))


def show_flash() -> None:
    for kind, text in st.session_state.pop("_flash", []):
        getattr(st, kind)(text)
