"""Flashcards: think of the answer, flip the card, rate yourself. Ratings feed the review schedule."""
from __future__ import annotations

import random

import streamlit as st

from .. import db
from .common import book_filter_sidebar, get_conn
from .insight_view import notes_language, notes_panel

STATE = "cards"
DECKS = {
    "due": "Due for review first, then new",
    "wrong": "Ones I got wrong",
    "flagged": "Flagged",
    "all": "Shuffle everything",
}


def render():
    conn = get_conn()
    st.session_state["_notes_lang"] = notes_language()
    st.title("🃏 Flashcards")
    s = st.session_state.get(STATE)
    if s is None:
        _setup(conn, book_filter_sidebar(conn, main=True))  # chọn sách ngay đầu trang
    elif s["idx"] >= len(s["ids"]):
        _done(s)
    else:
        _card(conn, s)


def _setup(conn, book_ids):
    st.write("Read the question, answer it **in your head**, then flip the card and be honest: "
             "cards you didn't know come back soon, cards you knew come back later.")
    with st.form("cards_setup"):
        deck = st.radio("Deck", list(DECKS), format_func=DECKS.get, horizontal=True)
        c = st.columns(2)
        chs = c[0].multiselect("Chapters", db.chapters(conn, book_ids), placeholder="All chapters")
        topics = c[1].multiselect("Topics", db.topics(conn, book_ids, chs or None), placeholder="All topics")
        n = st.slider("Cards", 5, 100, 20, step=5)
        go = st.form_submit_button("▶ Start", type="primary")
    if not go:
        return
    pool = [q for q in db.find_questions(conn, book_ids=book_ids, chapters=chs or None, topics=topics or None)
            if q["practicable"]]
    now = db.now().isoformat()
    if deck == "due":
        due = sorted((q for q in pool if q["due_at"] and q["due_at"] <= now), key=lambda q: q["due_at"])
        new = [q for q in pool if q["box"] is None]
        cards = (due + new)[:n]
    elif deck == "wrong":
        cards = sorted((q for q in pool if q["n_wrong"]), key=lambda q: -q["n_wrong"])[:n]
    elif deck == "flagged":
        cards = [q for q in pool if q["flagged"]][:n]
    else:
        cards = random.sample(pool, min(n, len(pool)))
    if not cards:
        st.warning("No cards match. Try another deck or remove the filters.")
        return
    st.session_state[STATE] = {"ids": [q["id"] for q in cards], "idx": 0, "flipped": False, "knew": 0,
                               "session_id": db.start_session(conn, "cards", len(cards))}
    st.rerun()


def _card(conn, s):
    qid = s["ids"][s["idx"]]
    q = db.get_question(conn, qid)
    n = len(s["ids"])
    st.progress(s["idx"] / n, f"Card {s['idx'] + 1} of {n} · knew {s['knew']}")
    with st.container(border=True, key=f"card_{qid}"):
        st.caption(f"{q['chapter']}" + (f" · {q['topic']}" if q["topic"] else ""))
        st.markdown(f"#### {q['stem']}")
        with st.container(key=f"feedback_card_{qid}"):
            for o in q["options"]:
                if s["flipped"] and o["label"] in q["answer"]:
                    st.markdown(f"✅ **{o['label']}. {o['text']}**")
                else:
                    st.markdown(f"{o['label']}. {o['text']}")
        if s["flipped"]:
            if q["explanation"]:
                st.info("**Explanation:**  \n" + q["explanation"].replace("\n", "  \n"))
            notes_panel(conn, q, f"c{s['session_id']}_{qid}", st.session_state["_notes_lang"])

    if not s["flipped"]:
        if st.button("🔄 Flip card", type="primary"):
            s["flipped"] = True
            st.rerun()
        return
    c = st.columns([1, 1, 4])
    if c[0].button("😕 Didn't know", width="stretch"):
        _rate(conn, s, q, knew=False)
    if c[1].button("🙂 Knew it", type="primary", width="stretch"):
        _rate(conn, s, q, knew=True)


def _rate(conn, s, q, knew: bool):
    db.record_attempt(conn, q["id"], q["answer"] if knew else [], knew, None, s["session_id"])
    s["knew"] += knew
    s["idx"] += 1
    s["flipped"] = False
    if s["idx"] >= len(s["ids"]):
        db.finish_session(conn, s["session_id"])
    st.rerun()


def _done(s):
    n = len(s["ids"])
    st.success(f"Deck finished: you knew {s['knew']} of {n} cards.")
    if st.button("New deck", type="primary"):
        st.session_state.pop(STATE, None)
        st.rerun()
