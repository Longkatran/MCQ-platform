"""Same flows on a real Postgres. Runs only when MCQ_TEST_PG_URL is set (e.g. a local Postgres in CI)."""
import os
from datetime import timedelta

import pytest

from mcqapp import analytics, db
from mcqapp.models import Option, ParsedQuestion

PG_URL = os.environ.get("MCQ_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="set MCQ_TEST_PG_URL to run Postgres tests")


@pytest.fixture
def pg():
    import psycopg

    with psycopg.connect(PG_URL, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS settings, insights, review, attempts, sessions, questions, books CASCADE")
    conn = db.connect(PG_URL)
    yield conn
    conn.close()


def _questions():
    qs = [ParsedQuestion(chapter=f"Chương {c}", number=i, stem=f"C{c} câu {i}? 100% đúng", answer=["A"],
                         options=[Option("A", "x"), Option("B", "y")], explanation="Vì A.")
          for c in (1, 2) for i in range(1, 6)]
    qs.append(ParsedQuestion(chapter="Chương 2", number=9, stem="cần kiểm tra", answer=["B"],
                             options=[Option("A", "x"), Option("B", "y")], needs_review=True,
                             review_reason="Low OCR confidence (60%)", evidence_png=b"\x89PNG fake"))
    return qs


def test_full_flow_on_postgres(pg):
    book_id, added = db.add_book(pg, "Sách PG", "b.pdf", "rules", _questions())
    assert isinstance(book_id, int) and added == 11
    assert db.add_book(pg, "Lần 2", "b.pdf", "rules", _questions()[:1])[1] == 1
    assert db.list_books(pg)[0]["n_questions"] in (1, 11)
    assert db.chapters(pg, [book_id]) == ["Chương 1", "Chương 2"]
    assert len(db.find_questions(pg, search="100% ĐÚNG")) == 11  # tìm không phân biệt hoa thường, có ký tự %
    flagged = db.find_questions(pg, only_needs_review=True)[0]
    assert flagged["evidence_png"] == b"\x89PNG fake" and not flagged["practicable"]
    assert db.count_needs_review(pg) == 1

    qs = [q for q in db.find_questions(pg, book_ids=[book_id]) if q["practicable"]]
    sid = db.start_session(pg, "smart", 5)
    assert isinstance(sid, int)
    t = db.now() - timedelta(days=1)
    for q in qs:
        wrong = q["chapter"] == "Chương 1"
        db.record_attempt(pg, q["id"], ["B"] if wrong else ["A"], not wrong, 7.5, sid, at=t)
    db.finish_session(pg, sid)
    df = analytics.group_stats(pg, "chapter", [book_id])
    assert dict(zip(df["chapter"], df["status"]))["Chương 1"] == "Needs improvement"
    ov = analytics.overview(pg, [book_id])
    assert ov["accuracy"] == 0.5 and ov["n_seen"] == 10
    hard = analytics.hardest_questions(pg, [book_id])
    assert len(hard) == 5 and float(hard["accuracy"].max()) == 0.0
    assert len(analytics.daily_activity(pg, [book_id])) == 30
    assert set(db.pick_questions(pg, "wrong", 50, book_ids=[book_id])) == {q["id"] for q in qs if q["chapter"] == "Chương 1"}

    db.save_insight(pg, qs[0]["id"], "vi", {"core_concept": "Khái niệm"}, "m")
    db.save_insight(pg, qs[0]["id"], "vi", {"core_concept": "Sửa lại"}, "m")
    assert db.get_insight(pg, qs[0]["id"], "vi") == {"core_concept": "Sửa lại"}
    assert len(db.questions_without_insight(pg, "vi", [book_id])) == len(qs) - 1
    db.confirm_answer(pg, flagged["id"])
    assert db.count_needs_review(pg) == 0
    db.delete_book(pg, book_id)
    assert db.find_questions(pg, book_ids=[book_id]) == []


def test_backup_sqlite_to_postgres_and_back(pg):
    lite = db.connect(":memory:")
    book_id, _ = db.add_book(lite, "Sách", "b.pdf", "rules", _questions())
    q = db.find_questions(lite)[0]
    db.record_attempt(lite, q["id"], ["A"], True, 3, db.start_session(lite, "smart", 1))
    db.save_insight(lite, q["id"], "en", {"memory_hook": "hook"}, "m")
    backup = db.dump_all(lite).encode()
    assert db.is_backup(backup)

    counts = db.restore_all(pg, backup)
    assert counts == {"books": 1, "questions": 11, "sessions": 1, "attempts": 1, "review": 1, "insights": 1, "settings": 0}
    assert db.get_insight(pg, q["id"], "en") == {"memory_hook": "hook"}
    assert db.find_questions(pg, only_needs_review=True)[0]["evidence_png"] == b"\x89PNG fake"
    # id tự tăng tiếp tục sau dữ liệu đã khôi phục
    new_id, _ = db.add_book(pg, "Sách mới", "c.pdf", "rules", _questions()[:1])
    assert new_id > book_id

    back = db.connect(":memory:")
    db.restore_all(back, db.dump_all(pg).encode())
    assert len(db.find_questions(back)) == 12 and db.list_books(back)


def test_reconnects_after_idle_disconnect(pg):
    """Neon đóng kết nối khi để lâu không dùng: lần gọi tiếp theo phải tự kết nối lại."""
    db.add_book(pg, "S", "s.txt", "rules", _questions()[:2])
    pg._conn.close()
    assert len(db.find_questions(pg)) == 2


def test_failed_transaction_rolls_back(pg):
    db.add_book(pg, "S", "s.txt", "rules", _questions()[:2])
    with pytest.raises(RuntimeError):
        with pg:
            pg.execute("DELETE FROM questions")
            raise RuntimeError("boom")
    assert len(db.find_questions(pg)) == 2
