from mcqapp import db, exam
from mcqapp.models import Option, ParsedQuestion


def _book(conn, sizes, pct=True):
    qs = []
    for ch, (n, p) in sizes.items():
        title = f"Domain {ch}: X ({p}%)" if pct else f"Chapter {ch}"
        qs += [ParsedQuestion(chapter=title, number=i, stem=f"{ch}-{i}?", options=[Option("A", "x"), Option("B", "y")],
                              answer=["A"]) for i in range(1, n + 1)]
    db.add_book(conn, "B", "b.pdf", "rules", qs)


def test_exam_follows_printed_domain_weights():
    conn = db.connect(":memory:")
    _book(conn, {1: (135, 26), 2: (125, 20), 3: (200, 32), 4: (140, 22)})
    ids = exam.build_exam(conn, 150, seed=1)
    assert len(ids) == len(set(ids)) == 150
    by_ch = {}
    for q in db.find_questions(conn):
        if q["id"] in ids:
            by_ch[q["chapter"][:8]] = by_ch.get(q["chapter"][:8], 0) + 1
    assert by_ch == {"Domain 1": 39, "Domain 2": 30, "Domain 3": 48, "Domain 4": 33}


def test_weights_fall_back_to_question_counts_and_cap_at_available():
    conn = db.connect(":memory:")
    _book(conn, {1: (10, 0), 2: (30, 0)}, pct=False)
    ids = exam.build_exam(conn, 20, seed=2)
    chs = [q["chapter"] for q in db.find_questions(conn) if q["id"] in ids]
    assert chs.count("Chapter 1") == 5 and chs.count("Chapter 2") == 15
    assert len(exam.build_exam(conn, 500, seed=3)) == 40
    assert exam.allocate({"a": 0.9, "b": 0.1}, 10, {"a": 3, "b": 20}) == {"a": 3, "b": 7}


def test_score_save_and_history():
    conn = db.connect(":memory:")
    _book(conn, {1: (4, 50), 2: (4, 50)})
    qs = {q["id"]: q for q in db.find_questions(conn)}
    ids = list(qs)
    answers = {ids[0]: ["A"], ids[1]: ["B"], ids[4]: ["A"]}  # 2 đúng, 1 sai, 5 bỏ trống
    s = exam.score(qs, answers)
    assert (s["correct"], s["total"], s["unanswered"]) == (2, 8, 5)
    assert s["by_chapter"]["Domain 1: X (50%)"] == {"correct": 1, "total": 4, "pct": 0.25}
    sid = db.start_session(conn, exam.MOCK_MODE, 8)
    exam.save_result(conn, sid, qs, answers, 60)
    h = exam.history(conn)
    assert len(h) == 1 and h[0]["correct"] == 2 and h[0]["pct"] == 0.25
    # câu bỏ trống tính là sai → vào lịch ôn ngay
    assert sum(1 for q in db.find_questions(conn) if q["n_wrong"]) == 6
