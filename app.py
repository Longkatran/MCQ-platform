"""MCQ practice app built from your books. Run: streamlit run app.py"""
import streamlit as st

from mcqapp.ui import analytics_page, auth, bank, dashboard, import_page, practice
from mcqapp.ui.common import inject_css, storage_badge

st.set_page_config(page_title="MCQ Practice", page_icon="📘", layout="wide")
inject_css()

if not auth.require_login():
    st.stop()
storage_badge()

pages = {
    "dashboard": st.Page(dashboard.render, title="Dashboard", icon="📊", default=True),
    "practice": st.Page(practice.render, title="Practice", icon="✍️", url_path="practice"),
    "analytics": st.Page(analytics_page.render, title="Analytics", icon="🔎", url_path="analytics"),
    "bank": st.Page(bank.render, title="Question bank", icon="📚", url_path="bank"),
    "import": st.Page(import_page.render, title="Import a book", icon="📥", url_path="import"),
}
st.session_state["_pages"] = pages
st.navigation(list(pages.values())).run()
