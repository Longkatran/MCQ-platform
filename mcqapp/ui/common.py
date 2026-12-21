from __future__ import annotations

import os

import streamlit as st

from .. import db

# Màu theo bộ palette tham chiếu (đã kiểm định cho người mù màu)
BLUE = "#257de0"
GRID = "rgba(128,128,128,0.18)"
MASTERY_COLORS = {"Chưa làm": "#c9c9c9", "Đang học": "#9dc8f7", "Đang nhớ": "#519ced", "Thành thạo": "#1757ac"}
STATUS_ICON = {
    "Cần cải thiện": "🔴",
    "Cần ôn tập": "🟠",
    "Chưa luyện": "⚪",
    "Đang luyện": "🔵",
    "Khá": "🟢",
    "Vững": "✅",
}


@st.cache_resource
def get_conn():
    return db.connect(os.environ.get("MCQ_DB", db.DEFAULT_DB))


def book_filter_sidebar(conn) -> list[int] | None:
    """Bộ lọc sách dùng chung ở thanh bên. Trả về None nếu chọn tất cả."""
    books = db.list_books(conn)
    if not books:
        return None
    options = {b["id"]: f"{b['title']} ({b['n_questions']} câu)" for b in books}
    chosen = st.sidebar.multiselect(
        "Sách", list(options), format_func=options.get, key="book_filter", placeholder="Tất cả sách"
    )
    return chosen or None


def pct(x) -> str:
    return "—" if x is None or x != x else f"{x:.0%}"


def style_fig(fig, height: int = 320):
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=8, t=36, b=8),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(size=13),
        hoverlabel=dict(font_size=13),
        bargap=0.35,
        barcornerradius=4,
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False)
    fig.update_yaxes(gridcolor=GRID, zeroline=False)
    return fig


def has_claude_credentials() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    from pathlib import Path

    return (Path.home() / ".config" / "anthropic").exists()
