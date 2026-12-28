from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from .. import db
from ..importers import SUPPORTED_EXTENSIONS, parse_json, parse_with_ai, parse_with_rules, pdf_page_count
from .common import get_conn, has_claude_credentials

AI_MODELS = {
    "claude-opus-5-5": "Claude Opus 5.5 — chính xác nhất (mặc định)",
    "claude-sonnet-5-5": "Claude Sonnet 5.5 — rẻ hơn ~2 lần",
    "claude-haiku-5-5": "Claude Haiku 5.5 — rẻ nhất, cho sách định dạng đơn giản",
}


def render():
    conn = get_conn()
    st.title("📥 Nhập sách")
    st.write(
        "Thả file sách vào đây. Ứng dụng sẽ tách từng câu hỏi, các phương án, đáp án và lời giải "
        "rồi lưu vào ngân hàng câu hỏi để bạn luyện tập."
    )

    up = st.file_uploader("File sách", type=[e.strip(".") for e in SUPPORTED_EXTENSIONS] + ["json"],
                          label_visibility="collapsed")
    if up is None:
        _format_help()
        return

    data = up.getvalue()
    is_json = up.name.lower().endswith(".json")
    if not is_json:
        method = st.radio(
            "Cách đọc sách",
            ["rules", "ai"],
            format_func={
                "rules": "Tự động theo định dạng (miễn phí; PDF scan được nhận dạng chữ bằng OCR)",
                "ai": "Dùng AI Claude (cho sách bố cục phức tạp, có hình) — tốn phí API",
            }.get,
            horizontal=False,
        )
        page_range, ocr_lang = None, "eng+vie"
        if up.name.lower().endswith(".pdf"):
            n_pages = pdf_page_count(data)
            c1, c2, c3 = st.columns([1, 1, 2])
            p_from = c1.number_input("Từ trang", 1, n_pages, 1)
            p_to = c2.number_input("Đến trang", 1, n_pages, n_pages)
            if p_to < p_from:
                st.error("“Đến trang” phải lớn hơn hoặc bằng “Từ trang”.")
                return
            page_range = (int(p_from), int(p_to))
            if method == "rules":
                ocr_lang = c3.selectbox(
                    "Ngôn ngữ sách (cho OCR trang scan)", ["eng+vie", "vie", "eng"],
                    format_func={"eng+vie": "Tiếng Việt và Anh", "vie": "Tiếng Việt", "eng": "Tiếng Anh"}.get,
                )
            st.caption(
                f"Sách có {n_pages} trang. Bỏ qua các trang mục lục, lời nói đầu để đọc nhanh hơn. "
                "Trang scan được nhận dạng chữ (OCR), mất khoảng 1–2 giây mỗi trang."
            )
        model = None
        if method == "ai":
            from ..importers.ai_parser import estimate_cost

            model = st.selectbox("Mô hình", list(AI_MODELS), format_func=AI_MODELS.get)
            n_chunks, cost = estimate_cost(up.name, data, page_range)
            st.info(f"Sẽ gửi {n_chunks} đoạn tới Claude. Chi phí ước tính với Opus 5.5: khoảng **${cost}**.")
            if not has_claude_credentials():
                st.warning(
                    "Chưa thấy thông tin đăng nhập Anthropic. Chạy `ant auth login` trong terminal "
                    "(hoặc đặt biến môi trường `ANTHROPIC_API_KEY`) rồi khởi động lại ứng dụng."
                )
    else:
        method, model = "json", None

    if st.button("Đọc sách", type="primary"):
        try:
            if method == "json":
                result = parse_json(data)
            elif method == "rules":
                bar = st.progress(0.0, "Đang đọc...")

                def ocr_progress(i, n, label):
                    bar.progress(i / max(n, 1), f"Đang nhận dạng chữ (OCR) {label}: {i}/{n} trang scan")

                result = parse_with_rules(up.name, data, page_range=page_range, ocr_lang=ocr_lang,
                                          on_progress=ocr_progress)
                bar.empty()
            else:
                bar = st.progress(0.0, "Đang gửi tới Claude...")

                def progress(i, n, label):
                    bar.progress(i / max(n, 1), f"Đang đọc {label} ({i}/{n})")

                result = parse_with_ai(up.name, data, model=model, on_progress=progress, page_range=page_range)
                bar.empty()
        except Exception as e:  # hiển thị lỗi thân thiện thay vì trang lỗi
            st.error(f"Không đọc được file: {e}")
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
    c1.metric("Câu hỏi", len(qs))
    c2.metric("Có đáp án", n_ok)
    c3.metric("Đáp án chắc chắn", n_ok - n_review, help="Đáp án lấy từ chữ trong file, hoặc OCR đọc 2 lần độc lập đều khớp")
    c4.metric("Cần kiểm tra", n_review, help="Đáp án OCR chưa chắc chắn: xác nhận trong Ngân hàng câu hỏi trước khi luyện")
    c5.metric("Chương", len({q.chapter for q in qs}))
    for w in result.warnings[:20]:
        st.warning(w)
    if len(result.warnings) > 20:
        st.caption(f"... và {len(result.warnings) - 20} cảnh báo khác.")
    if not qs:
        return

    df = pd.DataFrame(
        [
            {
                "Chương": q.chapter,
                "Số": q.number,
                "Câu hỏi": q.stem,
                "Phương án": " | ".join(f"{o.label}. {o.text}" for o in q.options),
                "Đáp án": (", ".join(q.answer) + (" 🔍" if q.needs_review else "")) or "❌ thiếu",
                "Lời giải": q.explanation,
                "Trang": q.page,
            }
            for q in qs
        ]
    )
    st.subheader("Xem trước")
    st.dataframe(df, width="stretch", height=380, hide_index=True)

    with st.expander("Kiểm tra theo chương"):
        by_ch = df.groupby("Chương", sort=False).agg(
            Số_câu=("Câu hỏi", "size"), Thiếu_đáp_án=("Đáp án", lambda s: (s == "❌ thiếu").sum())
        )
        st.dataframe(by_ch, width="stretch")

    st.subheader("Lưu vào ngân hàng")
    title = st.text_input("Tên sách", value=Path(up.name).stem.replace("_", " ").replace("-", " ").strip())
    if n_ok < len(qs):
        st.caption(f"{len(qs) - n_ok} câu thiếu đáp án vẫn được lưu nhưng sẽ không xuất hiện khi luyện tập cho tới khi bạn bổ sung đáp án.")
    if st.button("💾 Lưu sách", type="primary", disabled=not title.strip()):
        book_id, added = db.add_book(conn, title.strip(), up.name, meta[1], qs)
        st.session_state.pop("import_result", None)
        st.success(f"Đã lưu {added} câu vào sách “{title}”. Vào mục **Luyện tập** để bắt đầu.")
        st.balloons()


def _format_help():
    with st.expander("Định dạng sách nào đọc được?", expanded=False):
        st.markdown(
            """
Chế độ **tự động** nhận ra hầu hết sách có cấu trúc rõ ràng, ví dụ:

```text
CHƯƠNG 1: SINH LÝ TIM MẠCH
Câu 1. Nút xoang nhĩ nằm ở vị trí nào?        (hoặc "1.", "Question 1:")
A. Thành nhĩ phải      B. Vách liên thất       (mỗi dòng một phương án hoặc chung dòng)
C. Thành nhĩ trái      D. Đáy thất phải
Đáp án: A                                       (hoặc "Answer: A", "ĐA: A", hoặc *A. đánh dấu sao)
Giải thích: ...                                 (hoặc "Lời giải:", "Explanation:")
```

Đáp án/lời giải đặt riêng ở **cuối chương hoặc cuối sách** cũng được:

```text
ĐÁP ÁN                    ĐÁP ÁN VÀ LỜI GIẢI
1.A  2.C  3.B   hoặc      Câu 1: A. Vì ...
```

**PDF scan** (mỗi trang là ảnh) cũng đọc được ở chế độ tự động: app nhận dạng chữ bằng OCR (khoảng 1–2 giây mỗi trang)
và **đọc chữ cái đáp án hai lần** để kiểm tra. Câu nào đáp án chưa chắc chắn sẽ được đánh dấu 🔍 *Cần kiểm tra*,
kèm ảnh gốc trong sách, và chưa được đưa vào luyện tập cho tới khi bạn xác nhận.

Nếu sách có **hình vẽ**, bố cục phức tạp, hoặc chế độ tự động báo nhiều câu thiếu đáp án, hãy thử chế độ **AI Claude**.
Sau khi đọc, bạn luôn được xem trước và có thể sửa từng câu trong mục **Ngân hàng câu hỏi**.

File **JSON** xuất từ ứng dụng (hoặc cùng cấu trúc) cũng nhập lại được.
"""
        )
