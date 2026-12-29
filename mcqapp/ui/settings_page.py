"""⚙️ Settings: API keys for the AI features."""
from __future__ import annotations

import streamlit as st

from .. import db
from . import ai_keys
from .common import get_conn


def render() -> None:
    conn = get_conn()
    st.title("⚙️ Settings")
    st.subheader("🔑 AI keys")
    st.markdown(
        "An API key lets the app write **🧠 Explain it simply** notes: the core idea, why each option is right or "
        "wrong, the exam trap, a memory hook and how to apply it at work. You only need **one** key."
    )
    c1, c2 = st.columns(2)
    with c1, st.container(border=True):
        _key_box(conn, "gemini", "Gemini (Google) — free",
                 "1. Open **aistudio.google.com** and sign in with Google.  \n"
                 "2. Click **Get API key → Create API key** and copy it (starts with `AIza`).  \n"
                 "Free, no card needed. Limits: a number of requests per minute and per day — fine for explaining "
                 "questions one at a time. On the free tier Google may use what you send to improve its products.")
    with c2, st.container(border=True):
        _key_box(conn, "claude", "Claude (Anthropic) — paid",
                 "1. Open **console.anthropic.com** (a separate account from claude.ai).  \n"
                 "2. Add credit under **Billing**, then **API keys → Create key** (starts with `sk-ant-`).  \n"
                 "Best explanations, about $0.02 per question. Also needed for 🗂 Topics and reading books with AI.")

    have = [p for p in ai_keys.PROVIDERS if ai_keys.key_source(conn, p)[0]]
    if len(have) == 2:
        cur = ai_keys.notes_provider(conn)
        choice = st.radio("Use for 🧠 study notes", have, index=have.index(cur), format_func=ai_keys.PROVIDERS.get,
                          horizontal=True)
        if choice != cur:
            db.set_setting(conn, "ai_provider", choice)
            st.rerun()
    if "gemini" in have:
        cur = ai_keys.gemini_model(conn)
        opts = list(ai_keys.GEMINI_MODELS) + ([cur] if cur not in ai_keys.GEMINI_MODELS else [])
        m = st.selectbox("Gemini model", opts, index=opts.index(cur), format_func=lambda x: ai_keys.GEMINI_MODELS.get(x, x))
        if m != cur:
            db.set_setting(conn, "gemini_model", m)
            st.rerun()
    st.caption("Keys typed here are saved in the app's database (so they survive restarts) and are only used to call "
               "Google or Anthropic. Anyone who can open your database can read them; if you prefer, put "
               "`GEMINI_API_KEY` or `ANTHROPIC_API_KEY` in Streamlit **Secrets** instead — Secrets take priority.")


def _key_box(conn, provider: str, title: str, how: str) -> None:
    st.markdown(f"**{title}**")
    key, source = ai_keys.key_source(conn, provider)
    if source == "secrets":
        st.success(f"Key set in Streamlit Secrets ({ai_keys.mask(key)}).")
        _test_button(conn, provider)
        return
    if key:
        st.success(f"Key saved: {ai_keys.mask(key)}")
        c = st.columns(2)
        with c[0]:
            _test_button(conn, provider)
        if c[1].button("🗑 Remove key", key=f"rm_{provider}"):
            db.set_setting(conn, f"{provider}_api_key", "")
            st.rerun()
        return
    with st.expander("How to get a key", expanded=False):
        st.markdown(how)
    with st.form(f"form_{provider}", clear_on_submit=True):
        new = st.text_input("Paste your API key", type="password", key=f"in_{provider}",
                            placeholder="AIza..." if provider == "gemini" else "sk-ant-...")
        if st.form_submit_button("Save key", type="primary"):
            new = new.strip()
            if len(new) < 20:
                st.error("That doesn't look like a full API key.")
            else:
                db.set_setting(conn, f"{provider}_api_key", new)
                if not db.get_setting(conn, "ai_provider"):
                    db.set_setting(conn, "ai_provider", provider)
                st.session_state[f"test_{provider}"] = True  # kiểm tra ngay sau khi lưu
                st.rerun()


def _test_button(conn, provider: str) -> None:
    if st.button("✅ Test key", key=f"test_btn_{provider}") or st.session_state.pop(f"test_{provider}", False):
        with st.spinner("Checking..."):
            err = check_key(conn, provider)
        if err:
            st.error(err)
        else:
            st.toast("The key works.", icon="✅")
            st.success("The key works.")


def check_key(conn, provider: str) -> str | None:
    """None if the key works, else a short message."""
    key = ai_keys.key_source(conn, provider)[0]
    try:
        if provider == "gemini":
            from ..gemini import GeminiClient

            GeminiClient(key, ai_keys.gemini_model(conn)).check()
        else:
            import anthropic

            anthropic.Anthropic(api_key=key).models.list(limit=1)
    except Exception as e:
        msg = str(e)
        if "401" in msg or "authentication" in msg.lower() or "invalid x-api-key" in msg.lower():
            return "Anthropic did not accept this key. Check that you copied all of it."
        return f"The key did not work: {msg[:300]}"
    return None
