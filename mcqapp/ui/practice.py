from __future__ import annotations

import re
import time

import streamlit as st

from .. import analytics, db
from .common import book_filter_sidebar, get_conn, pct
from .insight_view import notes_language, notes_panel

STATE = "practice"


def render():
    conn = get_conn()
    st.session_state["_notes_lang"] = notes_language()
    st.title("✍️ Practice")
    p = st.session_state.get(STATE)
    if p is None:
        _setup(conn, book_filter_sidebar(conn, main=True))  # chọn sách ngay đầu trang
    elif p["idx"] >= len(p["ids"]):
        _summary(conn, p)
    else:
        _question(conn, p)


# ---------------- cấu hình ----------------

def _setup(conn, book_ids):
    pool = [q for q in db.find_questions(conn, book_ids=book_ids) if q["practicable"]]
    n_review = db.count_needs_review(conn, book_ids)
    if n_review:
        st.warning(
            f"{n_review} questions are **waiting for an answer check**, so they are not used for practice yet. "
            "Go to **Question bank** → tick *Answer to check* to compare them with the image from the book.",
            icon="🔍",
        )
    if not pool:
        st.info("No questions with a verified answer yet. Go to **Import a book** first.")
        return
    now_iso = db.now().isoformat()
    n_due = sum(1 for q in pool if q["due_at"] and q["due_at"] <= now_iso)
    n_new = sum(1 for q in pool if q["box"] is None)
    n_wrong = sum(1 for q in pool if q["n_wrong"])
    n_flag = sum(1 for q in pool if q["flagged"])
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Due for review", n_due)
    c2.metric("New", n_new)
    c3.metric("Answered wrong before", n_wrong)
    c4.metric("Flagged", n_flag)

    preset = st.session_state.pop("practice_preset", None) or {}
    modes = list(db.PRACTICE_MODES)
    if preset.get("mode") in modes:  # nút trên Dashboard chọn sẵn chế độ
        st.session_state["_last_mode"] = preset["mode"]
    # Chọn chế độ và chương nằm ngoài form để các tùy chọn bên dưới đổi theo ngay.
    # Nhớ chế độ vừa dùng (kể cả sau khi làm xong một lượt) qua khóa riêng _last_mode.
    last = st.session_state.get("_last_mode", "smart")
    mode = st.selectbox(
        "Mode", modes, index=modes.index(last if last in modes else "smart"), format_func=db.PRACTICE_MODES.get,
    )
    st.session_state["_last_mode"] = mode
    all_ch = db.chapters(conn, book_ids)
    chs = st.multiselect(
        "Limit to chapters (empty = all)", all_ch,
        default=[c for c in preset.get("chapters", []) if c in all_ch], placeholder="All chapters", key="practice_chs",
    )
    all_t = db.topics(conn, book_ids, chs or None)
    tps = st.multiselect("Limit to topics (empty = all)", all_t, placeholder="All topics",
                         key="practice_tps") if all_t else []
    start: str | int = "resume"
    if mode in ("sequential", "shuffle_all"):  # hai chế độ đi hết sách: hiện tiến độ cả sách
        seq = [q for q in db.find_questions(conn, book_ids=book_ids, chapters=chs or None, topics=tps or None)
               if q["practicable"]]
        if not seq:
            st.warning("No questions in this selection.")
            return
        done = sum(1 for q in seq if q["box"] is not None)
        resume_at = db.sequential_start(seq, "resume")
        st.progress(done / len(seq), f"Book progress: {done}/{len(seq)} questions answered")
    if mode == "shuffle_all":
        start = st.radio(
            "Order", ["resume", "beginning"], horizontal=True,
            format_func={"resume": f"Questions I haven't answered first ({len(seq) - done} left)",
                         "beginning": "Shuffle everything again"}.get,
        )
    if mode == "sequential":
        choice = st.radio(
            "Start", ["resume", "beginning", "pick"], horizontal=True,
            format_func={"resume": f"Where I left off (question {resume_at + 1} of {len(seq)})",
                         "beginning": "From the beginning", "pick": "From a specific question"}.get,
        )
        if choice == "pick":
            labels = {q["id"]: f"{i + 1}. {q['chapter'][:28]} · Q{q['number'] or '?'} — {q['stem'][:70]}"
                      for i, q in enumerate(seq)}
            start = st.selectbox("Question", list(labels), index=resume_at, format_func=labels.get)
        else:
            start = choice
    with st.form("setup"):
        if mode in ("sequential", "shuffle_all"):
            # một thanh chọn: số câu cho lượt này, nấc cuối = đi hết (tới cuối sách / hết các câu đã chọn)
            left = len(seq) - (resume_at if mode == "sequential" and start == "resume" else 0)
            all_label = f"All ({left})"
            steps = [s for s in (10, 20, 30, 50, 100, 150, 200, 300, 400, 500) if s < left] + [all_label]
            n = st.select_slider("Questions in this session", steps, value=20 if 20 in steps else all_label)
            n = None if n == all_label else n
        else:
            n = st.slider("Number of questions", 5, 100, preset.get("n", 20), step=5)
        go = st.form_submit_button("Start", type="primary")
    with st.expander("How do the modes work?"):
        st.markdown(
            """
- **In book order**: goes through the questions exactly as printed in the book, chapter by chapter. It remembers where you stopped, so next time you continue from the first question you haven't answered.
- **Whole book, shuffled**: every question once, in random order. Questions you haven't answered come first, so over a few sessions you cover the whole book without repeats.
- **Smart**: questions due for review first, then ones you often get wrong and haven't mastered, then new ones. Best for daily practice.
- **Review due questions**: follows the spaced-repetition schedule. A correct answer is scheduled again after 1 → 3 → 7 → 16 → 35 days; a wrong answer comes back right away.
- **Focus on weak areas**: questions from chapters with low recent accuracy and questions you often get wrong.
- **Mock exam**: no answer is shown after each question; you get a score at the end.
"""
        )
    if not go:
        return
    weak, weak_t = [], []
    if mode == "weak":
        weak = analytics.weak_groups(analytics.group_stats(conn, "chapter", book_ids))
        weak_t = analytics.weak_groups(analytics.group_stats(conn, "topic", book_ids), "topic")
    ids = db.pick_questions(conn, mode, n, book_ids=book_ids, chapter_filter=chs or None, weak_chapters=weak,
                            topic_filter=tps or None, weak_topics=weak_t, start=start)
    if not ids:
        st.warning("No questions match this mode. Try another mode (e.g. *New questions*).")
        return
    _start(conn, mode, ids)
    st.rerun()


def _start(conn, mode: str, ids: list[int]):
    st.session_state[STATE] = {
        "session_id": db.start_session(conn, mode, len(ids)),
        "mode": mode,
        "ids": ids,
        "idx": 0,
        "results": {},  # qid -> {"chosen", "correct", "seconds"}
        "shown_at": time.time(),
        "started_at": time.time(),
    }


# ---------------- làm câu hỏi ----------------

def _question(conn, p):
    exam = p["mode"] == "exam"
    qid = p["ids"][p["idx"]]
    q = db.get_question(conn, qid)
    if q is None:  # câu đã bị xóa giữa chừng
        p["idx"] += 1
        st.rerun()
    done = qid in p["results"]

    top = st.columns([4, 1])
    top[0].progress(p["idx"] / len(p["ids"]), f"Question {p['idx'] + 1}/{len(p['ids'])} · {db.PRACTICE_MODES[p['mode']]}")
    if top[1].button("Finish", help="Stop and see your results"):
        p["ids"] = p["ids"][: p["idx"] + (1 if done else 0)]
        p["idx"] = len(p["ids"])
        st.rerun()

    meta = f"{q['book_title']} · {q['chapter']}" + (f" · Q{q['number']}" if q["number"] else "")
    if q["topic"]:
        meta += f" · {q['topic']}"
    st.caption(meta)
    st.markdown(f"#### {q['stem']}")
    multi = len(q["answer"]) > 1
    if multi:
        st.caption(f"Choose {len(q['answer'])} correct answers.")

    key = f"ans_{p['session_id']}_{qid}"
    labels = [o["label"] for o in q["options"]]
    texts = {o["label"]: o["text"] for o in q["options"]}
    if not done:
        # container có key → CSS class "st-key-opts_..." để phóng to chữ các phương án (xem common.APP_CSS)
        with st.container(key=f"opts_{key}"):
            if multi:
                chosen = [lb for lb in labels if st.checkbox(f"**{lb}.** {texts[lb]}", key=f"{key}_{lb}")]
            else:
                pick = st.radio(
                    "Choose an answer", labels, index=None, key=key, format_func=lambda lb: f"{lb}. {texts[lb]}",
                    label_visibility="collapsed",
                )
                chosen = [pick] if pick else []
        cols = st.columns([1, 1, 4])
        if cols[0].button("Submit", type="primary", disabled=not chosen):
            correct = sorted(chosen) == sorted(q["answer"])
            seconds = round(time.time() - p["shown_at"], 1)
            db.record_attempt(conn, qid, chosen, correct, seconds, p["session_id"])
            p["results"][qid] = {"chosen": chosen, "correct": correct, "seconds": seconds}
            if exam:
                _next(p)
            st.rerun()
        if cols[1].button("Skip", help="Move this question to the end"):
            if p["idx"] < len(p["ids"]) - 1:
                p["ids"].append(p["ids"].pop(p["idx"]))
                p["shown_at"] = time.time()
            else:
                _next(p)
            st.rerun()
        return

    # Đã trả lời (chế độ luyện tập): hiện kết quả + lời giải
    r = p["results"][qid]
    _show_answer(q, r["chosen"])
    notes_panel(conn, q, f"p{p['session_id']}_{qid}", st.session_state["_notes_lang"])
    cols = st.columns([1, 1, 2, 2])
    if cols[0].button("Next →", type="primary"):
        _next(p)
        st.rerun()
    flag_label = "🚩 Unflag" if q["flagged"] else "🚩 Flag"
    if cols[1].button(flag_label, help="Flag this question to look at or edit later"):
        db.set_flag(conn, qid, not q["flagged"])
        st.rerun()
    if q["needs_review"]:
        cols[2].caption("⚠️ Reported as wrong")
    elif cols[2].button("⚠️ Report wrong answer", help="Take this question out of practice until you check it in the Question bank"):
        db.report_wrong_answer(conn, qid)
        st.toast("Moved this question to the answer-check list")
        st.rerun()


def _next(p):
    p["idx"] += 1
    p["shown_at"] = time.time()


def _show_answer(q: dict, chosen: list[str]):
    with st.container(key=f"feedback_{q['id']}"):
        _show_answer_body(q, chosen)


_OPT_LINE = re.compile(r"^\s*\(?([A-H])[.):]\s+(.*)$")


def split_explanation(explanation: str, labels: list[str]) -> tuple[str, dict[str, str]]:
    """Tách lời giải thích của sách thành phần chung + lý do cho từng phương án ("A. ...", "B) ...").

    Chỉ tách khi ít nhất 2 phương án có lý do riêng; nếu không, trả về ("", {}) để hiển thị như cũ.
    """
    if not explanation:
        return "", {}
    intro, parts, cur = [], {}, None
    for line in explanation.splitlines():
        m = _OPT_LINE.match(line)
        if m and m.group(1) in labels and m.group(1) not in parts:
            cur = m.group(1)
            parts[cur] = m.group(2).strip()
        elif cur:
            parts[cur] = (parts[cur] + " " + line.strip()).strip()
        elif line.strip():
            intro.append(line.strip())
    if len(parts) < 2:
        return "", {}
    tidy = lambda v: re.sub(r"(\.\s*)+$", ".", v.rstrip(" :"))  # bỏ ". ." / " :" thừa do bản quét
    return "\n".join(intro), {k: tidy(v) for k, v in parts.items()}


def _show_answer_body(q: dict, chosen: list[str]):
    correct = sorted(chosen) == sorted(q["answer"])
    if correct:
        st.success("✅ Correct!")
    else:
        st.error(f"❌ Not quite. Correct answer: **{', '.join(q['answer'])}**")
    intro, per_option = split_explanation(q["explanation"], [o["label"] for o in q["options"]])
    if per_option:
        # sách giải thích từng phương án: mỗi phương án một thẻ, kèm lý do đúng/sai ngay bên cạnh
        st.markdown("**Why each option is right or wrong** *(from the book)*")
        for o in q["options"]:
            lb = o["label"]
            why = per_option.get(lb, "").replace("\n", "  \n")
            if lb in q["answer"]:
                head = f"✅ **{lb}. {o['text']}**" + (" — *your answer*" if lb in chosen else "")
                st.success(f"{head}  \n**Why it's right:** {why}" if why else head)
            elif lb in chosen:
                head = f"❌ **{lb}. {o['text']}** — *your answer*"
                st.error(f"{head}  \n**Why it's wrong:** {why}" if why else head)
            else:
                with st.container(border=True):
                    st.markdown(f"▫️ **{lb}. {o['text']}**" + (f"  \n**Why not:** {why}" if why else ""))
        if intro:
            st.info(intro.replace("\n", "  \n"))
        return
    lines = []
    for o in q["options"]:
        lb = o["label"]
        if lb in q["answer"]:
            mark = "✅"
        elif lb in chosen:
            mark = "❌"
        else:
            mark = "▫️"
        text = f"**{lb}. {o['text']}**" if lb in q["answer"] else f"{lb}. {o['text']}"
        lines.append(f"{mark} {text}")
    st.markdown("  \n".join(lines))
    if q["explanation"]:
        text = q["explanation"].replace("\n", "  \n")  # xuống dòng trong Markdown
        st.info(f"**Explanation:**  \n{text}" if "\n" in q["explanation"] else f"**Explanation:** {text}")
    else:
        st.caption("The book has no explanation for this question.")


# ---------------- tổng kết ----------------

def _summary(conn, p):
    if not p.get("finished"):
        db.finish_session(conn, p["session_id"])
        p["finished"] = True
    res = p["results"]
    n = len(res)
    n_ok = sum(r["correct"] for r in res.values())
    st.subheader("Results")
    c1, c2, c3 = st.columns(3)
    c1.metric("Score", f"{n_ok}/{n}" + (f" ({pct(n_ok / n)})" if n else ""))
    c2.metric("Time", f"{(time.time() - p['started_at']) / 60:.1f} min")
    avg = sum(r["seconds"] for r in res.values()) / n if n else 0
    c3.metric("Average per question", f"{avg:.0f} s")

    questions = {qid: db.get_question(conn, qid) for qid in res}
    questions = {k: v for k, v in questions.items() if v}
    by_ch: dict[str, list[bool]] = {}
    for qid, q in questions.items():
        by_ch.setdefault(q["chapter"], []).append(res[qid]["correct"])
    if len(by_ch) > 1:
        st.markdown("**By chapter**")
        st.dataframe(
            [{"Chapter": c, "Correct": f"{sum(v)}/{len(v)}", "Rate": pct(sum(v) / len(v))} for c, v in by_ch.items()],
            hide_index=True,
            width="stretch",
        )

    wrong = [qid for qid in res if not res[qid]["correct"] and qid in questions]
    cols = st.columns(3)
    if wrong and cols[0].button(f"🔁 Redo {len(wrong)} wrong answers", type="primary"):
        _start(conn, "wrong", wrong)
        st.rerun()
    if cols[1].button("New session"):
        del st.session_state[STATE]
        st.rerun()

    title = "Review all questions" if p["mode"] == "exam" else "Review wrong answers"
    review_ids = list(res) if p["mode"] == "exam" else wrong
    if review_ids:
        st.subheader(title)
        for qid in review_ids:
            q = questions.get(qid)
            if not q:
                continue
            icon = "✅" if res[qid]["correct"] else "❌"
            with st.expander(f"{icon} {q['stem'][:120]}"):
                st.markdown(f"**{q['stem']}**")
                _show_answer(q, res[qid]["chosen"])
                notes_panel(conn, q, f"s{p['session_id']}_{qid}", st.session_state["_notes_lang"])
