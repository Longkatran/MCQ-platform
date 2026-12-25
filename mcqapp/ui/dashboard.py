from __future__ import annotations

import plotly.express as px
import streamlit as st

from .. import analytics
from .common import BLUE, MASTERY_COLORS, STATUS_ICON, book_filter_sidebar, get_conn, pct, style_fig


def render():
    conn = get_conn()
    book_ids = book_filter_sidebar(conn)
    st.title("📊 Tổng quan")
    ov = analytics.overview(conn, book_ids)
    if ov["n_questions"] == 0:
        st.info("Chưa có sách nào. Vào mục **Nhập sách** để thả file sách vào.")
        return

    c = st.columns(5)
    c[0].metric("Tổng số câu", ov["n_questions"])
    c[1].metric("Đã làm", f"{ov['n_seen']} ({pct(ov['n_seen'] / ov['n_questions'])})")
    c[2].metric("Thành thạo", f"{ov['n_mastered']} ({pct(ov['n_mastered'] / ov['n_questions'])})")
    c[3].metric("Đến hạn ôn", ov["n_due"])
    c[4].metric("Chuỗi ngày học", f"{ov['streak_days']} ngày")
    c = st.columns(5)
    c[0].metric("Độ chính xác", pct(ov["accuracy"]))
    c[1].metric(
        "Độ chính xác 7 ngày",
        pct(ov["accuracy_7d"]),
        None if ov["accuracy_7d"] is None or ov["accuracy"] is None else f"{(ov['accuracy_7d'] - ov['accuracy']) * 100:+.0f} điểm %",
    )
    c[2].metric("Lượt làm hôm nay", ov["attempts_today"])
    c[3].metric("Tổng lượt làm", ov["n_attempts"])
    c[4].metric("Thời gian học", f"{ov['minutes_total']:.0f} phút")

    ch = analytics.group_stats(conn, "chapter", book_ids)
    st.subheader("Gợi ý hôm nay")
    from .. import db

    for tip in analytics.recommendations(ov, ch, db.count_needs_review(conn, book_ids)):
        st.markdown(f"- {tip}")
    b = st.columns(3)
    if b[0].button("▶ Luyện chế độ Thông minh", type="primary"):
        _go_practice({"mode": "smart"})
    weak = analytics.weak_groups(ch)
    if weak and b[1].button("🎯 Luyện điểm yếu"):
        _go_practice({"mode": "weak"})
    if ov["n_due"] and b[2].button("🔁 Ôn câu đến hạn"):
        _go_practice({"mode": "due"})

    st.subheader("Tình trạng từng chương")
    if not ch.empty:
        view = ch.assign(
            **{
                "Trạng thái": ch["status"].map(lambda s: f"{STATUS_ICON.get(s, '')} {s}"),
                "Lý do": ch["reason"],
                "Đã làm": ch["coverage"],
                "Đúng gần đây": ch["recent_accuracy"],
                "Thành thạo": ch["mastered"],
                "Đến hạn": ch["n_due"],
            }
        )
        cols = ["book_title", "chapter", "Trạng thái", "Lý do", "n_questions", "Đã làm", "Đúng gần đây", "Thành thạo", "Đến hạn"]
        st.dataframe(
            view[cols],
            hide_index=True,
            width="stretch",
            column_config={
                "book_title": "Sách",
                "chapter": "Chương",
                "n_questions": "Số câu",
                "Đã làm": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                "Đúng gần đây": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                "Thành thạo": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
            },
        )
        st.caption("Bảng được sắp theo mức ưu tiên ôn luyện: dòng trên cùng là phần nên học trước.")

    left, right = st.columns([3, 2])
    with left:
        daily = analytics.daily_activity(conn, book_ids, days=30)
        fig = px.bar(daily, x="date", y="attempts", title="Số câu làm mỗi ngày (30 ngày)",
                     labels={"date": "", "attempts": "Số câu"}, color_discrete_sequence=[BLUE])
        fig.update_traces(hovertemplate="%{x|%d/%m}: %{y} câu<extra></extra>", marker_line_width=0)
        st.plotly_chart(style_fig(fig), width="stretch")
    with right:
        md = analytics.mastery_distribution(conn, book_ids)
        fig = px.bar(md, x="count", y="level", orientation="h", title="Mức độ ghi nhớ",
                     color="level", color_discrete_map=MASTERY_COLORS, labels={"count": "Số câu", "level": ""},
                     text="count")
        fig.update_traces(hovertemplate="%{y}: %{x} câu<extra></extra>", textposition="outside", cliponaxis=False)
        fig.update_layout(showlegend=False)
        fig.update_yaxes(categoryorder="array", categoryarray=list(MASTERY_COLORS)[::-1])
        st.plotly_chart(style_fig(fig), width="stretch")


def _go_practice(preset: dict):
    st.session_state.pop("practice", None)
    st.session_state["practice_preset"] = preset
    st.switch_page(st.session_state["_pages"]["practice"])
