from __future__ import annotations

import plotly.express as px
import streamlit as st

from .. import analytics
from .common import BLUE, STATUS_ICON, book_filter_sidebar, get_conn, style_fig


def render():
    conn = get_conn()
    book_ids = book_filter_sidebar(conn)
    st.title("🔎 Phân tích chi tiết")

    by = st.radio("Phân tích theo", ["chapter", "topic"], horizontal=True,
                  format_func={"chapter": "Chương", "topic": "Chủ đề (khi nhập bằng AI)"}.get)
    df = analytics.group_stats(conn, by, book_ids)
    if df.empty or df["n_attempts"].sum() == 0:
        st.info("Chưa có dữ liệu làm bài. Hãy luyện vài câu trước." if not df.empty else
                "Không có dữ liệu chủ đề. Chủ đề chỉ có khi nhập sách bằng chế độ AI.")
        if df.empty:
            return

    label = "Chương" if by == "chapter" else "Chủ đề"
    practiced = df[df["n_attempts"] > 0].copy()
    if not practiced.empty:
        practiced = practiced.sort_values("recent_accuracy")
        practiced["acc_pct"] = practiced["recent_accuracy"] * 100
        fig = px.bar(
            practiced, x="acc_pct", y=by, orientation="h",
            title=f"Độ chính xác gần đây theo {label.lower()} ({analytics.RECENT_WINDOW} lượt gần nhất)",
            labels={"acc_pct": "% đúng", by: ""}, color_discrete_sequence=[BLUE],
            custom_data=["n_attempts", "status"],
        )
        fig.update_traces(hovertemplate="%{y}<br>Đúng %{x:.0f}% · %{customdata[0]} lượt · %{customdata[1]}<extra></extra>")
        fig.add_vline(x=analytics.WEAK_ACCURACY * 100, line_dash="dot", line_color="#dc3c3d",
                      annotation_text="ngưỡng yếu", annotation_position="top")
        fig.update_xaxes(range=[0, 105])
        st.plotly_chart(style_fig(fig, height=max(260, 36 * len(practiced) + 80)), width="stretch")

    st.subheader(f"Bảng theo {label.lower()}")
    view = df.assign(**{"Trạng thái": df["status"].map(lambda s: f"{STATUS_ICON.get(s, '')} {s}")})
    st.dataframe(
        view[["book_title", by, "Trạng thái", "reason", "n_questions", "n_seen", "n_attempts", "accuracy",
              "recent_accuracy", "mastered", "n_due", "avg_seconds", "last_practiced"]],
        hide_index=True,
        width="stretch",
        column_config={
            "book_title": "Sách", by: label, "reason": "Lý do", "n_questions": "Số câu", "n_seen": "Đã làm",
            "n_attempts": "Lượt làm",
            "accuracy": st.column_config.NumberColumn("Đúng (tổng)", format="percent"),
            "recent_accuracy": st.column_config.NumberColumn("Đúng gần đây", format="percent"),
            "mastered": st.column_config.ProgressColumn("Thành thạo", format="percent", min_value=0, max_value=1),
            "n_due": "Đến hạn", "avg_seconds": st.column_config.NumberColumn("Giây/câu", format="%.0f"),
            "last_practiced": st.column_config.DatetimeColumn("Luyện lần cuối", format="DD/MM/YYYY HH:mm"),
        },
    )
    with st.expander("Cách xếp loại"):
        st.markdown(
            f"""
- 🔴 **Cần cải thiện**: tỉ lệ đúng trong {analytics.RECENT_WINDOW} lượt gần nhất dưới {analytics.WEAK_ACCURACY:.0%} (khi đã có ít nhất {analytics.MIN_ATTEMPTS} lượt). Bạn chưa nắm phần này, nên đọc lại lý thuyết.
- 🟠 **Cần ôn tập**: nhiều câu đến hạn ôn theo lịch lặp lại ngắt quãng, hoặc đã {analytics.STALE_DAYS} ngày trở lên chưa luyện. Bạn từng làm được nhưng có nguy cơ quên.
- 🔵 **Đang luyện**: mới làm dưới một nửa số câu.
- 🟢 **Khá** / ✅ **Vững**: đúng từ {analytics.GOOD_ACCURACY:.0%} trở lên và đa số câu đã thành thạo.
"""
        )

    daily = analytics.daily_activity(conn, book_ids, days=30)
    d = daily.dropna(subset=["accuracy"])
    if len(d) >= 2:
        d = d.assign(acc_pct=d["accuracy"] * 100)
        fig = px.line(d, x="date", y="acc_pct", markers=True, title="Độ chính xác theo ngày",
                      labels={"date": "", "acc_pct": "% đúng"}, color_discrete_sequence=[BLUE])
        fig.update_traces(line_width=2, marker_size=8, hovertemplate="%{x|%d/%m}: %{y:.0f}% đúng<extra></extra>")
        fig.update_yaxes(range=[0, 105])
        st.plotly_chart(style_fig(fig), width="stretch")

    st.subheader("Những câu hay sai nhất")
    hard = analytics.hardest_questions(conn, book_ids)
    if hard.empty:
        st.caption("Chưa có câu nào làm sai.")
    else:
        st.dataframe(
            hard[["chapter", "number", "stem", "attempts", "wrong", "accuracy"]],
            hide_index=True, width="stretch",
            column_config={"chapter": "Chương", "number": "Số", "stem": "Câu hỏi", "attempts": "Lượt",
                           "wrong": "Sai", "accuracy": st.column_config.NumberColumn("Tỉ lệ đúng", format="percent")},
        )
