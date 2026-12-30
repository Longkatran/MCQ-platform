"""'Explain it simply' study notes: on-demand panel and bulk generation."""
from __future__ import annotations

import os

import streamlit as st

from .. import db, insights
from . import ai_keys

MODELS = {
    "claude-opus-5-6": "Claude Opus 5.6 — best explanations",
    "claude-sonnet-5-6": "Claude Sonnet 5.6 — about half the cost",
}


def notes_language() -> str:
    """Sidebar setting shared by all pages: language of the study notes (saved, so it is kept next time)."""
    from .common import get_conn

    conn = get_conn()
    langs = list(insights.LANGUAGES)
    if "notes_lang" not in st.session_state:
        saved = db.get_setting(conn, "notes_lang")
        st.session_state["notes_lang"] = saved if saved in langs else "en"

    def _save():
        db.set_setting(conn, "notes_lang", st.session_state["notes_lang"])

    return st.sidebar.radio("Study notes language", langs, format_func=insights.LANGUAGES.get,
                            key="notes_lang", horizontal=True, on_change=_save)


def _has_notes_ai(conn) -> bool:
    return ai_keys.notes_provider(conn) is not None or bool(os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def _generate_with_repair(conn, q: dict, language: str, source: dict | None = None):
    """Tạo ghi chú (hoặc dịch `source` — ghi chú đã có ở ngôn ngữ khác — nếu được truyền vào).

    Model đã bị ngừng ("not found") → tự chọn model khác; đang quá tải → dùng tạm model khác cho lần này.
    """
    def run(client, model):
        if source is not None:
            return insights.translate(client, q, source, language, model)
        return insights.generate(client, q, language, model)

    client, model, provider = ai_keys.notes_client(conn)
    try:
        return run(client or ai_keys.claude_client(conn), model or insights.DEFAULT_MODEL), model
    except insights.BusyInsightError:
        # model đang quá tải: thử một model khác cùng nhà cung cấp cho lần này (không đổi lựa chọn đã lưu)
        alt = _alternative_model(conn, provider, model)
        if not alt:
            raise
        st.toast(f"{model} is busy — using {alt} this time.", icon="⏳")
        return run(ai_keys.client_for_model(conn, provider, alt), alt), alt
    except insights.InsightError as e:
        if "not found" not in str(e).lower() or not provider:
            raise
        new = ai_keys.repair_model(conn, provider)
        if not new:
            raise
        st.toast(f"Switched to model {new} (the old one is no longer available).", icon="🔁")
        client, model, _ = ai_keys.notes_client(conn)
        return run(client, model), model


def _alternative_model(conn, provider, current):
    if not provider or provider == "claude":
        return None
    try:
        models = [m for m in ai_keys.list_models(conn, provider) if m != current]
    except Exception:
        return None
    return ai_keys.pick_model(provider, models)


HEADINGS = {
    "en": {"core": "Core concept", "right": "Why {a} is right", "others": "Why the others are wrong",
           "trap": "Exam trap", "hook": "Memory hook", "work": "Apply it at work", "rule": "Rule of thumb"},
    "vi": {"core": "Ý chính", "right": "Vì sao {a} đúng", "others": "Vì sao các đáp án khác sai",
           "trap": "Bẫy trong đề", "hook": "Mẹo ghi nhớ", "work": "Áp dụng trong công việc", "rule": "Quy tắc nhanh"},
}


def render_notes(notes: dict, answer: list[str], language: str = "en") -> None:
    h = HEADINGS.get(language, HEADINGS["en"])
    st.markdown(f"**💡 {h['core']}** — {notes['core_concept']}")
    st.markdown(f"**✅ {h['right'].format(a=', '.join(answer))}** — {notes['why_correct']}")
    if notes.get("why_others_wrong"):
        lines = "\n".join(f"- **{w['label']}** — {w['reason']}" for w in notes["why_others_wrong"])
        st.markdown(f"**❌ {h['others']}**\n{lines}")
    st.markdown(f"**⚠️ {h['trap']}** — {notes['exam_trap']}")
    st.markdown(f"**🧷 {h['hook']}**\n> {notes['memory_hook']}")
    st.markdown(f"**🏢 {h['work']}** — {notes['apply_at_work']}")
    st.markdown(f"**📏 {h['rule']}** — {notes['rule_of_thumb']}")


def notes_panel(conn, q: dict, key: str, language: str) -> None:
    """Show cached study notes for a question, or a button to generate them."""
    if not q.get("answer"):
        return
    notes = db.get_insight(conn, q["id"], language)
    if notes is None:
        if not _has_notes_ai(conn):
            ai_keys.no_key_hint()
            return
        # đã có bản ở ngôn ngữ kia → dịch bản đó (nhanh hơn, không phân tích lại câu hỏi)
        other = next((lg for lg in insights.LANGUAGES if lg != language), None)
        source = db.get_insight(conn, q["id"], other) if other else None
        if source is not None:
            label = "🇻🇳 Vietnamese version (translate)" if language == "vi" else "🇬🇧 English version (translate)"
            tip = "Translate the study notes you already have — faster than writing them again"
        else:
            label = "🧠 Explain it simply"
            tip = "Plain-language notes based on the book's answer: concept, trap, memory hook, how to apply"
        if not st.button(label, key=f"insight_{key}", help=tip):
            return
        with st.spinner("Translating study notes..." if source is not None else "Writing study notes..."):
            try:
                notes, model = _generate_with_repair(conn, q, language, source)
            except Exception as e:
                st.error(f"Could not create study notes: {e}")
                return
        db.save_insight(conn, q["id"], language, notes, model)
        st.rerun()  # hiện bản đã lưu, ẩn nút tạo
    with st.container(border=True):
        render_notes(notes, q["answer"], language)
        if st.button("↻ Rewrite", key=f"insight_redo_{key}", help="Discard these notes and write new ones"):
            db.delete_insight(conn, q["id"], language)
            st.rerun()


def bulk_panel(conn, book_ids) -> None:
    """Generate study notes for many questions at once."""
    st.markdown(
        "Create **🧠 study notes** for many questions at once, so they are ready while you practise. "
        "Notes are saved, so each question is only paid for once per language."
    )
    if not _has_notes_ai(conn):
        ai_keys.no_key_hint()
        return
    language = st.session_state.get("notes_lang", "en")
    provider = ai_keys.notes_provider(conn) or "claude"
    c = st.columns([2, 2])
    chapters = c[0].multiselect("Chapters", db.chapters(conn, book_ids), placeholder="All chapters", key="bulk_ch")
    if provider == "claude":
        c[1].selectbox("Model", list(MODELS), format_func=MODELS.get, key="notes_model")
    else:
        c[1].markdown(f"**{ai_keys.PROVIDERS[provider].name}** · `{ai_keys.model_for(conn, provider)}` "
                      "(change in ⚙️ Settings)")
    todo = db.questions_without_insight(conn, language, book_ids, chapters or None)
    if provider != "claude":
        st.info(f"{len(todo)} questions have no {insights.LANGUAGES[language]} notes yet. Free tiers have "
                "per-minute and daily limits: if it stops part-way, run again later — finished notes are kept.")
    else:
        cost = insights.estimate_cost(len(todo))
        if st.session_state.get("notes_model", insights.DEFAULT_MODEL) != insights.DEFAULT_MODEL:
            cost = round(cost / 2, 2)
        st.info(f"{len(todo)} questions have no {insights.LANGUAGES[language]} notes yet. "
                f"Estimated cost: about **${cost}**. Keep this tab open while it runs.")
    if not todo or not st.button(f"🧠 Create notes for {len(todo)} questions", type="primary"):
        return
    bar = st.progress(0.0, "Starting...")
    ok = failed = 0
    if provider != "claude":
        try:  # model đã ngừng → chọn model khác trước khi chạy cả loạt
            if ai_keys.model_for(conn, provider) not in ai_keys.list_models(conn, provider):
                ai_keys.repair_model(conn, provider)
        except Exception:
            pass
    client, model, _ = ai_keys.notes_client(conn)
    client = client or ai_keys.claude_client(conn)
    model = model or insights.DEFAULT_MODEL
    for qid, notes, err in insights.generate_many(
        client, todo, language, model, workers=4 if provider == "claude" else 1,
        on_progress=lambda i, n: bar.progress(i / n, f"Writing notes: {i}/{n}"),
    ):
        if notes:
            db.save_insight(conn, qid, language, notes, model)
            ok += 1
        else:
            failed += 1
    bar.empty()
    st.success(f"Created notes for {ok} questions." + (f" {failed} failed — run again to retry them." if failed else ""))
