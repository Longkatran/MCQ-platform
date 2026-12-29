"""MCQ practice app built from your books. Run: streamlit run app.py"""
import streamlit as st

from mcqapp.ui import analytics_page, auth, bank, dashboard, flashcards, import_page, mock_exam, practice, settings_page
from mcqapp.ui.common import current_theme, get_conn, inject_css, storage_badge, theme_toggle

st.set_page_config(page_title="MCQ Practice", page_icon="📘", layout="wide")
_conn = get_conn()
_theme = current_theme(_conn)
inject_css(_theme)

if not auth.require_login():
    st.stop()
storage_badge()
theme_toggle(_conn, _theme)

pages = {
    "dashboard": st.Page(dashboard.render, title="Dashboard", icon="📊", default=True),
    "practice": st.Page(practice.render, title="Practice", icon="✍️", url_path="practice"),
    "mock": st.Page(mock_exam.render, title="Mock exam", icon="📝", url_path="mock-exam"),
    "cards": st.Page(flashcards.render, title="Flashcards", icon="🃏", url_path="flashcards"),
    "analytics": st.Page(analytics_page.render, title="Analytics", icon="🔎", url_path="analytics"),
    "bank": st.Page(bank.render, title="Question bank", icon="📚", url_path="bank"),
    "import": st.Page(import_page.render, title="Import a book", icon="📥", url_path="import"),
    "settings": st.Page(settings_page.render, title="Settings", icon="⚙️", url_path="settings"),
}
st.session_state["_pages"] = pages
st.navigation(list(pages.values())).run()
