"""'Explain it simply' study notes: on-demand panel and bulk generation."""
from __future__ import annotations

import os

import streamlit as st

from .. import db, insights

MODELS = {
    "claude-opus-5-5": "Claude Opus 5.5 — best explanations",
    "claude-sonnet-5-5": "Claude Sonnet 5.5 — about half the cost",
}


def notes_language() -> str:
    """Sidebar setting shared by all pages: language of the study notes."""
    return st.sidebar.radio(
        "Study notes language", list(insights.LANGUAGES), format_func=insights.LANGUAGES.get,
        key="notes_lang", horizontal=True,
    )


def _api_key() -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key
    try:
        return st.secrets.get("ANTHROPIC_API_KEY")
    except Exception:
        return None


def _client():
    import anthropic

    key = _api_key()
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def _credentials_hint() -> None:
    st.caption(
        "🧠 Study notes need an Anthropic API key: add `ANTHROPIC_API_KEY = \"sk-ant-...\"` to the app's "
        "**Secrets** (Streamlit: ⋮ → Settings → Secrets), then reload."
    )


def render_notes(notes: dict, answer: list[str]) -> None:
    st.markdown(f"**💡 Core concept** — {notes['core_concept']}")
    st.markdown(f"**✅ Why {', '.join(answer)} is right** — {notes['why_correct']}")
    if notes.get("why_others_wrong"):
        lines = "\n".join(f"- **{w['label']}** — {w['reason']}" for w in notes["why_others_wrong"])
        st.markdown(f"**❌ Why the others are wrong**\n{lines}")
    st.markdown(f"**⚠️ Exam trap** — {notes['exam_trap']}")
    st.markdown(f"**🧷 Memory hook**\n> {notes['memory_hook']}")
    st.markdown(f"**🏢 Apply it at work** — {notes['apply_at_work']}")
    st.markdown(f"**📏 Rule of thumb** — {notes['rule_of_thumb']}")


def notes_panel(conn, q: dict, key: str, language: str) -> None:
    """Show cached study notes for a question, or a button to generate them."""
    if not q.get("answer"):
        return
    notes = db.get_insight(conn, q["id"], language)
    if notes is None:
        if not (_api_key() or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
            _credentials_hint()
            return
        if not st.button("🧠 Explain it simply", key=f"insight_{key}",
                         help="Plain-language notes based on the book's answer: concept, trap, memory hook, how to apply"):
            return
        with st.spinner("Writing study notes (10–30 seconds)..."):
            try:
                model = st.session_state.get("notes_model", insights.DEFAULT_MODEL)
                notes = insights.generate(_client(), q, language, model)
            except Exception as e:
                st.error(f"Could not create study notes: {e}")
                return
        db.save_insight(conn, q["id"], language, notes, model)
        st.rerun()  # hiện bản đã lưu, ẩn nút tạo
    with st.container(border=True):
        render_notes(notes, q["answer"])
        if st.button("↻ Rewrite", key=f"insight_redo_{key}", help="Discard these notes and write new ones"):
            db.delete_insight(conn, q["id"], language)
            st.rerun()


def bulk_panel(conn, book_ids) -> None:
    """Generate study notes for many questions at once."""
    st.markdown(
        "Create **🧠 study notes** for many questions at once, so they are ready while you practise. "
        "Notes are saved, so each question is only paid for once per language."
    )
    if not (_api_key() or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        _credentials_hint()
        return
    language = st.session_state.get("notes_lang", "en")
    c = st.columns([2, 2])
    chapters = c[0].multiselect("Chapters", db.chapters(conn, book_ids), placeholder="All chapters", key="bulk_ch")
    model = c[1].selectbox("Model", list(MODELS), format_func=MODELS.get, key="notes_model")
    todo = db.questions_without_insight(conn, language, book_ids, chapters or None)
    cost = insights.estimate_cost(len(todo))
    if model != insights.DEFAULT_MODEL:
        cost = round(cost / 2, 2)
    st.info(f"{len(todo)} questions have no {insights.LANGUAGES[language]} notes yet. "
            f"Estimated cost: about **${cost}**. Keep this tab open while it runs.")
    if not todo or not st.button(f"🧠 Create notes for {len(todo)} questions", type="primary"):
        return
    bar = st.progress(0.0, "Starting...")
    ok = failed = 0
    client = _client()
    for qid, notes, err in insights.generate_many(
        client, todo, language, model,
        on_progress=lambda i, n: bar.progress(i / n, f"Writing notes: {i}/{n}"),
    ):
        if notes:
            db.save_insight(conn, qid, language, notes, model)
            ok += 1
        else:
            failed += 1
    bar.empty()
    st.success(f"Created notes for {ok} questions." + (f" {failed} failed — run again to retry them." if failed else ""))
