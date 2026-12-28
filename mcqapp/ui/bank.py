from __future__ import annotations

import streamlit as st

from .. import db, srs
from .common import book_filter_sidebar, english_reason, get_conn
from .insight_view import bulk_panel, notes_language, notes_panel

PAGE_SIZE = 20
METHOD_LABELS = {"rules": "automatic mode", "ai": "Claude AI", "json": "JSON file"}


def render():
    conn = get_conn()
    book_ids = book_filter_sidebar(conn)
    st.session_state["_notes_lang"] = notes_language()
    st.title("📚 Question bank")

    tab_q, tab_notes, tab_books = st.tabs(["Questions", "🧠 Study notes", "Manage books"])
    with tab_notes:
        bulk_panel(conn, book_ids)
    with tab_books:
        _books(conn)
    with tab_q:
        _questions(conn, book_ids)


def _questions(conn, book_ids):
    n_review = db.count_needs_review(conn, book_ids)
    c = st.columns([2, 2, 1, 1, 1])
    search = c[0].text_input("Search", placeholder="Words in questions, options or explanations")
    chs = c[1].multiselect("Chapter", db.chapters(conn, book_ids), placeholder="All")
    only_review = c[2].checkbox(f"Answer to check ({n_review})", value=bool(n_review))
    only_missing = c[3].checkbox("Missing answer")
    only_flag = c[4].checkbox("Flagged")
    if only_review and n_review:
        st.info(
            "These questions have an **uncertain answer** (OCR was not sure, or you reported it as wrong). "
            "Look at the image from the book: if it matches, click **✅ Answer is correct**; if not, fix the answer and click **Save**. "
            "Only confirmed questions are used for practice.",
            icon="🔍",
        )
    qs = db.find_questions(conn, book_ids=book_ids, chapters=chs or None, search=search.strip(),
                           only_flagged=only_flag, only_missing_answer=only_missing, only_needs_review=only_review)
    st.caption(f"{len(qs)} questions")
    if not qs:
        return
    n_pages = (len(qs) - 1) // PAGE_SIZE + 1
    page = st.number_input("Trang", 1, n_pages, 1) if n_pages > 1 else 1
    for q in qs[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]:
        icon = "🚩 " if q["flagged"] else ""
        warn = "⚠️ " if not q["has_answer"] else ("🔍 " if q["needs_review"] else "")
        num = f"Q{q['number']} · " if q["number"] else ""
        with st.expander(f"{warn}{icon}{num}{q['stem'][:110]}"):
            _edit_form(conn, q)


def _edit_form(conn, q):
    box = q["box"]
    st.caption(
        f"{q['book_title']} · {q['chapter']}" + (f" · page {q['page']}" if q["page"] else "")
        + f" · {srs.mastery_label(box)} · {q['n_attempts']} attempts, {q['n_wrong']} wrong"
    )
    if q["needs_review"]:
        st.warning(f"**Answer to check:** {english_reason(q['review_reason']) or 'no reason recorded'}", icon="🔍")
        if q["evidence_png"]:
            st.image(q["evidence_png"], caption=f"Answer line in the book (page {q['page'] or '?'})", width=420)
        st.markdown(f"Answer read by the app: **{', '.join(q['answer']) or '—'}**")
        if q["has_answer"] and st.button("✅ Answer is correct", key=f"ok_{q['id']}", type="primary"):
            db.confirm_answer(conn, q["id"])
            st.toast("Confirmed — this question is now used for practice")
            st.rerun()
    if q["has_answer"] and not q["needs_review"]:
        with st.expander("🧠 Study notes"):
            notes_panel(conn, q, f"b{q['id']}", st.session_state["_notes_lang"])
    with st.form(f"edit_{q['id']}"):
        stem = st.text_area("Question", q["stem"], height=100)
        opts = []
        for o in q["options"]:
            opts.append({"label": o["label"], "text": st.text_input(f"Option {o['label']}", o["text"], key=f"o_{q['id']}_{o['label']}")})
        labels = [o["label"] for o in q["options"]]
        answer = st.multiselect("Correct answer", labels, default=[a for a in q["answer"] if a in labels])
        explanation = st.text_area("Explanation", q["explanation"], height=100)
        c = st.columns(2)
        chapter = c[0].text_input("Chapter", q["chapter"])
        topic = c[1].text_input("Topic", q["topic"])
        note = st.text_input("Your note", q["note"])
        c = st.columns([1, 1, 1, 3])
        save = c[0].form_submit_button("Save", type="primary")
        flag = c[1].form_submit_button("Unflag" if q["flagged"] else "🚩 Flag")
        delete = c[2].form_submit_button("🗑 Delete")
    if save:
        db.update_question(conn, q["id"], stem=stem, options=opts, answer=answer, explanation=explanation,
                           chapter=chapter, topic=topic, note=note)
        st.toast("Saved")
        st.rerun()
    if flag:
        db.set_flag(conn, q["id"], not q["flagged"])
        st.rerun()
    if delete:
        db.delete_question(conn, q["id"])
        st.toast("Question deleted")
        st.rerun()


def _books(conn):
    books = db.list_books(conn)
    if not books:
        st.info("No books yet.")
        return
    for b in books:
        with st.container(border=True):
            c = st.columns([4, 1, 1])
            title = c[0].text_input("Book title", b["title"], key=f"bt_{b['id']}")
            c[0].caption(f"{b['n_questions']} questions · file {b['filename']} · read with {METHOD_LABELS.get(b['method'], b['method'])} · imported {b['imported_at'][:16].replace('T', ' ')}")
            if c[1].button("Rename", key=f"rn_{b['id']}") and title.strip():
                db.rename_book(conn, b["id"], title.strip())
                st.rerun()
            confirm_key = f"confirm_del_{b['id']}"
            if st.session_state.get(confirm_key):
                st.warning("Deleting the book also deletes all its questions and your practice history for it.")
                d = st.columns([1, 1, 4])
                if d[0].button("Delete permanently", key=f"yes_{b['id']}", type="primary"):
                    db.delete_book(conn, b["id"])
                    st.session_state.pop(confirm_key)
                    st.rerun()
                if d[1].button("Cancel", key=f"no_{b['id']}"):
                    st.session_state.pop(confirm_key)
                    st.rerun()
            elif c[2].button("🗑 Delete", key=f"del_{b['id']}"):
                st.session_state[confirm_key] = True
                st.rerun()
    st.download_button(
        "⬇️ Export the whole question bank (JSON)",
        db.export_json(conn),
        file_name="ngan_hang_cau_hoi.json",
        mime="application/json",
    )
