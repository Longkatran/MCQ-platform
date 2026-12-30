"""Mock exam screen: timed, real-exam proportions, free navigation, answers revealed only after submitting."""
from __future__ import annotations

import time

import pandas as pd
import plotly.express as px
import streamlit as st

from .. import db, exam
from .common import BLUE, book_filter_sidebar, get_conn, pct, style_fig
from .insight_view import notes_language, notes_panel

STATE = "mock"


def render():
    conn = get_conn()
    st.session_state["_notes_lang"] = notes_language()
    st.title("📝 Mock exam")
    m = st.session_state.get(STATE)
    if m is None:
        _setup(conn, book_filter_sidebar(conn, main=True))  # chọn sách ngay đầu trang
    elif m.get("submitted"):
        _results(conn, m)
    else:
        _exam(conn, m)


# ---------------- setup ----------------

def _setup(conn, book_ids):
    st.write(
        "Exam conditions: questions are drawn in the same proportions as the real exam's domains, a countdown "
        "runs, and you can move between questions, mark them for review and change answers. "
        "Answers and explanations are shown only after you submit."
    )
    pool = [q for q in db.find_questions(conn, book_ids=book_ids) if q["practicable"]]
    if not pool:
        st.info("No questions with a verified answer yet. Go to **Import a book** first.")
        return
    if len({q["book_id"] for q in pool}) > 1:
        st.warning("You are using **several books** at once. For an exam that feels like the real one, pick "
                   "just one book in **📚 Question bank** above.", icon="📚")
    weights = exam.chapter_weights(pool)
    with st.form("mock_setup"):
        preset = st.radio("Exam", list(exam.PRESETS), format_func=lambda k: exam.PRESETS[k][0])
        c = st.columns(2)
        n_custom = c[0].number_input("Questions (custom)", 5, len(pool), min(50, len(pool)), step=5)
        min_custom = c[1].number_input("Minutes (custom)", 5, 600, 80, step=5)
        go = st.form_submit_button("▶ Start exam", type="primary")
    with st.expander("How the questions are split across chapters"):
        st.dataframe(
            pd.DataFrame([{"Chapter": ch, "Share": w} for ch, w in weights.items()]),
            hide_index=True, width="stretch",
            column_config={"Share": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1)},
        )
    if go:
        _, n, minutes = exam.PRESETS[preset]
        if n is None:
            n, minutes = int(n_custom), int(min_custom)
        if n > len(pool):
            st.warning(f"Only {len(pool)} questions are available; the exam will have {len(pool)}.")
            minutes = round(minutes * len(pool) / n)
        qids = exam.build_exam(conn, n, book_ids=book_ids)
        st.session_state[STATE] = {
            "qids": qids, "answers": {}, "marked": set(), "idx": 0, "submitted": False,
            "started": time.time(), "duration": minutes * 60,
            "session_id": db.start_session(conn, exam.MOCK_MODE, len(qids)),
        }
        st.rerun()
    _history(conn)


def _history(conn):
    hist = exam.history(conn)
    if not hist:
        return
    st.subheader("Your mock exams")
    df = pd.DataFrame(hist)
    df["date"] = pd.to_datetime(df["date"])
    if len(df) >= 2:
        fig = px.line(df.assign(score=df["pct"] * 100), x="date", y="score", markers=True, title="Score trend",
                      labels={"date": "", "score": "% correct"}, color_discrete_sequence=[BLUE])
        fig.update_traces(line_width=2, marker_size=8, hovertemplate="%{x|%b %d %H:%M}: %{y:.0f}%<extra></extra>")
        fig.update_yaxes(range=[0, 105])
        st.plotly_chart(style_fig(fig, 280), width="stretch")
    st.dataframe(
        df.sort_values("date", ascending=False)[["date", "questions", "correct", "pct"]],
        hide_index=True, width="stretch",
        column_config={"date": st.column_config.DatetimeColumn("Date", format="YYYY-MM-DD HH:mm"),
                       "questions": "Questions", "correct": "Correct",
                       "pct": st.column_config.ProgressColumn("Score", format="percent", min_value=0, max_value=1)},
    )


# ---------------- exam ----------------

def _remaining(m) -> float:
    return m["started"] + m["duration"] - time.time()


@st.fragment(run_every=1)
def _timer():
    m = st.session_state.get(STATE)
    if not m or m.get("submitted"):
        return
    left = _remaining(m)
    if left <= 0:
        m["time_up"] = True
        st.rerun(scope="app")  # hết giờ: nộp bài
    mins, secs = divmod(int(left), 60)
    hrs, mins = divmod(mins, 60)
    warn = left < 300
    st.markdown(
        f"<div style='font-size:1.6rem;font-weight:700;color:{'#dc3c3d' if warn else 'inherit'}'>"
        f"⏱ {hrs}:{mins:02d}:{secs:02d}</div>",
        unsafe_allow_html=True,
    )


def _save_answer(qid: int, key: str):
    m = st.session_state[STATE]
    value = st.session_state.get(key)
    if value:
        m["answers"][qid] = [value]
    else:
        m["answers"].pop(qid, None)


def _exam(conn, m):
    if m.get("time_up") or _remaining(m) <= 0:
        st.warning("⏰ Time is up — your exam has been submitted.")
        _submit(conn, m)
        return
    n = len(m["qids"])
    top = st.columns([2, 3, 2])
    with top[0]:
        _timer()
    top[1].progress(len(m["answers"]) / n, f"Answered {len(m['answers'])}/{n} · 🔖 Marked {len(m['marked'])}")
    if top[2].button("Submit exam", type="primary", width="stretch"):
        st.session_state["mock_confirm"] = True
    if st.session_state.get("mock_confirm"):
        unanswered = n - len(m["answers"])
        st.warning(f"Submit now? {unanswered} unanswered and {len(m['marked'])} marked questions."
                   + (" Unanswered questions count as wrong." if unanswered else ""))
        c = st.columns([1, 1, 4])
        if c[0].button("Yes, submit", type="primary"):
            st.session_state.pop("mock_confirm", None)
            _submit(conn, m)
            st.rerun()
        if c[1].button("Keep going"):
            st.session_state.pop("mock_confirm", None)
            st.rerun()

    qid = m["qids"][m["idx"]]
    q = db.get_question(conn, qid)
    st.caption(f"Question {m['idx'] + 1} of {n}" + (" · 🔖 marked for review" if qid in m["marked"] else ""))
    st.markdown(f"#### {q['stem']}")
    labels = [o["label"] for o in q["options"]]
    texts = {o["label"]: o["text"] for o in q["options"]}
    saved = (m["answers"].get(qid) or [None])[0]
    key = f"mock_{m['session_id']}_{qid}"
    with st.container(key=f"opts_{key}"):
        st.radio("Answer", labels, index=labels.index(saved) if saved in labels else None, key=key,
                 format_func=lambda lb: f"{lb}. {texts[lb]}", label_visibility="collapsed",
                 on_change=_save_answer, args=(qid, key))

    c = st.columns([1, 1, 1.5, 2.5])
    if c[0].button("← Previous", disabled=m["idx"] == 0, width="stretch"):
        m["idx"] -= 1
        st.rerun()
    if c[1].button("Next →", disabled=m["idx"] >= n - 1, width="stretch"):
        m["idx"] += 1
        st.rerun()
    mark_label = "🔖 Unmark" if qid in m["marked"] else "🔖 Mark for review"
    if c[2].button(mark_label, width="stretch"):
        m["marked"].symmetric_difference_update({qid})
        st.rerun()

    with st.expander("Question navigator", expanded=n <= 30):
        st.caption("✓ answered · 🔖 marked · ▸ current")
        per_row = 10
        for start in range(0, n, per_row):
            cols = st.columns(per_row)
            for j, i in enumerate(range(start, min(start + per_row, n))):
                qi = m["qids"][i]
                tag = "▸" if i == m["idx"] else ("🔖" if qi in m["marked"] else ("✓" if qi in m["answers"] else ""))
                if cols[j].button(f"{i + 1}{tag}", key=f"nav_{i}", width="stretch",
                                  type="primary" if qi in m["answers"] else "secondary"):
                    m["idx"] = i
                    st.rerun()


def _submit(conn, m):
    if m.get("submitted"):
        return
    questions = {qid: db.get_question(conn, qid) for qid in m["qids"]}
    questions = {k: v for k, v in questions.items() if v}
    used = min(time.time() - m["started"], m["duration"])
    exam.save_result(conn, m["session_id"], questions, m["answers"], round(used / max(len(questions), 1), 1))
    m.update(submitted=True, used=used, result=exam.score(questions, m["answers"]))


# ---------------- results ----------------

def _results(conn, m):
    r = m["result"]
    st.subheader("Results")
    c = st.columns(4)
    c[0].metric("Score", f"{r['correct']}/{r['total']} ({pct(r['pct'])})")
    mins, secs = divmod(int(m["used"]), 60)
    c[1].metric("Time used", f"{mins}:{secs:02d}")
    c[2].metric("Unanswered", r["unanswered"])
    c[3].metric("Marked for review", len(m["marked"]))
    st.caption("This is the percentage of correct answers. The real exam uses a scaled score, so treat this as a "
               "guide: aim to be comfortably above your target on every domain, not just overall.")

    rows = [{"Chapter": ch, "Correct": f"{v['correct']}/{v['total']}", "Score": v["pct"]}
            for ch, v in sorted(r["by_chapter"].items())]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Score": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1)})

    answers = m["answers"]
    wrong = [qid for qid in m["qids"] if sorted(answers.get(qid) or []) != sorted((db.get_question(conn, qid) or {}).get("answer", []))]
    c = st.columns(3)
    if wrong and c[0].button(f"🔁 Practise the {len(wrong)} I got wrong", type="primary"):
        from . import practice

        st.session_state.pop(STATE, None)
        practice._start(conn, "wrong", wrong)
        st.switch_page(st.session_state["_pages"]["practice"])
    if c[1].button("New mock exam"):
        st.session_state.pop(STATE, None)
        st.rerun()

    st.subheader("Review")
    show = st.radio("Show", ["Wrong or unanswered", "Marked for review", "All"], horizontal=True,
                    label_visibility="collapsed")
    ids = {"Wrong or unanswered": wrong, "Marked for review": [q for q in m["qids"] if q in m["marked"]],
           "All": m["qids"]}[show]
    from .practice import _show_answer

    for i, qid in enumerate(ids):
        q = db.get_question(conn, qid)
        if not q:
            continue
        chosen = answers.get(qid) or []
        icon = "✅" if sorted(chosen) == sorted(q["answer"]) else ("⬜" if not chosen else "❌")
        with st.expander(f"{icon} Q{m['qids'].index(qid) + 1}. {q['stem'][:110]}"):
            st.markdown(f"**{q['stem']}**")
            _show_answer(q, chosen)
            notes_panel(conn, q, f"m{m['session_id']}_{qid}", st.session_state["_notes_lang"])
