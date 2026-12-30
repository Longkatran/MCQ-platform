from __future__ import annotations

import os

import streamlit as st

from .. import db

# Màu theo bộ palette tham chiếu (đã kiểm định cho người mù màu)
BLUE = "#257de0"
GRID = "rgba(128,128,128,0.18)"
MASTERY_COLORS = {"Not seen": "#c9c9c9", "Learning": "#9dc8f7", "Remembering": "#519ced", "Mastered": "#1757ac"}
STATUS_ICON = {
    "Needs improvement": "🔴",
    "Due for revision": "🟠",
    "Not started": "⚪",
    "In progress": "🔵",
    "Good": "🟢",
    "Strong": "✅",
}


def database_url() -> str | None:
    """URL Postgres (vd Neon) từ biến môi trường hoặc Streamlit Secrets: DATABASE_URL."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        try:
            url = st.secrets.get("DATABASE_URL")
        except Exception:  # không có file secrets
            url = None
    return str(url) if url else None


def get_conn():
    return _connect(database_url() or os.environ.get("MCQ_DB", str(db.DEFAULT_DB)))


@st.cache_resource(show_spinner="Connecting to the database...")
def _connect(target: str):
    return db.connect(target)


def storage_badge() -> None:
    """Cho người dùng biết dữ liệu được lưu lâu dài hay sẽ mất khi app khởi động lại."""
    if database_url():
        st.sidebar.caption("💾 Progress is saved permanently (Postgres).")
    else:
        st.sidebar.warning(
            "Temporary storage: books and progress are lost when the app restarts or redeploys. "
            "Set `DATABASE_URL` in Secrets, or use **Backup & restore** in Question bank → Manage books.",
            icon="⚠️",
        )


def book_filter_sidebar(conn, main: bool = False) -> list[int] | None:
    """Chọn sách (ngân hàng câu hỏi), dùng chung cho mọi trang. Trả về None nếu chọn tất cả.

    main=True: hiện ngay đầu trang (Practice, Mock exam, Flashcards) thay vì ở thanh bên.
    Lựa chọn được nhớ qua các trang (kể cả khi ô chọn không được vẽ, vd lúc đang làm bài).
    """
    books = db.list_books(conn)
    if not books:
        return None
    options = {b["id"]: f"{b['title']} ({b['n_questions']} questions)" for b in books}
    # Hai ô (đầu trang / thanh bên) là hai widget riêng; lựa chọn chung nằm ở _book_ids và được chép
    # vào ô trước khi vẽ, nên chuyển trang không làm mất lựa chọn.
    key = "book_filter_main" if main else "book_filter"
    saved = [i for i in st.session_state.get("_book_ids", []) if i in options]
    st.session_state["_book_ids"] = saved
    st.session_state[key] = saved

    def _changed():
        st.session_state["_book_ids"] = st.session_state[key]

    where = st if main else st.sidebar
    chosen = where.multiselect(
        "📚 Question bank (book)" if main else "Books", list(options), format_func=options.get,
        key=key, on_change=_changed, placeholder=f"All books ({sum(b['n_questions'] for b in books)} questions)",
        help="Pick the book(s) to practise from. Leave empty to use every book.",
    )
    return chosen or None


def saved_books() -> list[int] | None:
    """Sách đã chọn, khi không vẽ ô chọn (vd đang làm bài)."""
    return st.session_state.get("_book_ids") or None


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
/* Không làm mờ cả trang khi app đang xử lý (Streamlit mặc định làm mờ phần chưa vẽ lại) */
[data-stale="true"], [data-stale="true"] * { opacity: 1 !important; transition: none !important; }

/* Ẩn các phần mặc định của Streamlit: nút Deploy, menu ⋮, chân trang */
[data-testid="stAppDeployButton"], [data-testid="stMainMenu"], footer { display: none !important; }

/* Khung kéo thả file sách: to, rõ ràng, tiếng Việt */
[data-testid="stFileUploaderDropzone"] {
  min-height: 190px; padding: 28px 20px; border: 2px dashed var(--mcq-zone-border); border-radius: 16px;
  background: var(--mcq-zone-bg); display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 14px; text-align: center; transition: background .15s, border-color .15s;
}
[data-testid="stFileUploaderDropzone"]:hover { border-color: var(--mcq-accent); background: var(--mcq-hover-bg); }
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
  content: "Drag and drop your book here"; display: block; font-size: 1.15rem; font-weight: 600; color: var(--mcq-title);
}
[data-testid="stFileUploaderDropzoneInstructions"] > div > span::after {
  content: "PDF (scanned too), EPUB, Word, TXT or JSON · up to 300 MB"; display: block;
  font-size: .85rem; color: var(--mcq-muted); margin-top: 4px;
}
.st-key-restore_zone [data-testid="stFileUploaderDropzoneInstructions"] > div::before { content: "💾"; }
.st-key-restore_zone [data-testid="stFileUploaderDropzoneInstructions"] > div > span::before { content: "Drag and drop a backup file here"; }
.st-key-restore_zone [data-testid="stFileUploaderDropzoneInstructions"] > div > span::after { content: "mcq-backup-….json downloaded from this page"; }
[data-testid="stFileUploaderDropzone"] button p { font-size: 0; }
[data-testid="stFileUploaderDropzone"] button p::after { content: "Choose a file"; font-size: .95rem; }

/* Câu hỏi khi luyện tập: phương án chữ to, mỗi phương án là một ô dễ bấm */
[class*="st-key-opts_"] [role="radiogroup"] { gap: 10px; align-items: stretch; width: 100%; }
[class*="st-key-opts_"] [role="radiogroup"] label,
[class*="st-key-opts_"] [data-testid="stCheckbox"] label {
  width: 100%; box-sizing: border-box; padding: 12px 16px; border: 1px solid var(--mcq-card-border); border-radius: 10px; background: var(--mcq-card-bg);
  transition: border-color .12s, background .12s; cursor: pointer;
}
[class*="st-key-opts_"] [role="radiogroup"] label:hover,
[class*="st-key-opts_"] [data-testid="stCheckbox"] label:hover { border-color: var(--mcq-accent); background: var(--mcq-zone-bg); }
[class*="st-key-opts_"] [role="radiogroup"] label:has(input:checked),
[class*="st-key-opts_"] [data-testid="stCheckbox"] label:has(input:checked) { border-color: var(--mcq-accent); background: var(--mcq-hover-bg); }
[class*="st-key-opts_"] label p,
[class*="st-key-feedback_"] [data-testid="stMarkdownContainer"] p { font-size: 1.15rem; line-height: 1.6; }
</style>
"""


# Màu cho các phần tự tô (khung thả file, ô phương án) theo giao diện sáng / tối
THEME_VARS = {
    "light": {"zone-border": "#9dc8f7", "zone-bg": "#f5f9ff", "accent": "#257de0", "hover-bg": "#eaf3ff",
              "title": "#1757ac", "muted": "#666666", "card-border": "#d6dbe3", "card-bg": "#ffffff"},
    "dark": {"zone-border": "#2f5d92", "zone-bg": "#18202b", "accent": "#338ced", "hover-bg": "#1d3350",
             "title": "#84b9f3", "muted": "#9c9c9c", "card-border": "#3a3f4b", "card-bg": "#1f2229"},
}


def inject_css(theme: str = "light") -> None:
    variables = "".join(f"--mcq-{k}: {v};" for k, v in THEME_VARS.get(theme, THEME_VARS["light"]).items())
    st.html(f"<style>:root {{ {variables} }}</style>" + APP_CSS)


def current_theme(conn) -> str:
    """Áp dụng giao diện sáng/tối đã lưu (lưu trong database để giữ qua các lần tải lại trang)."""
    theme = db.get_setting(conn, "theme", "light")
    if st._config.get_option("theme.base") != theme:
        st._config.set_option("theme.base", theme)
        st.rerun()
    return theme


def theme_toggle(conn, theme: str) -> None:
    dark = st.sidebar.toggle("🌙 Dark mode", value=theme == "dark", key="dark_mode")
    want = "dark" if dark else "light"
    if want != theme:
        db.set_setting(conn, "theme", want)
        st._config.set_option("theme.base", want)
        st.rerun()


# Lý do "cần kiểm tra" của dữ liệu cũ được lưu bằng tiếng Việt: dịch khi hiển thị
_OLD_REASONS = [
    (r"Độ tin cậy OCR thấp \((\d+)%\)", r"Low OCR confidence (\1%)"),
    (r"Hai lần đọc chữ cái đáp án không khớp \((\S+) và (\S+)\)", r"The two reads of the answer letter disagree (\1 vs \2)"),
    (r"Bạn báo đáp án có thể sai", "You reported this answer as possibly wrong"),
    (r"Đáp án trong câu \(([^)]*)\) khác bảng đáp án \(([^)]*)\)", r"Answer in the question (\1) differs from the answer key (\2)"),
    (r"Đáp án được ghép theo thứ tự.*", "Answer matched to the answer key by order only"),
    (r"Không kiểm tra được dòng đáp án.*", "Could not check the answer line on the scanned page"),
    (r"Không định vị được chữ cái đáp án trên ảnh", "Could not locate the answer letter in the image"),
    (r"Câu nhiều đáp án: cần xem lại", "Multiple-answer question: please check"),
    (r"Đáp án lấy từ dấu \* trên trang scan", "Answer taken from a * mark on a scanned page"),
]


def english_reason(text: str) -> str:
    import re

    for pattern, repl in _OLD_REASONS:
        text = re.sub(pattern, repl, text)
    return text
