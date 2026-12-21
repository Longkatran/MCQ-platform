from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from .. import db
from ..importers import SUPPORTED_EXTENSIONS, parse_json, parse_with_ai, parse_with_rules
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

    up = st.file_uploader("File sách", type=[e.strip(".") for e in SUPPORTED_EXTENSIONS] + ["json"])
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
                "rules": "Tự động theo định dạng (miễn phí, offline, nhanh)",
                "ai": "Dùng AI Claude (cho sách phức tạp, PDF scan, có hình) — tốn phí API",
            }.get,
            horizontal=False,
        )
        model = None
        if method == "ai":
            from ..importers.ai_parser import estimate_cost

            model = st.selectbox("Mô hình", list(AI_MODELS), format_func=AI_MODELS.get)
            n_chunks, cost = estimate_cost(up.name, data)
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
                with st.spinner("Đang đọc..."):
                    result = parse_with_rules(up.name, data)
            else:
                bar = st.progress(0.0, "Đang gửi tới Claude...")

                def progress(i, n, label):
                    bar.progress(i / max(n, 1), f"Đang đọc {label} ({i}/{n})")

                result = parse_with_ai(up.name, data, model=model, on_progress=progress)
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
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Câu hỏi", len(qs))
    c2.metric("Có đáp án", n_ok)
    c3.metric("Có lời giải", sum(bool(q.explanation) for q in qs))
    c4.metric("Chương", len({q.chapter for q in qs}))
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
                "Đáp án": ", ".join(q.answer) or "❌ thiếu",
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
    with st.expander("Định dạng sách được nhận dạng tự động", expanded=True):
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

Nếu sách là **PDF scan**, có **hình vẽ**, bố cục phức tạp, hoặc chế độ tự động báo nhiều câu thiếu đáp án,
hãy chọn chế độ **AI Claude**. Sau khi đọc, bạn luôn được xem trước và có thể sửa từng câu trong
mục **Ngân hàng câu hỏi**.

File **JSON** xuất từ ứng dụng (hoặc cùng cấu trúc) cũng nhập lại được.
"""
        )
