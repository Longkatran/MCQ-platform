"""Đăng nhập bằng mật khẩu để chỉ chủ sở hữu dùng được ứng dụng.

Mật khẩu đặt qua biến môi trường / secret `APP_PASSWORD`:
- Streamlit Community Cloud: App settings → Secrets → `APP_PASSWORD = "..."`
- Trên máy: file `.streamlit/secrets.toml` (đã bị .gitignore) hoặc biến môi trường.
Không đặt mật khẩu thì ứng dụng mở tự do (tiện khi chạy trên máy riêng) và hiện cảnh báo.
"""
from __future__ import annotations

import hmac
import os
import time

import streamlit as st

MAX_ATTEMPTS = 5
LOCK_SECONDS = 60


def configured_password() -> str | None:
    pw = os.environ.get("APP_PASSWORD")
    if pw:
        return pw
    try:
        pw = st.secrets.get("APP_PASSWORD")
    except Exception:  # không có file secrets
        pw = None
    return str(pw) if pw else None


def password_matches(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode(), expected.encode())


def require_login() -> bool:
    """Trả về True nếu được phép vào app. Nếu chưa đăng nhập thì vẽ form đăng nhập và trả về False."""
    expected = configured_password()
    if expected is None:
        st.sidebar.warning("No password set (APP_PASSWORD): anyone with the link can open the app.", icon="🔓")
        return True
    if st.session_state.get("authenticated"):
        if st.sidebar.button("Log out", icon="🔒"):
            st.session_state.clear()
            st.rerun()
        return True

    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.title("📘 MCQ Practice")
        locked_until = st.session_state.get("locked_until", 0)
        if time.time() < locked_until:
            st.error(f"Too many wrong attempts. Try again in {int(locked_until - time.time()) + 1} seconds.")
            return False
        with st.form("login"):
            pw = st.text_input("Password", type="password")
            ok = st.form_submit_button("Log in", type="primary", width="stretch")
        if ok:
            if password_matches(pw, expected):
                st.session_state["authenticated"] = True
                st.session_state.pop("failed", None)
                st.rerun()
            time.sleep(1)  # làm chậm việc dò mật khẩu
            failed = st.session_state.get("failed", 0) + 1
            st.session_state["failed"] = failed
            if failed >= MAX_ATTEMPTS:
                st.session_state["locked_until"] = time.time() + LOCK_SECONDS
                st.session_state["failed"] = 0
            st.error("Wrong password.")
    return False
