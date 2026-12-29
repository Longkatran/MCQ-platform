"""API keys for the AI features: from Streamlit Secrets / environment, or typed into ⚙️ Settings.

Keys typed in Settings are saved in the app's own database (settings table) so they survive restarts.
"""
from __future__ import annotations

import os

import streamlit as st

from .. import db
from ..gemini import DEFAULT_MODEL as GEMINI_DEFAULT

PROVIDERS = {"claude": "Claude (Anthropic) — paid, best explanations",
             "gemini": "Gemini (Google) — free tier available"}
GEMINI_MODELS = {"gemini-2.5-flash": "Gemini 2.5 Flash — fast, generous free tier",
                 "gemini-2.5-pro": "Gemini 2.5 Pro — stronger, smaller free limit"}


def _secret(name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    try:
        return st.secrets.get(name)
    except Exception:
        return None


def key_source(conn, provider: str) -> tuple[str | None, str]:
    """(key, where it came from: 'secrets' / 'settings' / '')."""
    name = "ANTHROPIC_API_KEY" if provider == "claude" else "GEMINI_API_KEY"
    if _secret(name):
        return _secret(name), "secrets"
    k = db.get_setting(conn, f"{provider}_api_key")
    return (k, "settings") if k else (None, "")


def anthropic_key(conn) -> str | None:
    return key_source(conn, "claude")[0]


def notes_provider(conn) -> str | None:
    """Which AI writes study notes: the one chosen in Settings if it has a key, else whichever has a key."""
    chosen = db.get_setting(conn, "ai_provider")
    have = [p for p in PROVIDERS if key_source(conn, p)[0]]
    if chosen in have:
        return chosen
    return have[0] if have else None


def gemini_model(conn) -> str:
    return db.get_setting(conn, "gemini_model") or GEMINI_DEFAULT


def claude_client(conn):
    import anthropic

    key = anthropic_key(conn)
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def notes_client(conn):
    """(client, model, provider) for study notes, or (None, None, None) when no key is set."""
    from .. import insights
    from ..gemini import GeminiClient

    p = notes_provider(conn)
    if p == "gemini":
        return GeminiClient(key_source(conn, "gemini")[0], gemini_model(conn)), gemini_model(conn), p
    if p == "claude":
        return claude_client(conn), st.session_state.get("notes_model", insights.DEFAULT_MODEL), p
    return None, None, None


def mask(key: str) -> str:
    return f"{key[:7]}…{key[-4:]}" if len(key) > 14 else "••••"


def no_key_hint(claude_only: bool = False) -> None:
    what = "a Claude API key" if claude_only else "an API key (Claude, or Gemini for free)"
    st.caption(f"🔑 This needs {what}.")
    page = st.session_state.get("_pages", {}).get("settings")
    if page is not None:
        st.page_link(page, label="Add a key in ⚙️ Settings", icon="🔑")
