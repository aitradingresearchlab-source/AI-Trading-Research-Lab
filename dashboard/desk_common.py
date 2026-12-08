"""Partes compartilhadas pelas páginas do desk."""

from __future__ import annotations

import streamlit as st

import desk_ui as U
from trading_lab.desk import store as S
from trading_lab.desk.hl import CHART_INTERVALS


def page(title: str, *, controls: bool = True):
    U.inject()
    conn = U.desk_conn()
    U.topbar(conn, title)
    if controls:
        U.controls(conn, title.replace(" ", "_").lower())
    return conn


def chart_pickers(conn, key: str) -> tuple[str, str]:
    coins = U.watchlist(conn)
    c1, c2 = st.columns([1, 2])
    coin = c1.selectbox("Ativo", coins, key=f"{key}_coin", label_visibility="collapsed")
    iv = c2.segmented_control("Timeframe", CHART_INTERVALS, default="15m", key=f"{key}_iv",
                              label_visibility="collapsed") or "15m"
    focus = [list(x) for x in (S.kv_get(conn, "chart_focus") or [])]
    if [coin, iv] not in focus:                       # só grava quando a seleção muda (nunca em atualizações)
        focus = ([[coin, iv]] + focus)[:6]
        S.kv_set(conn, "chart_focus", focus, "human:dashboard", log=False)
    return coin, iv
