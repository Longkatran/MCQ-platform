from __future__ import annotations

import streamlit as st

from .. import db, srs
from .common import book_filter_sidebar, get_conn

PAGE_SIZE = 20
METHOD_LABELS = {"rules": "chế độ tự động", "ai": "AI Claude", "json": "file JSON"}


def render():
    conn = get_conn()
    book_ids = book_filter_sidebar(conn)
    st.title("📚 Ngân hàng câu hỏi")

    tab_q, tab_books = st.tabs(["Câu hỏi", "Quản lý sách"])
    with tab_books:
        _books(conn)
    with tab_q:
        _questions(conn, book_ids)


def _questions(conn, book_ids):
    n_review = db.count_needs_review(conn, book_ids)
    c = st.columns([2, 2, 1, 1, 1])
    search = c[0].text_input("Tìm kiếm", placeholder="Từ khóa trong câu hỏi, phương án, lời giải")
    chs = c[1].multiselect("Chương", db.chapters(conn, book_ids), placeholder="Tất cả")
    only_review = c[2].checkbox(f"Cần kiểm tra đáp án ({n_review})", value=bool(n_review))
    only_missing = c[3].checkbox("Thiếu đáp án")
    only_flag = c[4].checkbox("Đã đánh dấu")
    if only_review and n_review:
        st.info(
            "Các câu dưới đây có đáp án **chưa chắc chắn** (OCR đọc không chắc, hoặc bạn đã báo sai). "
            "Xem ảnh cắt từ sách, nếu đúng bấm **✅ Đáp án đúng**, nếu sai thì sửa đáp án rồi bấm **Lưu**. "
            "Câu đã xác nhận mới được đưa vào luyện tập.",
            icon="🔍",
        )
    qs = db.find_questions(conn, book_ids=book_ids, chapters=chs or None, search=search.strip(),
                           only_flagged=only_flag, only_missing_answer=only_missing, only_needs_review=only_review)
    st.caption(f"{len(qs)} câu")
    if not qs:
        return
    n_pages = (len(qs) - 1) // PAGE_SIZE + 1
    page = st.number_input("Trang", 1, n_pages, 1) if n_pages > 1 else 1
    for q in qs[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]:
        icon = "🚩 " if q["flagged"] else ""
        warn = "⚠️ " if not q["has_answer"] else ("🔍 " if q["needs_review"] else "")
        num = f"Câu {q['number']} · " if q["number"] else ""
        with st.expander(f"{warn}{icon}{num}{q['stem'][:110]}"):
            _edit_form(conn, q)


def _edit_form(conn, q):
    box = q["box"]
    st.caption(
        f"{q['book_title']} · {q['chapter']}" + (f" · trang {q['page']}" if q["page"] else "")
        + f" · {srs.mastery_label(box)} · {q['n_attempts']} lượt, sai {q['n_wrong']}"
    )
    if q["needs_review"]:
        st.warning(f"**Cần kiểm tra đáp án:** {q['review_reason'] or 'chưa rõ lý do'}", icon="🔍")
        if q["evidence_png"]:
            st.image(q["evidence_png"], caption=f"Dòng đáp án trong sách (trang {q['page'] or '?'})", width=420)
        st.markdown(f"Đáp án app đọc được: **{', '.join(q['answer']) or '—'}**")
        if q["has_answer"] and st.button("✅ Đáp án đúng", key=f"ok_{q['id']}", type="primary"):
            db.confirm_answer(conn, q["id"])
            st.toast("Đã xác nhận — câu này sẽ có trong luyện tập")
            st.rerun()
    with st.form(f"edit_{q['id']}"):
        stem = st.text_area("Câu hỏi", q["stem"], height=100)
        opts = []
        for o in q["options"]:
            opts.append({"label": o["label"], "text": st.text_input(f"Phương án {o['label']}", o["text"], key=f"o_{q['id']}_{o['label']}")})
        labels = [o["label"] for o in q["options"]]
        answer = st.multiselect("Đáp án đúng", labels, default=[a for a in q["answer"] if a in labels])
        explanation = st.text_area("Lời giải", q["explanation"], height=100)
        c = st.columns(2)
        chapter = c[0].text_input("Chương", q["chapter"])
        topic = c[1].text_input("Chủ đề", q["topic"])
        note = st.text_input("Ghi chú của bạn", q["note"])
        c = st.columns([1, 1, 1, 3])
        save = c[0].form_submit_button("Lưu", type="primary")
        flag = c[1].form_submit_button("Bỏ đánh dấu" if q["flagged"] else "🚩 Đánh dấu")
        delete = c[2].form_submit_button("🗑 Xóa")
    if save:
        db.update_question(conn, q["id"], stem=stem, options=opts, answer=answer, explanation=explanation,
                           chapter=chapter, topic=topic, note=note)
        st.toast("Đã lưu")
        st.rerun()
    if flag:
        db.set_flag(conn, q["id"], not q["flagged"])
        st.rerun()
    if delete:
        db.delete_question(conn, q["id"])
        st.toast("Đã xóa câu hỏi")
        st.rerun()


def _books(conn):
    books = db.list_books(conn)
    if not books:
        st.info("Chưa có sách nào.")
        return
    for b in books:
        with st.container(border=True):
            c = st.columns([4, 1, 1])
            title = c[0].text_input("Tên sách", b["title"], key=f"bt_{b['id']}")
            c[0].caption(f"{b['n_questions']} câu · file {b['filename']} · đọc bằng {METHOD_LABELS.get(b['method'], b['method'])} · nhập lúc {b['imported_at'][:16].replace('T', ' ')}")
            if c[1].button("Đổi tên", key=f"rn_{b['id']}") and title.strip():
                db.rename_book(conn, b["id"], title.strip())
                st.rerun()
            confirm_key = f"confirm_del_{b['id']}"
            if st.session_state.get(confirm_key):
                st.warning("Xóa sách sẽ xóa luôn toàn bộ câu hỏi và lịch sử làm bài của sách này.")
                d = st.columns([1, 1, 4])
                if d[0].button("Xóa hẳn", key=f"yes_{b['id']}", type="primary"):
                    db.delete_book(conn, b["id"])
                    st.session_state.pop(confirm_key)
                    st.rerun()
                if d[1].button("Hủy", key=f"no_{b['id']}"):
                    st.session_state.pop(confirm_key)
                    st.rerun()
            elif c[2].button("🗑 Xóa", key=f"del_{b['id']}"):
                st.session_state[confirm_key] = True
                st.rerun()
    st.download_button(
        "⬇️ Xuất toàn bộ ngân hàng câu hỏi (JSON)",
        db.export_json(conn),
        file_name="ngan_hang_cau_hoi.json",
        mime="application/json",
    )
