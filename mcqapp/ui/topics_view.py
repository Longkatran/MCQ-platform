"""Question bank → Topics: split chapters into smaller topics with Claude, rename them."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from .. import db, topics
from . import ai_keys


def topics_panel(conn, book_ids) -> None:
    st.markdown(
        "Chapters (domains) are broad. **Topics** split each one into smaller, concrete areas, so you can see exactly "
        "what you're weak at and practise just that. Claude reads every question in a chapter, proposes 6–15 topics "
        "and puts each question in one of them."
    )
    qs = db.find_questions(conn, book_ids=book_ids)
    if not qs:
        st.info("No questions yet.")
        return
    df = pd.DataFrame([{"Chapter": q["chapter"], "Topic": q["topic"] or "—"} for q in qs])
    summary = df.groupby("Chapter", sort=False).agg(
        Questions=("Topic", "size"), With_topic=("Topic", lambda s: (s != "—").sum()),
        Topics=("Topic", lambda s: s[s != "—"].nunique())).rename(columns={"With_topic": "With a topic"})
    st.dataframe(summary, width="stretch")

    if not ai_keys.anthropic_key(conn):
        ai_keys.no_key_hint(claude_only=True)
    else:
        c = st.columns([2, 1])
        chs = c[0].multiselect("Chapters to organise", db.chapters(conn, book_ids), placeholder="All chapters",
                               key="topic_chs")
        redo = c[1].checkbox("Redo chapters that already have topics", key="topic_redo")
        todo = [q for q in qs if (not chs or q["chapter"] in chs) and (redo or not q["topic"])]
        # luôn gửi cả chương để Claude thấy toàn bộ trước khi đề xuất chủ đề
        todo_ch = {q["chapter"] for q in todo}
        todo = [q for q in qs if q["chapter"] in todo_ch]
        st.caption(f"{len(todo_ch)} chapters, {len(todo)} questions · estimated cost about "
                   f"${topics.estimate_cost(len(todo))}")
        if todo and st.button("🗂 Organise into topics with Claude", type="primary"):
            bar = st.progress(0.0, "Reading the questions...")
            client = ai_keys.claude_client(conn)
            try:
                for chapter, mapping in topics.organise(
                    client, todo, on_progress=lambda i, n, label: bar.progress(i / n, label)
                ):
                    db.set_topics(conn, mapping)
                bar.empty()
                st.success("Done — topics are now available in Practice, Flashcards and Analytics.")
            except Exception as e:
                bar.empty()
                st.error(f"Could not organise topics: {e}")
            st.rerun()

    current = db.topics(conn, book_ids)
    if current:
        st.subheader("Topics")
        counts = pd.DataFrame([{"Chapter": q["chapter"], "Topic": q["topic"]} for q in qs if q["topic"]])
        st.dataframe(counts.value_counts().rename("Questions").reset_index(), hide_index=True, width="stretch")
        with st.form("rename_topic"):
            c = st.columns([2, 2, 1])
            old = c[0].selectbox("Rename topic", current)
            new = c[1].text_input("New name")
            if c[2].form_submit_button("Rename") and new.strip():
                db.rename_topic(conn, old, new.strip(), book_ids)
                st.rerun()
