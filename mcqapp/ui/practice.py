from __future__ import annotations

import time

import streamlit as st

from .. import analytics, db
from .common import book_filter_sidebar, get_conn, pct

STATE = "practice"


def render():
    conn = get_conn()
    book_ids = book_filter_sidebar(conn)
    st.title("✍️ Luyện tập")
    p = st.session_state.get(STATE)
    if p is None:
        _setup(conn, book_ids)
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
            f"{n_review} câu đang **chờ kiểm tra đáp án** nên chưa được đưa vào luyện tập. "
            "Vào **Ngân hàng câu hỏi** → tích *Cần kiểm tra đáp án* để đối chiếu với ảnh trong sách.",
            icon="🔍",
        )
    if not pool:
        st.info("Chưa có câu hỏi nào có đáp án. Hãy vào **Nhập sách** trước.")
        return
    now_iso = db.now().isoformat()
    n_due = sum(1 for q in pool if q["due_at"] and q["due_at"] <= now_iso)
    n_new = sum(1 for q in pool if q["box"] is None)
    n_wrong = sum(1 for q in pool if q["n_wrong"])
    n_flag = sum(1 for q in pool if q["flagged"])
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Đến hạn ôn", n_due)
    c2.metric("Chưa làm", n_new)
    c3.metric("Từng làm sai", n_wrong)
    c4.metric("Đã đánh dấu", n_flag)

    preset = st.session_state.pop("practice_preset", None) or {}
    modes = list(db.PRACTICE_MODES)
    with st.form("setup"):
        mode = st.selectbox(
            "Chế độ", modes, index=modes.index(preset.get("mode", "smart")), format_func=db.PRACTICE_MODES.get
        )
        all_ch = db.chapters(conn, book_ids)
        chs = st.multiselect(
            "Giới hạn trong chương (để trống = tất cả)", all_ch,
            default=[c for c in preset.get("chapters", []) if c in all_ch], placeholder="Tất cả chương",
        )
        n = st.slider("Số câu", 5, 100, preset.get("n", 20), step=5)
        go = st.form_submit_button("Bắt đầu", type="primary")
    with st.expander("Các chế độ hoạt động thế nào?"):
        st.markdown(
            """
- **Thông minh**: ưu tiên câu đến hạn ôn, rồi câu hay sai chưa thuộc, rồi câu mới. Nên dùng hằng ngày.
- **Ôn tập câu đến hạn**: theo lịch lặp lại ngắt quãng. Câu trả lời đúng sẽ được hẹn ôn lại sau 1 → 3 → 7 → 16 → 35 ngày; trả lời sai thì phải ôn lại ngay.
- **Tập trung điểm yếu**: lấy câu từ các chương có độ chính xác gần đây thấp và các câu bạn hay sai.
- **Thi thử**: không hiện đáp án từng câu, chấm điểm ở cuối bài.
"""
        )
    if not go:
        return
    weak = []
    if mode == "weak":
        weak = analytics.weak_groups(analytics.group_stats(conn, "chapter", book_ids))
    ids = db.pick_questions(conn, mode, n, book_ids=book_ids, chapter_filter=chs or None, weak_chapters=weak)
    if not ids:
        st.warning("Không có câu nào phù hợp với chế độ này. Hãy chọn chế độ khác (vd *Câu mới chưa làm*).")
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
    top[0].progress(p["idx"] / len(p["ids"]), f"Câu {p['idx'] + 1}/{len(p['ids'])} · {db.PRACTICE_MODES[p['mode']]}")
    if top[1].button("Kết thúc", help="Dừng và xem kết quả"):
        p["ids"] = p["ids"][: p["idx"] + (1 if done else 0)]
        p["idx"] = len(p["ids"])
        st.rerun()

    meta = f"{q['book_title']} · {q['chapter']}" + (f" · Câu {q['number']}" if q["number"] else "")
    if q["topic"]:
        meta += f" · {q['topic']}"
    st.caption(meta)
    st.markdown(f"#### {q['stem']}")
    multi = len(q["answer"]) > 1
    if multi:
        st.caption(f"Chọn {len(q['answer'])} đáp án đúng.")

    key = f"ans_{p['session_id']}_{qid}"
    labels = [o["label"] for o in q["options"]]
    texts = {o["label"]: o["text"] for o in q["options"]}
    if not done:
        if multi:
            chosen = [lb for lb in labels if st.checkbox(f"**{lb}.** {texts[lb]}", key=f"{key}_{lb}")]
        else:
            pick = st.radio(
                "Chọn đáp án", labels, index=None, key=key, format_func=lambda lb: f"{lb}. {texts[lb]}",
                label_visibility="collapsed",
            )
            chosen = [pick] if pick else []
        cols = st.columns([1, 1, 4])
        if cols[0].button("Trả lời", type="primary", disabled=not chosen):
            correct = sorted(chosen) == sorted(q["answer"])
            seconds = round(time.time() - p["shown_at"], 1)
            db.record_attempt(conn, qid, chosen, correct, seconds, p["session_id"])
            p["results"][qid] = {"chosen": chosen, "correct": correct, "seconds": seconds}
            if exam:
                _next(p)
            st.rerun()
        if cols[1].button("Bỏ qua", help="Để câu này xuống cuối bài"):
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
    cols = st.columns([1, 1, 1, 3])
    if cols[0].button("Câu tiếp →", type="primary"):
        _next(p)
        st.rerun()
    flag_label = "🚩 Bỏ đánh dấu" if q["flagged"] else "🚩 Đánh dấu"
    if cols[1].button(flag_label, help="Đánh dấu câu để xem lại / sửa sau"):
        db.set_flag(conn, qid, not q["flagged"])
        st.rerun()
    if q["needs_review"]:
        cols[2].caption("⚠️ Đã báo đáp án sai")
    elif cols[2].button("⚠️ Báo đáp án sai", help="Tạm loại câu này khỏi luyện tập để bạn kiểm tra lại trong Ngân hàng câu hỏi"):
        db.report_wrong_answer(conn, qid)
        st.toast("Đã chuyển câu này sang mục cần kiểm tra")
        st.rerun()


def _next(p):
    p["idx"] += 1
    p["shown_at"] = time.time()


def _show_answer(q: dict, chosen: list[str]):
    correct = sorted(chosen) == sorted(q["answer"])
    if correct:
        st.success("✅ Chính xác!")
    else:
        st.error(f"❌ Chưa đúng. Đáp án đúng: **{', '.join(q['answer'])}**")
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
        st.info(f"**Giải thích:**  \n{text}" if "\n" in q["explanation"] else f"**Giải thích:** {text}")
    else:
        st.caption("Sách không có lời giải cho câu này.")


# ---------------- tổng kết ----------------

def _summary(conn, p):
    if not p.get("finished"):
        db.finish_session(conn, p["session_id"])
        p["finished"] = True
    res = p["results"]
    n = len(res)
    n_ok = sum(r["correct"] for r in res.values())
    st.subheader("Kết quả")
    c1, c2, c3 = st.columns(3)
    c1.metric("Điểm", f"{n_ok}/{n}" + (f" ({pct(n_ok / n)})" if n else ""))
    c2.metric("Thời gian", f"{(time.time() - p['started_at']) / 60:.1f} phút")
    avg = sum(r["seconds"] for r in res.values()) / n if n else 0
    c3.metric("Trung bình mỗi câu", f"{avg:.0f} giây")

    questions = {qid: db.get_question(conn, qid) for qid in res}
    questions = {k: v for k, v in questions.items() if v}
    by_ch: dict[str, list[bool]] = {}
    for qid, q in questions.items():
        by_ch.setdefault(q["chapter"], []).append(res[qid]["correct"])
    if len(by_ch) > 1:
        st.markdown("**Theo chương**")
        st.dataframe(
            [{"Chương": c, "Đúng": f"{sum(v)}/{len(v)}", "Tỉ lệ": pct(sum(v) / len(v))} for c, v in by_ch.items()],
            hide_index=True,
            width="stretch",
        )

    wrong = [qid for qid in res if not res[qid]["correct"] and qid in questions]
    cols = st.columns(3)
    if wrong and cols[0].button(f"🔁 Làm lại {len(wrong)} câu sai", type="primary"):
        _start(conn, "wrong", wrong)
        st.rerun()
    if cols[1].button("Phiên mới"):
        del st.session_state[STATE]
        st.rerun()

    title = "Xem lại tất cả câu" if p["mode"] == "exam" else "Xem lại câu sai"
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
