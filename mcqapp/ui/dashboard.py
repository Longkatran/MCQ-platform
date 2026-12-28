from __future__ import annotations

import plotly.express as px
import streamlit as st

from .. import analytics
from .common import BLUE, MASTERY_COLORS, STATUS_ICON, book_filter_sidebar, get_conn, pct, style_fig


def render():
    conn = get_conn()
    book_ids = book_filter_sidebar(conn)
    st.title("📊 Dashboard")
    ov = analytics.overview(conn, book_ids)
    if ov["n_questions"] == 0:
        st.info("No books yet. Go to **Import a book** and drop in a book file.")
        return

    c = st.columns(5)
    c[0].metric("Questions", ov["n_questions"])
    c[1].metric("Answered", f"{ov['n_seen']} ({pct(ov['n_seen'] / ov['n_questions'])})")
    c[2].metric("Mastered", f"{ov['n_mastered']} ({pct(ov['n_mastered'] / ov['n_questions'])})")
    c[3].metric("Due for review", ov["n_due"])
    c[4].metric("Study streak", f"{ov['streak_days']} days")
    c = st.columns(5)
    c[0].metric("Accuracy", pct(ov["accuracy"]))
    c[1].metric(
        "Accuracy, last 7 days",
        pct(ov["accuracy_7d"]),
        None if ov["accuracy_7d"] is None or ov["accuracy"] is None else f"{(ov['accuracy_7d'] - ov['accuracy']) * 100:+.0f} pts",
    )
    c[2].metric("Answered today", ov["attempts_today"])
    c[3].metric("Total attempts", ov["n_attempts"])
    c[4].metric("Study time", f"{ov['minutes_total']:.0f} min")

    ch = analytics.group_stats(conn, "chapter", book_ids)
    st.subheader("Today's suggestions")
    from .. import db

    for tip in analytics.recommendations(ov, ch, db.count_needs_review(conn, book_ids)):
        st.markdown(f"- {tip}")
    b = st.columns(3)
    if b[0].button("▶ Practise in Smart mode", type="primary"):
        _go_practice({"mode": "smart"})
    weak = analytics.weak_groups(ch)
    if weak and b[1].button("🎯 Practise weak areas"):
        _go_practice({"mode": "weak"})
    if ov["n_due"] and b[2].button("🔁 Review due questions"):
        _go_practice({"mode": "due"})

    st.subheader("Chapter status")
    if not ch.empty:
        view = ch.assign(
            **{
                "Status": ch["status"].map(lambda s: f"{STATUS_ICON.get(s, '')} {s}"),
                "Why": ch["reason"],
                "Done": ch["coverage"],
                "Recent accuracy": ch["recent_accuracy"],
                "Mastered": ch["mastered"],
                "Due": ch["n_due"],
            }
        )
        cols = ["book_title", "chapter", "Status", "Why", "n_questions", "Done", "Recent accuracy", "Mastered", "Due"]
        st.dataframe(
            view[cols],
            hide_index=True,
            width="stretch",
            column_config={
                "book_title": "Book",
                "chapter": "Chapter",
                "n_questions": "Questions",
                "Done": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                "Recent accuracy": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                "Mastered": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
            },
        )
        st.caption("Sorted by study priority: the top row is what to study first.")

    tp = analytics.group_stats(conn, "topic", book_ids)
    if not tp.empty and tp["n_attempts"].sum() > 0:
        st.subheader("Topics to focus on")
        top = tp[tp["n_attempts"] > 0].head(5)
        st.dataframe(
            top.assign(Status=top["status"].map(lambda s: f"{STATUS_ICON.get(s, '')} {s}"))[
                ["topic", "Status", "reason", "recent_accuracy", "n_questions"]
            ],
            hide_index=True, width="stretch",
            column_config={"topic": "Topic", "reason": "Why", "n_questions": "Questions",
                           "recent_accuracy": st.column_config.ProgressColumn("Recent accuracy", format="percent",
                                                                              min_value=0, max_value=1)},
        )
        st.caption("Topics are smaller than chapters. Practise one in **Practice → Limit to topics**.")

    left, right = st.columns([3, 2])
    with left:
        daily = analytics.daily_activity(conn, book_ids, days=30)
        fig = px.bar(daily, x="date", y="attempts", title="Questions answered per day (30 days)",
                     labels={"date": "", "attempts": "Questions"}, color_discrete_sequence=[BLUE])
        fig.update_traces(hovertemplate="%{x|%b %d}: %{y} questions<extra></extra>", marker_line_width=0)
        st.plotly_chart(style_fig(fig), width="stretch")
    with right:
        md = analytics.mastery_distribution(conn, book_ids)
        fig = px.bar(md, x="count", y="level", orientation="h", title="Memory level",
                     color="level", color_discrete_map=MASTERY_COLORS, labels={"count": "Questions", "level": ""},
                     text="count")
        fig.update_traces(hovertemplate="%{y}: %{x} questions<extra></extra>", textposition="outside", cliponaxis=False)
        fig.update_layout(showlegend=False)
        fig.update_yaxes(categoryorder="array", categoryarray=list(MASTERY_COLORS)[::-1])
        st.plotly_chart(style_fig(fig), width="stretch")


def _go_practice(preset: dict):
    st.session_state.pop("practice", None)
    st.session_state["practice_preset"] = preset
    st.switch_page(st.session_state["_pages"]["practice"])
