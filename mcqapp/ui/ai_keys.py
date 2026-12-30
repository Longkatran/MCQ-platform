"""API keys for the AI features, for many providers: from Streamlit Secrets / environment, or typed into ⚙️ Settings.

Keys typed in Settings are saved in the app's own database (settings table, never in backups).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import streamlit as st

from .. import db


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    secret: str  # tên trong Streamlit Secrets / biến môi trường
    kind: str  # "claude" | "gemini" | "openai" (chuẩn API kiểu OpenAI)
    base_url: str = ""
    model: str = ""  # gợi ý; sau khi Test key sẽ chọn từ danh sách thật
    note: str = ""
    get_key: str = ""
    prefix: str = ""
    badge: str = ""  # nhãn hiện cạnh tên: nên dùng / miễn phí / trả phí


PROVIDERS: dict[str, Provider] = {p.id: p for p in [
    Provider("gemini", "Google Gemini", "GEMINI_API_KEY", "gemini", model="gemini-2.5-flash",
             note="Free, no card needed. Good explanations, writes Vietnamese well. Daily limits.", get_key="aistudio.google.com → Get API key", prefix="AIza", badge="⭐ Recommended · 🆓 Free"),
    Provider("groq", "Groq", "GROQ_API_KEY", "openai", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile",
             note="Free tier, very fast. Open models: explanations a little less precise.", get_key="console.groq.com → API Keys", prefix="gsk_", badge="🆓 Free"),
    Provider("mistral", "Mistral", "MISTRAL_API_KEY", "openai", "https://api.mistral.ai/v1", "mistral-small-latest",
             note="Free tier (needs phone verification).", get_key="console.mistral.ai → API Keys", badge="🆓 Free"),
    Provider("openrouter", "OpenRouter", "OPENROUTER_API_KEY", "openai", "https://openrouter.ai/api/v1",
             "openrouter/auto", note="One key for hundreds of models; some are free (names end in “:free”).",
             get_key="openrouter.ai → Keys", prefix="sk-or-", badge="🆓 Free models"),
    Provider("claude", "Anthropic Claude", "ANTHROPIC_API_KEY", "claude", model="claude-opus-5-6",
             note="Paid. Best explanations; also needed for 🗂 Topics and reading books with AI.",
             get_key="console.anthropic.com → API keys", prefix="sk-ant-", badge="💲 Paid · best quality"),
    Provider("deepseek", "DeepSeek", "DEEPSEEK_API_KEY", "openai", "https://api.deepseek.com/v1", "deepseek-chat",
             note="Paid, very cheap.", get_key="platform.deepseek.com → API keys", prefix="sk-", badge="💲 Paid · very cheap"),
    Provider("openai", "OpenAI (ChatGPT)", "OPENAI_API_KEY", "openai", "https://api.openai.com/v1", "gpt-4o-mini",
             note="Paid.", get_key="platform.openai.com → API keys", prefix="sk-", badge="💲 Paid"),
    Provider("xai", "xAI Grok", "XAI_API_KEY", "openai", "https://api.x.ai/v1", "grok-3-mini",
             note="Paid.", get_key="console.x.ai → API Keys", prefix="xai-", badge="💲 Paid"),
    Provider("custom", "Other (OpenAI-compatible)", "CUSTOM_LLM_API_KEY", "openai",
             note="Any service with an OpenAI-style API (Together, Fireworks, Perplexity, a local server...). "
                  "Enter its base URL, e.g. https://api.together.xyz/v1",
             get_key="your provider's dashboard", badge="⚙️ Advanced"),
]}


def _secret(name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    try:
        return st.secrets.get(name)
    except Exception:
        return None


def key_source(conn, provider: str) -> tuple[str | None, str]:
    """(key, where it came from: 'secrets' / 'settings' / '')."""
    p = PROVIDERS[provider]
    if _secret(p.secret):
        return _secret(p.secret), "secrets"
    k = db.get_setting(conn, f"{provider}_api_key")
    return (k, "settings") if k else (None, "")


def configured(conn) -> list[str]:
    return [p for p in PROVIDERS if key_source(conn, p)[0]]


def anthropic_key(conn) -> str | None:
    return key_source(conn, "claude")[0]


def notes_provider(conn) -> str | None:
    """Which AI writes study notes: the one chosen in Settings if it has a key, else the first with a key."""
    chosen = db.get_setting(conn, "ai_provider")
    have = configured(conn)
    if chosen in have:
        return chosen
    return have[0] if have else None


def model_for(conn, provider: str) -> str:
    return db.get_setting(conn, f"{provider}_model") or PROVIDERS[provider].model


def base_url_for(conn, provider: str) -> str:
    p = PROVIDERS[provider]
    return (_secret("CUSTOM_LLM_BASE_URL") if provider == "custom" else None) or \
        db.get_setting(conn, f"{provider}_base_url") or p.base_url


def gemini_model(conn) -> str:
    return model_for(conn, "gemini")


def claude_client(conn):
    import anthropic

    key = anthropic_key(conn)
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def client_for(conn, provider: str):
    """An API client for this provider (for study notes and key checks)."""
    from ..gemini import GeminiClient
    from ..openai_compat import OpenAICompatClient

    p = PROVIDERS[provider]
    key = key_source(conn, provider)[0]
    if p.kind == "claude":
        return claude_client(conn)
    if p.kind == "gemini":
        return GeminiClient(key, model_for(conn, provider))
    headers = {"HTTP-Referer": "https://streamlit.app", "X-Title": "MCQ Practice"} if provider == "openrouter" else {}
    return OpenAICompatClient(base_url_for(conn, provider), key, model_for(conn, provider), p.name, headers=headers)


def client_for_model(conn, provider: str, model: str):
    """Như client_for, nhưng dùng model khác cho một lần gọi (không lưu)."""
    c = client_for(conn, provider)
    c.model = model
    return c


def list_models(conn, provider: str) -> list[str]:
    c = client_for(conn, provider)
    if PROVIDERS[provider].kind == "claude":
        return sorted(m.id for m in c.models.list(limit=100))
    return c.list_models()


# Ưu tiên khi tự chọn model (model đặt sẵn đã ngừng): mẫu tên theo thứ tự ưu tiên của từng nhà cung cấp
_PREFER = {
    "gemini": [r"^gemini-[\d.]+-flash$", r"^gemini-[\d.]+-flash(-latest)?$", r"^gemini-flash-latest$",
               r"^gemini-[\d.]+-pro$", r"flash", r"gemini"],
    "openai": [r"^gpt-[\d.]+-mini$", r"^gpt-[\d.o]+-mini$", r"^gpt-[\d.]+$", r"^gpt-"],
    "groq": [r"llama.*70b.*versatile", r"70b", r"llama"],
    "mistral": [r"^mistral-small-latest$", r"^mistral-medium-latest$", r"latest$"],
    "deepseek": [r"^deepseek-chat$", r"chat"],
    "xai": [r"^grok-[\d.]+-mini$", r"^grok-[\d.]+$", r"grok"],
    "openrouter": [r"^openrouter/auto$", r":free$"],
    "claude": [r"^claude-opus", r"^claude-sonnet", r"^claude"],
}
_SKIP = r"(embed|tts|audio|image|vision-only|whisper|guard|moderation|aqa|imagen|veo|lite|preview|exp|realtime|search|transcribe|dall-e|babbage|davinci)"


def pick_model(pid: str, models: list[str]) -> str | None:
    """Model nên dùng trong danh sách model thật của khoá: bản mới nhất theo thứ tự ưu tiên."""
    import re

    def ver(m):  # "gemini-3.1-flash" → (3, 1): số phiên bản lớn hơn = mới hơn
        return tuple(int(x) for x in re.findall(r"\d+", m.split("/")[-1])[:3])

    cands = [m for m in models if not re.search(_SKIP, m, re.I)] or models
    for pat in _PREFER.get(pid, []):
        hit = [m for m in cands if re.search(pat, m.split("/")[-1] if pid != "openrouter" else m, re.I)]
        if hit:
            return max(hit, key=ver)
    return cands[0] if cands else None


def repair_model(conn, pid: str) -> str | None:
    """Model đang đặt không còn: lấy danh sách model thật, chọn model phù hợp và lưu lại. Trả về tên mới."""
    try:
        new = pick_model(pid, list_models(conn, pid))
    except Exception:
        return None
    if new and new != model_for(conn, pid):
        db.set_setting(conn, f"{pid}_model", new)
        return new
    return None


def notes_client(conn):
    """(client, model, provider) for study notes, or (None, None, None) when no key is set."""

    p = notes_provider(conn)
    if p is None:
        return None, None, None
    if p == "claude":
        return claude_client(conn), st.session_state.get("notes_model", model_for(conn, "claude")), p
    return client_for(conn, p), model_for(conn, p), p


def label(pid: str) -> str:
    p = PROVIDERS[pid]
    return f"{p.name}  [{p.badge}]" if p.badge else p.name


def mask(key: str) -> str:
    return f"{key[:7]}…{key[-4:]}" if len(key) > 14 else "••••"


def no_key_hint(claude_only: bool = False) -> None:
    what = "a Claude API key" if claude_only else "an AI API key (Gemini and Groq have free tiers)"
    st.caption(f"🔑 This needs {what}.")
    page = st.session_state.get("_pages", {}).get("settings")
    if page is not None:
        st.page_link(page, label="Add a key in ⚙️ Settings", icon="🔑")
