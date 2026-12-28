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


APP_CSS = """
<style>
/* Ẩn các phần mặc định của Streamlit: nút Deploy, menu ⋮, chân trang */
[data-testid="stAppDeployButton"], [data-testid="stMainMenu"], footer { display: none !important; }

/* Khung kéo thả file sách: to, rõ ràng, tiếng Việt */
[data-testid="stFileUploaderDropzone"] {
  min-height: 190px; padding: 28px 20px; border: 2px dashed #9dc8f7; border-radius: 16px;
  background: #f5f9ff; display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 14px; text-align: center; transition: background .15s, border-color .15s;
}
[data-testid="stFileUploaderDropzone"]:hover { border-color: #257de0; background: #eaf3ff; }
[data-testid="stFileUploaderDropzoneInstructions"] { order: -1; }
/* Đã chọn file: thu gọn khung, chỉ còn dòng tên file */
[data-testid="stFileUploaderDropzone"]:has([data-testid="stFileChips"]) {
  min-height: 0; padding: 12px 18px; flex-direction: row; justify-content: flex-start; border-style: solid;
}
[data-testid="stFileUploaderDropzoneInstructions"] > div::before {
  content: "📚"; display: block; font-size: 2.6rem; line-height: 1.2;
}
[data-testid="stFileUploaderDropzoneInstructions"] > div > span { font-size: 0; }
[data-testid="stFileUploaderDropzoneInstructions"] > div > span::before {
  content: "Kéo thả file sách vào đây"; display: block; font-size: 1.15rem; font-weight: 600; color: #1757ac;
}
[data-testid="stFileUploaderDropzoneInstructions"] > div > span::after {
  content: "PDF (kể cả bản scan), Word, TXT hoặc JSON · tối đa 300 MB"; display: block;
  font-size: .85rem; color: #666; margin-top: 4px;
}
[data-testid="stFileUploaderDropzone"] button p { font-size: 0; }
[data-testid="stFileUploaderDropzone"] button p::after { content: "Chọn file từ máy"; font-size: .95rem; }
</style>
"""


def inject_css() -> None:
    st.html(APP_CSS)
