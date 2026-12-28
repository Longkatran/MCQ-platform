from __future__ import annotations

import plotly.express as px
import streamlit as st

from .. import analytics
from .common import BLUE, STATUS_ICON, book_filter_sidebar, get_conn, style_fig


def render():
    conn = get_conn()
    book_ids = book_filter_sidebar(conn)
    st.title("🔎 Analytics")

    by = st.radio("Analyse by", ["chapter", "topic"], horizontal=True,
                  format_func={"chapter": "Chapter", "topic": "Topic (books imported with AI)"}.get)
    df = analytics.group_stats(conn, by, book_ids)
    if df.empty or df["n_attempts"].sum() == 0:
        st.info("No practice data yet. Answer a few questions first." if not df.empty else
                "No topic data. Topics are only available for books imported with AI mode.")
        if df.empty:
            return

    label = "Chapter" if by == "chapter" else "Topic"
    practiced = df[df["n_attempts"] > 0].copy()
    if not practiced.empty:
        practiced = practiced.sort_values("recent_accuracy")
        practiced["acc_pct"] = practiced["recent_accuracy"] * 100
        fig = px.bar(
            practiced, x="acc_pct", y=by, orientation="h",
            title=f"Recent accuracy by {label.lower()} (last {analytics.RECENT_WINDOW} attempts)",
            labels={"acc_pct": "% correct", by: ""}, color_discrete_sequence=[BLUE],
            custom_data=["n_attempts", "status"],
        )
        fig.update_traces(hovertemplate="%{y}<br>%{x:.0f}% correct · %{customdata[0]} attempts · %{customdata[1]}<extra></extra>")
        fig.add_vline(x=analytics.WEAK_ACCURACY * 100, line_dash="dot", line_color="#dc3c3d",
                      annotation_text="weak threshold", annotation_position="top")
        fig.update_xaxes(range=[0, 105])
        st.plotly_chart(style_fig(fig, height=max(260, 36 * len(practiced) + 80)), width="stretch")

    st.subheader(f"Table by {label.lower()}")
    view = df.assign(**{"Status": df["status"].map(lambda s: f"{STATUS_ICON.get(s, '')} {s}")})
    st.dataframe(
        view[["book_title", by, "Status", "reason", "n_questions", "n_seen", "n_attempts", "accuracy",
              "recent_accuracy", "mastered", "n_due", "avg_seconds", "last_practiced"]],
        hide_index=True,
        width="stretch",
        column_config={
            "book_title": "Book", by: label, "reason": "Why", "n_questions": "Questions", "n_seen": "Answered",
            "n_attempts": "Attempts",
            "accuracy": st.column_config.NumberColumn("Accuracy (all)", format="percent"),
            "recent_accuracy": st.column_config.NumberColumn("Recent accuracy", format="percent"),
            "mastered": st.column_config.ProgressColumn("Mastered", format="percent", min_value=0, max_value=1),
            "n_due": "Due", "avg_seconds": st.column_config.NumberColumn("Sec/question", format="%.0f"),
            "last_practiced": st.column_config.DatetimeColumn("Last practised", format="YYYY-MM-DD HH:mm"),
        },
    )
    with st.expander("How chapters are rated"):
        st.markdown(
            f"""
- 🔴 **Needs improvement**: under {analytics.WEAK_ACCURACY:.0%} correct in the last {analytics.RECENT_WINDOW} attempts (once there are at least {analytics.MIN_ATTEMPTS}). You haven't got this part yet; re-read the theory.
- 🟠 **Due for revision**: many questions due for review on the spaced-repetition schedule, or not practised for {analytics.STALE_DAYS}+ days. You knew it, but you may be forgetting.
- 🔵 **In progress**: less than half of the questions answered, or too few attempts to rate yet.
- 🟢 **Good** / ✅ **Strong**: {analytics.WEAK_ACCURACY:.0%}+ correct; Strong means {analytics.GOOD_ACCURACY:.0%}+ correct with most questions mastered.
"""
        )

    daily = analytics.daily_activity(conn, book_ids, days=30)
    d = daily.dropna(subset=["accuracy"])
    if len(d) >= 2:
        d = d.assign(acc_pct=d["accuracy"] * 100)
        fig = px.line(d, x="date", y="acc_pct", markers=True, title="Accuracy per day",
                      labels={"date": "", "acc_pct": "% correct"}, color_discrete_sequence=[BLUE])
        fig.update_traces(line_width=2, marker_size=8, hovertemplate="%{x|%b %d}: %{y:.0f}% correct<extra></extra>")
        fig.update_yaxes(range=[0, 105])
        st.plotly_chart(style_fig(fig), width="stretch")

    st.subheader("Most often wrong")
    hard = analytics.hardest_questions(conn, book_ids)
    if hard.empty:
        st.caption("No wrong answers yet.")
    else:
        st.dataframe(
            hard[["chapter", "number", "stem", "attempts", "wrong", "accuracy"]],
            hide_index=True, width="stretch",
            column_config={"chapter": "Chapter", "number": "No.", "stem": "Question", "attempts": "Attempts",
                           "wrong": "Wrong", "accuracy": st.column_config.NumberColumn("Accuracy", format="percent")},
        )
