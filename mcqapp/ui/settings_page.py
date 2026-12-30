"""⚙️ Settings: API keys for the AI features, for any provider."""
from __future__ import annotations

import streamlit as st

from .. import db
from . import ai_keys
from .ai_keys import PROVIDERS
from .common import get_conn


def render() -> None:
    conn = get_conn()
    st.title("⚙️ Settings")
    st.subheader("🔑 AI providers")
    st.markdown(
        "An API key lets the app write **🧠 Explain it simply** notes: the core idea, why each option is right or "
        "wrong, the exam trap, a memory hook and how to apply it at work. **One key from any provider is enough.** "
        "Not sure? Use **Google Gemini** — it's free and works well (marked ⭐ below)."
    )
    have = ai_keys.configured(conn)
    if have:
        cur = ai_keys.notes_provider(conn)
        if len(have) > 1:
            choice = st.radio("Use for 🧠 study notes", have, index=have.index(cur),
                              format_func=ai_keys.label, horizontal=True)
            if choice != cur:
                db.set_setting(conn, "ai_provider", choice)
                st.rerun()
        for p in have:
            _provider_card(conn, p, active=(p == cur))
    else:
        st.info("No AI key yet. Add one below.")

    st.subheader("➕ Add a provider")
    missing = [p for p in PROVIDERS if p not in have]
    if not missing:
        st.caption("Every provider already has a key.")
    else:
        _add_form(conn, missing)

    with st.expander("Prefer Streamlit Secrets? Use these names"):
        st.markdown("Secrets take priority over keys saved here. Add a line like `GEMINI_API_KEY = \"...\"`:")
        st.table([{"Provider": p.name, "Secret name": p.secret} for p in PROVIDERS.values()]
                 + [{"Provider": "Other: its base URL", "Secret name": "CUSTOM_LLM_BASE_URL"}])
    st.caption("Keys typed here are saved in the app's database (so they survive restarts), are never put in backup "
               "files, and are only sent to the provider they belong to.")


def _provider_card(conn, pid: str, active: bool) -> None:
    p = PROVIDERS[pid]
    key, source = ai_keys.key_source(conn, pid)
    with st.container(border=True):
        top = st.columns([3, 2])
        top[0].markdown(f"**{p.name}** `{p.badge}`" + (" · ✅ used for study notes" if active else ""))
        top[1].caption(f"Key {ai_keys.mask(key)} · " + ("from Secrets" if source == "secrets" else "saved in app"))
        models = st.session_state.get(f"models_{pid}")
        cur = ai_keys.model_for(conn, pid)
        c = st.columns([3, 1, 1])
        if models:
            opts = models if cur in models else [cur] + models
            m = c[0].selectbox("Model", opts, index=opts.index(cur), key=f"model_{pid}")
        else:
            m = c[0].text_input("Model", cur, key=f"model_txt_{pid}",
                                help="Click “Test key” to load the list of models this key can use.").strip()
        if m and m != cur:
            db.set_setting(conn, f"{pid}_model", m)
            st.rerun()
        c[1].write("")
        test = c[1].button("✅ Test key", key=f"test_{pid}") or st.session_state.pop(f"autotest_{pid}", False)
        c[2].write("")
        if source == "settings" and c[2].button("🗑 Remove", key=f"rm_{pid}"):
            for k in ("api_key", "model", "base_url"):
                db.set_setting(conn, f"{pid}_{k}", "")
            st.session_state.pop(f"models_{pid}", None)
            st.rerun()
        if test:
            with st.spinner("Checking the key..."):
                try:
                    found = ai_keys.list_models(conn, pid)
                except Exception as e:
                    st.error(_friendly(p, e))
                    return
            st.session_state[f"models_{pid}"] = found
            msg = f"✅ The key works. {len(found)} models available — choose one in the Model box."
            if found and cur not in found:  # model đặt sẵn đã ngừng hoặc không có với khoá này → tự chọn
                new = ai_keys.pick_model(pid, found)
                if new:
                    db.set_setting(conn, f"{pid}_model", new)
                    msg += f" Picked **{new}** for you (“{cur}” is not available)."
                    st.session_state[f"ok_{pid}"] = msg
                    st.rerun()
            if not models and found:  # vẽ lại để ô Model thành danh sách chọn; giữ thông báo qua lần vẽ lại
                st.session_state[f"ok_{pid}"] = msg
                st.rerun()
            st.success(msg)
        elif st.session_state.get(f"ok_{pid}"):
            st.success(st.session_state.pop(f"ok_{pid}"))


def _add_form(conn, missing: list[str]) -> None:
    pid = st.selectbox("Provider", missing, format_func=ai_keys.label, key="add_provider",
                       help="Sorted with the best free choice first.")
    p = PROVIDERS[pid]
    st.markdown(f"`{p.badge}` {p.note}")
    if pid == "gemini":
        st.success("**Start here.** Gemini is free, explains well and handles Vietnamese — the best fit for most "
                   "people. Note: on the free tier Google may use what you send to improve its products.", icon="⭐")
    st.caption(f"Get a key: **{p.get_key}**" + (f" (starts with `{p.prefix}`)" if p.prefix else ""))
    with st.form("add_key", clear_on_submit=True):
        base = st.text_input("Base URL", placeholder="https://api.example.com/v1") if pid == "custom" else ""
        model = st.text_input("Model name", placeholder="e.g. meta-llama/Llama-3.3-70B-Instruct-Turbo") \
            if pid == "custom" else ""
        key = st.text_input("API key", type="password", placeholder=f"{p.prefix}..." if p.prefix else "")
        if st.form_submit_button("Save key", type="primary"):
            key = key.strip()
            if len(key) < 16:
                st.error("That doesn't look like a full API key.")
                return
            if pid == "custom" and not base.strip().startswith("http"):
                st.error("Enter the provider's base URL, starting with https://")
                return
            db.set_setting(conn, f"{pid}_api_key", key)
            if base:
                db.set_setting(conn, f"{pid}_base_url", base.strip())
            if model:
                db.set_setting(conn, f"{pid}_model", model.strip())
            if not ai_keys.configured(conn) or not db.get_setting(conn, "ai_provider"):
                db.set_setting(conn, "ai_provider", pid)
            st.session_state[f"autotest_{pid}"] = True  # kiểm tra khoá ngay sau khi lưu
            st.rerun()


def _friendly(p, e: Exception) -> str:
    msg = str(e)
    low = msg.lower()
    if "401" in msg or "authentication" in low or "invalid x-api-key" in low or "did not accept" in low:
        return f"{p.name} did not accept this key. Check that you copied all of it."
    return f"The key did not work: {msg[:300]}"
