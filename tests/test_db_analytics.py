from datetime import datetime, timedelta

from mcqapp import analytics, db, srs
from mcqapp.models import Option, ParsedQuestion


def make_q(ch, n, ans="A"):
    return ParsedQuestion(chapter=ch, number=n, stem=f"{ch} câu {n}?", options=[Option("A", "x"), Option("B", "y")], answer=[ans])


def setup_db():
    conn = db.connect(":memory:")
    qs = [make_q("Chương 1", i) for i in range(1, 11)] + [make_q("Chương 2", i) for i in range(1, 11)]
    qs.append(ParsedQuestion(chapter="Chương 2", number=99, stem="thiếu đáp án", options=[Option("A", "x"), Option("B", "y")]))
    book_id, added = db.add_book(conn, "Sách test", "t.txt", "rules", qs)
    return conn, book_id, added


def test_srs_progression():
    t = datetime(2026, 1, 1)
    box, due = srs.next_state(None, True, t)
    assert box == 1 and due == t + timedelta(days=1)
    box, due = srs.next_state(3, True, t)
    assert box == 4 and due == t + timedelta(days=16)
    box, due = srs.next_state(4, False, t)
    assert box == 0 and due < t + timedelta(hours=1)


def test_add_book_dedupes_and_excludes_missing_answers_from_practice():
    conn, book_id, added = setup_db()
    assert added == 21
    _, added_again = db.add_book(conn, "Sách 2", "t.txt", "rules", [make_q("C", 1), make_q("C", 1)])
    assert added_again == 1
    ids = db.pick_questions(conn, "random", 100, book_ids=[book_id], seed=1)
    assert len(ids) == 20  # câu thiếu đáp án bị loại


def test_weak_chapter_detection_and_modes():
    conn, book_id, _ = setup_db()
    qs = db.find_questions(conn, book_ids=[book_id])
    ch1 = [q for q in qs if q["chapter"] == "Chương 1"]
    ch2 = [q for q in qs if q["chapter"] == "Chương 2" and q["has_answer"]]
    t = db.now() - timedelta(days=1)
    for q in ch1:  # chương 1 sai hết
        db.record_attempt(conn, q["id"], ["B"], False, 10, None, at=t)
    for q in ch2:  # chương 2 đúng hết
        db.record_attempt(conn, q["id"], ["A"], True, 5, None, at=t)
    df = analytics.group_stats(conn, "chapter", [book_id])
    status = dict(zip(df["chapter"], df["status"]))
    assert status["Chương 1"] == "Needs improvement"
    assert status["Chương 2"] != "Needs improvement"
    assert df.iloc[0]["chapter"] == "Chương 1"  # ưu tiên cao nhất
    assert analytics.weak_groups(df) == ["Chương 1"]

    # Câu sai đến hạn ôn ngay; câu đúng hẹn 1 ngày sau (đúng lúc này)
    due = db.pick_questions(conn, "due", 50, book_ids=[book_id])
    assert set(due) == {q["id"] for q in ch1} | {q["id"] for q in ch2}
    wrong = db.pick_questions(conn, "wrong", 50, book_ids=[book_id])
    assert set(wrong) == {q["id"] for q in ch1}
    weak = db.pick_questions(conn, "weak", 5, book_ids=[book_id], weak_chapters=["Chương 1"], seed=0)
    assert all(i in {q["id"] for q in ch1} for i in weak)

    ov = analytics.overview(conn, [book_id])
    assert ov["n_seen"] == 20 and ov["accuracy"] == 0.5
    tips = analytics.recommendations(ov, df)
    assert any("Chương 1" in t for t in tips)


def test_smart_mode_prefers_due_then_new():
    conn, book_id, _ = setup_db()
    qs = [q for q in db.find_questions(conn, book_ids=[book_id]) if q["has_answer"]]
    db.record_attempt(conn, qs[0]["id"], ["B"], False, 3, None)
    ids = db.pick_questions(conn, "smart", 3, book_ids=[book_id], seed=0)
    assert len(ids) == 3
    assert len(set(ids)) == 3


def test_streak_counts_consecutive_days():
    conn, book_id, _ = setup_db()
    q = db.find_questions(conn, book_ids=[book_id])[0]
    today = datetime.now().replace(hour=9)
    for d in (0, 1, 2, 4):
        db.record_attempt(conn, q["id"], ["A"], True, 3, None, at=today - timedelta(days=d))
    assert analytics.overview(conn, [book_id], today=today.date())["streak_days"] == 3


def test_low_accuracy_with_few_attempts_is_not_labelled_good():
    conn, book_id, _ = setup_db()
    qs = [q for q in db.find_questions(conn, book_ids=[book_id]) if q["chapter"] == "Chương 1"][:3]
    for q in qs:
        db.record_attempt(conn, q["id"], ["B"], False, 5, None)
    # chỉ còn 3 câu trong chương để coverage = 100%
    for q in db.find_questions(conn, book_ids=[book_id]):
        if q["chapter"] == "Chương 1" and q["id"] not in {x["id"] for x in qs}:
            db.delete_question(conn, q["id"])
    df = analytics.group_stats(conn, "chapter", [book_id])
    row = df[df["chapter"] == "Chương 1"].iloc[0]
    assert row["status"] == "In progress" and "needs ≥5" in row["reason"]


def test_topic_stats_without_topics_is_empty_not_an_error():
    conn, book_id, _ = setup_db()
    df = analytics.group_stats(conn, "topic", [book_id])
    assert df.empty and "status" in df.columns and "n_attempts" in df.columns
    assert analytics.weak_groups(df, "topic") == []


def test_sequential_mode_follows_book_order_and_resumes():
    conn, book_id, _ = setup_db()
    pool = [q for q in db.find_questions(conn, book_ids=[book_id]) if q["practicable"]]
    order = [q["id"] for q in pool]
    assert db.pick_questions(conn, "sequential", 5, book_ids=[book_id]) == order[:5]
    for qid in order[:7]:  # đã làm 7 câu đầu
        db.record_attempt(conn, qid, ["A"], True, 3, None)
    assert db.pick_questions(conn, "sequential", 3, book_ids=[book_id]) == order[7:10]  # làm tiếp
    assert db.pick_questions(conn, "sequential", 3, book_ids=[book_id], start="beginning") == order[:3]
    assert db.pick_questions(conn, "sequential", 2, book_ids=[book_id], start=order[15]) == order[15:17]
    assert db.pick_questions(conn, "sequential", None, book_ids=[book_id]) == order[7:]  # đi hết sách
    ch2 = db.pick_questions(conn, "sequential", None, book_ids=[book_id], chapter_filter=["Chương 2"])
    assert ch2 == [q["id"] for q in pool if q["chapter"] == "Chương 2"]


def test_shuffle_all_covers_every_question_once_unanswered_first():
    conn, book_id, _ = setup_db()
    pool = [q["id"] for q in db.find_questions(conn, book_ids=[book_id]) if q["practicable"]]
    full = db.pick_questions(conn, "shuffle_all", None, book_ids=[book_id], seed=1)
    assert sorted(full) == sorted(pool) and full != pool  # đủ mọi câu, không trùng, đã xáo
    for qid in pool[:5]:
        db.record_attempt(conn, qid, ["A"], True, 3, None)
    nxt = db.pick_questions(conn, "shuffle_all", None, book_ids=[book_id], seed=2)
    assert set(nxt[-5:]) == set(pool[:5])  # câu đã làm xếp cuối
    assert len(db.pick_questions(conn, "shuffle_all", 4, book_ids=[book_id])) == 4
    again = db.pick_questions(conn, "shuffle_all", None, book_ids=[book_id], start="beginning", seed=3)
    assert sorted(again) == sorted(pool)
