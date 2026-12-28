"""Ứng dụng luyện trắc nghiệm từ sách. Chạy: streamlit run app.py"""
import streamlit as st

from mcqapp.ui import analytics_page, auth, bank, dashboard, import_page, practice
from mcqapp.ui.common import inject_css

st.set_page_config(page_title="Luyện trắc nghiệm", page_icon="📘", layout="wide")
inject_css()

if not auth.require_login():
    st.stop()

pages = {
    "dashboard": st.Page(dashboard.render, title="Tổng quan", icon="📊", default=True),
    "practice": st.Page(practice.render, title="Luyện tập", icon="✍️", url_path="luyen-tap"),
    "analytics": st.Page(analytics_page.render, title="Phân tích", icon="🔎", url_path="phan-tich"),
    "bank": st.Page(bank.render, title="Ngân hàng câu hỏi", icon="📚", url_path="ngan-hang"),
    "import": st.Page(import_page.render, title="Nhập sách", icon="📥", url_path="nhap-sach"),
}
st.session_state["_pages"] = pages
st.navigation(list(pages.values())).run()
