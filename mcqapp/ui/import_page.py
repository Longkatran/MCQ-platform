from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from .. import db
from ..importers import SUPPORTED_EXTENSIONS, parse_json, parse_with_ai, parse_with_rules, pdf_page_count
from . import ai_keys
from .common import get_conn, has_claude_credentials

AI_MODELS = {
    "claude-opus-5-6": "Claude Opus 5.6 — most accurate (default)",
    "claude-sonnet-5-6": "Claude Sonnet 5.6 — about half the cost",
    "claude-haiku-5-5": "Claude Haiku 5.5 — cheapest, for simply formatted books",
}
OCR_LANGUAGES = {"eng": "English", "eng+vie": "English and Vietnamese", "vie": "Vietnamese"}


def render():
    conn = get_conn()
    st.title("📥 Import a book")
    st.write(
        "Drop a book file here. The app splits it into questions, options, answers and explanations "
        "and saves them to your question bank for practice."
    )

    up = st.file_uploader("Book file", type=[e.strip(".") for e in SUPPORTED_EXTENSIONS] + ["json"],
                          label_visibility="collapsed")
    if up is None:
        _format_help()
        return

    data = up.getvalue()
    is_json = up.name.lower().endswith(".json")
    if not is_json:
        method = st.radio(
            "How to read the book",
            ["rules", "ai"],
            format_func={
                "rules": "Automatic, by format (free; scanned PDFs are read with OCR)",
                "ai": "Claude AI (for complex layouts or books with figures) — uses paid API",
            }.get,
            horizontal=False,
        )
        page_range, ocr_lang = None, "eng"
        if up.name.lower().endswith(".pdf"):
            n_pages = pdf_page_count(data)
            c1, c2, c3 = st.columns([1, 1, 2])
            p_from = c1.number_input("From page", 1, n_pages, 1)
            p_to = c2.number_input("To page", 1, n_pages, n_pages)
            if p_to < p_from:
                st.error("“To page” must be greater than or equal to “From page”.")
                return
            page_range = (int(p_from), int(p_to))
            if method == "rules":
                ocr_lang = c3.selectbox("Book language (for OCR of scanned pages)", list(OCR_LANGUAGES),
                                        format_func=OCR_LANGUAGES.get)
            st.caption(
                f"The book has {n_pages} pages. Skip the cover, contents and preface to read faster. "
                "Scanned pages are read with OCR, about 1–2 seconds per page."
            )
        model = None
        if method == "ai":
            from ..importers.ai_parser import estimate_cost

            model = st.selectbox("Model", list(AI_MODELS), format_func=AI_MODELS.get)
            n_chunks, cost = estimate_cost(up.name, data, page_range)
            st.info(f"{n_chunks} chunks will be sent to Claude. Estimated cost with Claude Opus: about **${cost}**.")
            if not (ai_keys.anthropic_key(conn) or has_claude_credentials()):
                ai_keys.no_key_hint(claude_only=True)
    else:
        method, model = "json", None

    if st.button("Read book", type="primary"):
        try:
            if method == "json":
                result = parse_json(data)
            elif method == "rules":
                bar = st.progress(0.0, "Reading...")

                def ocr_progress(i, n, label):
                    bar.progress(i / max(n, 1), f"Running OCR on {label}: {i}/{n} scanned pages")

                result = parse_with_rules(up.name, data, page_range=page_range, ocr_lang=ocr_lang,
                                          on_progress=ocr_progress)
                bar.empty()
            else:
                bar = st.progress(0.0, "Sending to Claude...")

                def progress(i, n, label):
                    bar.progress(i / max(n, 1), f"Reading {label} ({i}/{n})")

                result = parse_with_ai(up.name, data, model=model, on_progress=progress, page_range=page_range,
                                       client=ai_keys.claude_client(conn))
                bar.empty()
        except Exception as e:  # show a friendly error instead of a crash page
            st.error(f"Could not read the file: {e}")
            return
        st.session_state["import_result"] = result
        st.session_state["import_meta"] = (up.name, method)

    result = st.session_state.get("import_result")
    meta = st.session_state.get("import_meta")
    if result is None or meta is None or meta[0] != up.name:
        return

    qs = result.questions
    n_ok = sum(q.has_answer for q in qs)
    n_review = result.n_needs_review
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Questions", len(qs))
    c2.metric("With answer", n_ok)
    c3.metric("Verified answers", n_ok - n_review,
              help="Answer taken from real text in the file, or read twice independently by OCR with matching results")
    c4.metric("Needs review", n_review,
              help="OCR answer not certain: confirm it in the Question bank before it is used for practice")
    c5.metric("Chapters", len({q.chapter for q in qs}))
    for w in result.warnings[:20]:
        st.warning(w)
    if len(result.warnings) > 20:
        st.caption(f"... and {len(result.warnings) - 20} more warnings.")
    if method == "rules" and not up.name.lower().endswith((".pdf", ".json")):
        # cho xem chữ app đọc được, để biết sách định dạng câu hỏi thế nào (gửi kèm khi cần hỗ trợ)
        from ..importers.readers import read_pages

        with st.expander("See the text the app read from this file", expanded=bool(st.session_state.get("text_find"))):
            pages = read_pages(up.name, data)
            find = st.text_input("Jump to text (e.g. Answers to Review Questions)", key="text_find")
            text = "\n\n".join(p.text for p in pages)
            at = max(0, text.lower().find(find.lower()) - 200) if find and find.lower() in text.lower() else 0
            st.caption(f"{len(pages)} sections, {len(text):,} characters. Questions are recognised when they look "
                       "like “1. Question text” followed by options “A. …”, “B. …”.")
            st.code(text[at:at + 6000] + ("\n..." if len(text) > at + 6000 else ""), language=None)
    if not qs:
        return

    df = pd.DataFrame(
        [
            {
                "Chapter": q.chapter,
                "No.": q.number,
                "Question": q.stem,
                "Options": " | ".join(f"{o.label}. {o.text}" for o in q.options),
                "Answer": (", ".join(q.answer) + (" 🔍" if q.needs_review else "")) or "❌ missing",
                "Explanation": q.explanation,
                "Page": q.page,
            }
            for q in qs
        ]
    )
    st.subheader("Preview")
    st.dataframe(df, width="stretch", height=380, hide_index=True)

    _reading_report(result)

    st.subheader("Save to question bank")
    title = st.text_input("Book title", value=Path(up.name).stem.replace("_", " ").replace("-", " ").strip())
    if n_ok < len(qs):
        only = st.checkbox(f"Save only questions with an answer ({n_ok} of {len(qs)})", value=True,
                           help="Leaves out questions the app found no answer for, and anything that is not "
                                "really a question (contents pages, headings...).")
        if only:
            qs = [q for q in qs if q.has_answer]
        else:
            st.caption(f"{len(qs) - n_ok} questions without an answer will be saved too, but they are left out of "
                       "practice until you add the answer.")
        if not qs:
            st.info("No questions with an answer to save.")
            return
    saving = st.session_state.get("saving_book")
    if not saving:
        same = db.find_same_book(conn, qs)
        if same:
            st.warning(f"This book is already in your question bank as **“{same['title']}”** "
                       f"({same['n_questions']} questions). Saving again creates a duplicate.", icon="⚠️")
            if not st.checkbox("Save a second copy anyway", key="save_dup"):
                return
        if st.button("💾 Save book", type="primary", disabled=not title.strip()):
            # chạy lại ngay để vẽ nút ở trạng thái khóa trước khi bắt đầu lưu (tránh bấm 2 lần)
            st.session_state["saving_book"] = title.strip()
            st.rerun()
        return
    st.button("⏳ Saving...", type="primary", disabled=True)
    bar = st.progress(0.0, f"Saving 0/{len(qs)} questions...")
    try:
        book_id, added = db.add_book(conn, saving, up.name, meta[1], qs,
                                     on_progress=lambda i, n: bar.progress(i / n, f"Saving {i}/{n} questions..."))
    except Exception as e:
        bar.empty()
        st.error(f"Could not save: {e}")
        return
    finally:
        st.session_state.pop("saving_book", None)
    bar.empty()
    st.session_state.pop("import_result", None)
    st.success(f"Saved {added} questions to “{saving}”. Go to **Practice** to start.")
    st.balloons()


def _format_help():
    with st.expander("Which book formats can be read?", expanded=False):
        st.markdown(
            """
**Automatic** mode recognizes most clearly structured books, in English or Vietnamese, for example:

```text
CHAPTER 1: CARDIOVASCULAR PHYSIOLOGY            (or "DOMAIN 1—...", "Chương 1")
1. Where is the sinoatrial node located?         (or "Question 1:", "Câu 1.")
A. Right atrial wall   B. Interventricular septum  (one option per line, or several per line)
C. Left atrial wall    D. Right ventricle
D is the correct answer.                         (or "Answer: D", "Đáp án: D", or a *starred option)
Justification: ...                               (or "Explanation:", "Giải thích:")
```

Answers and explanations printed separately at the **end of a chapter or the book** work too:

```text
ANSWER KEY                 ANSWERS AND EXPLANATIONS
1.A  2.C  3.B     or       1. A. Because ...
```

**Scanned PDFs** (every page is an image) also work in automatic mode: the app reads the text with OCR
(about 1–2 seconds per page) and **reads each answer letter twice** to check it. Questions whose answer is not certain
are marked 🔍 *Needs review*, shown with the original image from the book, and left out of practice until you confirm them.

If the book has **figures**, a complex layout, or automatic mode reports many missing answers, try **Claude AI** mode.
After reading, you always get a preview, and you can edit any question in the **Question bank**.

**JSON** files exported from the app (or with the same structure) can be imported again.
"""
        )


def _reading_report(result) -> None:
    """Báo cáo đọc sách: điểm chất lượng, vấn đề phát hiện được và từng chương (số câu, đáp án, số bị nhảy/lặp)."""
    from ..importers.quality import assess, describe_numbers

    q = result.quality or assess(result)
    icon = "✅" if q.score >= 90 else ("⚠️" if q.score >= 70 else "❌")
    with st.expander(f"{icon} Reading report — quality {q.score}/100", expanded=q.score < 90):
        st.caption("How well the book was read. 90+ is good. Low scores usually mean answers were matched to the "
                   "wrong questions, or part of the book was not recognised.")
        for issue in q.issues[:8]:
            st.warning(issue, icon="⚠️")
        rows = [{
            "Chapter": c.chapter,
            "Questions": c.questions,
            "With answer": c.answered,
            "Status": "✅" if c.answered == c.questions and not c.repeated_numbers
                      else ("⚠️" if c.answered >= 0.9 * c.questions else "❌"),
            "No answer (question numbers)": describe_numbers(c.unanswered_numbers),
            "Numbers missing": describe_numbers(c.missing_numbers),
            "Numbers repeated": describe_numbers(c.repeated_numbers),
        } for c in q.chapters]
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
