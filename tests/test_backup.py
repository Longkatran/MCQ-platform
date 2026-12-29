import pytest

from mcqapp import db
from mcqapp.importers import parse_json
from mcqapp.models import Option, ParsedQuestion


def _book(conn):
    qs = [ParsedQuestion(chapter="C1", number=i, stem=f"q{i}?", options=[Option("A", "x"), Option("B", "y")],
                         answer=["A"], evidence_png=b"\x00png" if i == 1 else None) for i in (1, 2, 3)]
    db.add_book(conn, "Book", "b.pdf", "rules", qs)


def test_backup_restores_everything_including_progress():
    src = db.connect(":memory:")
    _book(src)
    qs = db.find_questions(src)
    sid = db.start_session(src, "smart", 2)
    db.record_attempt(src, qs[0]["id"], ["B"], False, 4, sid)
    db.set_flag(src, qs[1]["id"], True)
    db.save_insight(src, qs[0]["id"], "en", {"memory_hook": "x"}, "m")
    data = db.dump_all(src).encode()

    dst = db.connect(":memory:")
    _book(dst)  # dữ liệu cũ sẽ bị thay thế
    db.add_book(dst, "Other", "o.txt", "rules", [])
    counts = db.restore_all(dst, data)
    assert counts["questions"] == 3 and counts["attempts"] == 1
    got = {q["number"]: q for q in db.find_questions(dst)}
    assert got[1]["n_wrong"] == 1 and got[1]["box"] == 0 and got[2]["flagged"] == 1
    assert got[1]["evidence_png"] == b"\x00png"
    assert db.get_insight(dst, got[1]["id"], "en") == {"memory_hook": "x"}
    assert [b["title"] for b in db.list_books(dst)] == ["Book"]


def test_not_a_backup_is_rejected():
    conn = db.connect(":memory:")
    _book(conn)
    with pytest.raises(ValueError):
        db.restore_all(conn, b'{"questions": []}')
    assert len(db.find_questions(conn)) == 3  # không mất dữ liệu
    with pytest.raises(ValueError, match="full app backup"):
        parse_json(db.dump_all(conn).encode())


def test_same_book_is_detected_before_saving_again():
    conn = db.connect(":memory:")
    qs = [ParsedQuestion(chapter="C1", number=i, stem=f"q{i}?", options=[Option("A", "x"), Option("B", "y")],
                         answer=["A"]) for i in range(1, 21)]
    assert db.find_same_book(conn, qs) is None
    db.add_book(conn, "First", "b.pdf", "rules", qs)
    assert db.find_same_book(conn, qs)["title"] == "First"
    assert db.find_same_book(conn, qs[:19] + [ParsedQuestion(chapter="C1", number=99, stem="new?",
                             options=[Option("A", "x"), Option("B", "y")], answer=["A"])])["title"] == "First"
    other = [ParsedQuestion(chapter="C9", number=i, stem=f"other{i}?", options=[Option("A", "x"), Option("B", "y")],
                            answer=["A"]) for i in range(1, 21)]
    assert db.find_same_book(conn, other) is None


def test_backup_never_contains_api_keys_and_restore_keeps_them():
    conn = db.connect(":memory:")
    db.set_setting(conn, "gemini_api_key", "AIza-secret-0000000000")
    db.set_setting(conn, "theme", "dark")
    dump = db.dump_all(conn)
    assert "AIza-secret" not in dump and '"theme"' in dump
    db.set_setting(conn, "theme", "light")
    db.restore_all(conn, dump.encode())
    assert db.get_setting(conn, "theme") == "dark"
    assert db.get_setting(conn, "gemini_api_key") == "AIza-secret-0000000000"  # khoá vẫn còn sau khôi phục
