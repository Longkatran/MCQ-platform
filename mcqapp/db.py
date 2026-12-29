"""Lưu trữ: sách, câu hỏi, lượt làm bài, trạng thái ôn tập.

SQLite (file trên máy) hoặc Postgres (vd Neon, giữ dữ liệu qua các lần deploy) khi có DATABASE_URL.
"""
from __future__ import annotations

import hashlib
import json
import random
import sqlite3
from datetime import datetime
from pathlib import Path

from . import srs
from .models import ParsedQuestion

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "mcq.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    filename TEXT,
    method TEXT,
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    chapter TEXT NOT NULL DEFAULT '',
    topic TEXT NOT NULL DEFAULT '',
    number INTEGER,
    stem TEXT NOT NULL,
    options_json TEXT NOT NULL,
    answer_json TEXT NOT NULL,
    explanation TEXT NOT NULL DEFAULT '',
    page INTEGER,
    flagged INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (book_id, content_hash)
);
CREATE INDEX IF NOT EXISTS idx_questions_book ON questions(book_id, chapter);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    mode TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    n_questions INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY,
    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    session_id INTEGER REFERENCES sessions(id) ON DELETE SET NULL,
    chosen_json TEXT NOT NULL,
    is_correct INTEGER NOT NULL,
    seconds REAL,
    answered_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_q ON attempts(question_id, answered_at);
CREATE INDEX IF NOT EXISTS idx_attempts_time ON attempts(answered_at);
CREATE TABLE IF NOT EXISTS insights (
    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    language TEXT NOT NULL,
    notes_json TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (question_id, language)
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review (
    question_id INTEGER PRIMARY KEY REFERENCES questions(id) ON DELETE CASCADE,
    box INTEGER NOT NULL,
    due_at TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    lapses INTEGER NOT NULL DEFAULT 0
);
"""


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


def is_postgres_url(target) -> bool:
    return str(target).startswith(("postgres://", "postgresql://"))


def is_postgres(conn) -> bool:
    return getattr(conn, "is_postgres", False)


def connect(path: str | Path = DEFAULT_DB):
    """Mở database: đường dẫn file SQLite, ":memory:", hoặc URL Postgres (postgresql://...)."""
    if is_postgres_url(path):
        from .pg import PG_SCHEMA, PgConnection

        conn = PgConnection(str(path))
        conn.executescript(PG_SCHEMA)
        _migrate(conn)
        return conn
    path = Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


# Cột thêm sau phiên bản đầu: tự thêm vào database cũ
_NEW_COLUMNS = {
    "needs_review": "INTEGER NOT NULL DEFAULT 0",  # đáp án chưa chắc chắn → không đưa vào luyện tập
    "review_reason": "TEXT NOT NULL DEFAULT ''",
    "evidence_png": "BLOB",  # ảnh cắt dòng đáp án trong sách (trang scan)
    "answer_source": "TEXT NOT NULL DEFAULT ''",
}


def _migrate(conn) -> None:
    if is_postgres(conn):
        have = conn.column_names("questions")
    else:
        have = {r["name"] for r in conn.execute("PRAGMA table_info(questions)")}
    with conn:
        for name, decl in _NEW_COLUMNS.items():
            if name not in have:
                if is_postgres(conn):
                    decl = decl.replace("BLOB", "BYTEA")
                conn.execute(f"ALTER TABLE questions ADD COLUMN {name} {decl}")


def query_df(conn, sql: str, params=()):
    """Chạy truy vấn, trả về pandas DataFrame (dùng được cho cả SQLite và Postgres)."""
    from decimal import Decimal

    import pandas as pd

    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description] if cur.description else []
    df = pd.DataFrame([tuple(r) if not isinstance(r, dict) else tuple(r.values()) for r in cur.fetchall()],
                      columns=cols)
    for c in df.columns:  # Postgres trả AVG/SUM dạng Decimal
        if df[c].map(lambda v: isinstance(v, Decimal)).any():
            df[c] = df[c].astype(float)
    return df


# ---------------- sách & câu hỏi ----------------

def _hash(q: ParsedQuestion) -> str:
    key = json.dumps([q.chapter, q.number, q.stem, [(o.label, o.text) for o in q.options]], ensure_ascii=False)
    return hashlib.sha1(key.encode()).hexdigest()


SAVE_BATCH = 50  # số câu ghi mỗi lô (để báo tiến độ)


def add_book(conn, title: str, filename: str, method: str, questions: list[ParsedQuestion],
             on_progress=None) -> tuple[int, int]:
    """Lưu sách và câu hỏi. Trả về (book_id, số câu đã thêm). on_progress(đã ghi, tổng) báo tiến độ."""
    with conn:
        cur = conn.execute(
            "INSERT INTO books(title, filename, method, imported_at) VALUES (?,?,?,?)",
            (title, filename, method, now().isoformat()),
        )
        book_id = cur.lastrowid
        rows = [
            (
                book_id,
                q.chapter.strip() or "(No chapter)",
                q.topic.strip(),
                q.number,
                q.stem,
                json.dumps([{"label": o.label, "text": o.text} for o in q.options], ensure_ascii=False),
                json.dumps(q.answer),
                q.explanation,
                q.page,
                _hash(q),
                now().isoformat(),
                int(q.needs_review),
                q.review_reason,
                q.evidence_png,
                q.answer_source,
            )
        for q in questions
        ]
        # ghi theo lô (với Postgres qua mạng: vài lượt thay vì hàng trăm lượt), báo tiến độ sau mỗi lô
        for i in range(0, len(rows), SAVE_BATCH):
            conn.executemany(
                """INSERT OR IGNORE INTO questions
                   (book_id, chapter, topic, number, stem, options_json, answer_json, explanation, page, content_hash,
                    created_at, needs_review, review_reason, evidence_png, answer_source)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                rows[i : i + SAVE_BATCH],
            )
            if on_progress:
                on_progress(min(i + SAVE_BATCH, len(rows)), len(rows))
        added = conn.execute("SELECT COUNT(*) FROM questions WHERE book_id=?", (book_id,)).fetchone()[0]
    return book_id, added


def find_same_book(conn, questions: list[ParsedQuestion]) -> dict | None:
    """Sách đã có trong ngân hàng với (gần như) cùng câu hỏi — để tránh lưu trùng."""
    hashes = {_hash(q) for q in questions}
    if not hashes:
        return None
    best = None
    for b in list_books(conn):
        have = {r[0] for r in conn.execute("SELECT content_hash FROM questions WHERE book_id=?", (b["id"],))}
        overlap = len(hashes & have) / len(hashes)
        if overlap >= 0.9 and (best is None or overlap > best[1]):
            best = (dict(b), overlap)
    return best[0] if best else None


def list_books(conn) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT b.*, COUNT(q.id) AS n_questions
           FROM books b LEFT JOIN questions q ON q.book_id = b.id
           GROUP BY b.id ORDER BY b.imported_at DESC"""
    ).fetchall()


def rename_book(conn, book_id: int, title: str) -> None:
    with conn:
        conn.execute("UPDATE books SET title=? WHERE id=?", (title, book_id))


def delete_book(conn, book_id: int) -> None:
    with conn:
        conn.execute("DELETE FROM books WHERE id=?", (book_id,))


def question_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["options"] = json.loads(d.pop("options_json"))
    d["answer"] = json.loads(d.pop("answer_json"))
    labels = {o["label"] for o in d["options"]}
    d["has_answer"] = bool(d["answer"]) and all(a in labels for a in d["answer"])
    # chỉ câu có đáp án ĐÃ CHẮC CHẮN mới được luyện tập
    d["practicable"] = d["has_answer"] and not d.get("needs_review")
    return d


QUESTION_SELECT = """
SELECT q.*, b.title AS book_title, r.box, r.due_at, r.last_seen, r.lapses,
       (SELECT COUNT(*) FROM attempts a WHERE a.question_id = q.id) AS n_attempts,
       (SELECT COUNT(*) FROM attempts a WHERE a.question_id = q.id AND a.is_correct = 0) AS n_wrong
FROM questions q
JOIN books b ON b.id = q.book_id
LEFT JOIN review r ON r.question_id = q.id
"""


def get_question(conn, qid: int) -> dict | None:
    row = conn.execute(QUESTION_SELECT + " WHERE q.id = ?", (qid,)).fetchone()
    return question_dict(row) if row else None


def find_questions(
    conn,
    book_ids: list[int] | None = None,
    chapters: list[str] | None = None,
    search: str = "",
    only_flagged: bool = False,
    only_missing_answer: bool = False,
    only_needs_review: bool = False,
    topics: list[str] | None = None,
) -> list[dict]:
    where, params = [], []
    if book_ids:
        where.append(f"q.book_id IN ({','.join('?' * len(book_ids))})")
        params += book_ids
    if chapters:
        where.append(f"q.chapter IN ({','.join('?' * len(chapters))})")
        params += chapters
    if topics:
        where.append(f"q.topic IN ({','.join('?' * len(topics))})")
        params += topics
    if search:
        where.append("(q.stem LIKE ? OR q.options_json LIKE ? OR q.explanation LIKE ?)")
        params += [f"%{search}%"] * 3
    if only_flagged:
        where.append("q.flagged = 1")
    if only_needs_review:
        where.append("q.needs_review = 1")
    sql = QUESTION_SELECT + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY q.book_id, q.id"
    rows = [question_dict(r) for r in conn.execute(sql, params).fetchall()]
    if only_missing_answer:
        rows = [r for r in rows if not r["has_answer"]]
    return rows


def update_question(conn, qid: int, *, stem: str, options: list[dict], answer: list[str], explanation: str,
                    chapter: str, topic: str, note: str) -> None:
    with conn:
        conn.execute(
            """UPDATE questions SET stem=?, options_json=?, answer_json=?, explanation=?, chapter=?, topic=?, note=?,
                      needs_review=0, review_reason='', answer_source='user'
               WHERE id=?""",
            (stem, json.dumps(options, ensure_ascii=False), json.dumps(sorted(answer)), explanation,
             chapter, topic, note, qid),
        )


def confirm_answer(conn, qid: int) -> None:
    """Người dùng đã đối chiếu với sách: đáp án đúng."""
    with conn:
        conn.execute("UPDATE questions SET needs_review=0, review_reason='', answer_source='user' WHERE id=?", (qid,))


def report_wrong_answer(conn, qid: int, note: str = "") -> None:
    """Người dùng nghi đáp án sai: tạm loại khỏi luyện tập cho tới khi kiểm tra lại."""
    reason = "You reported this answer as possibly wrong" + (f": {note}" if note else "")
    with conn:
        conn.execute("UPDATE questions SET needs_review=1, review_reason=? WHERE id=?", (reason, qid))


def count_needs_review(conn, book_ids: list[int] | None = None) -> int:
    sql, params = "SELECT COUNT(*) FROM questions WHERE needs_review=1", []
    if book_ids:
        sql += f" AND book_id IN ({','.join('?' * len(book_ids))})"
        params = list(book_ids)
    return conn.execute(sql, params).fetchone()[0]


def get_insight(conn, qid: int, language: str) -> dict | None:
    row = conn.execute("SELECT notes_json FROM insights WHERE question_id=? AND language=?", (qid, language)).fetchone()
    return json.loads(row["notes_json"]) if row else None


def save_insight(conn, qid: int, language: str, notes: dict, model: str) -> None:
    with conn:
        conn.execute(
            """INSERT INTO insights(question_id, language, notes_json, model, created_at) VALUES (?,?,?,?,?)
               ON CONFLICT(question_id, language) DO UPDATE SET notes_json=excluded.notes_json,
                   model=excluded.model, created_at=excluded.created_at""",
            (qid, language, json.dumps(notes, ensure_ascii=False), model, now().isoformat()),
        )


def delete_insight(conn, qid: int, language: str) -> None:
    with conn:
        conn.execute("DELETE FROM insights WHERE question_id=? AND language=?", (qid, language))


def questions_without_insight(conn, language: str, book_ids: list[int] | None = None,
                              chapters: list[str] | None = None) -> list[dict]:
    qs = [q for q in find_questions(conn, book_ids=book_ids, chapters=chapters) if q["practicable"]]
    have = {r[0] for r in conn.execute("SELECT question_id FROM insights WHERE language=?", (language,))}
    return [q for q in qs if q["id"] not in have]


def set_flag(conn, qid: int, flagged: bool) -> None:
    with conn:
        conn.execute("UPDATE questions SET flagged=? WHERE id=?", (int(flagged), qid))


def delete_question(conn, qid: int) -> None:
    with conn:
        conn.execute("DELETE FROM questions WHERE id=?", (qid,))


def chapters(conn, book_ids: list[int] | None = None) -> list[str]:
    sql = "SELECT chapter, MIN(id) AS first_id FROM questions"
    params: list = []
    if book_ids:
        sql += f" WHERE book_id IN ({','.join('?' * len(book_ids))})"
        params = list(book_ids)
    sql += " GROUP BY chapter ORDER BY first_id"
    return [r["chapter"] for r in conn.execute(sql, params).fetchall()]


def get_setting(conn, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key: str, value: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def topics(conn, book_ids: list[int] | None = None, chapters: list[str] | None = None) -> list[str]:
    """Chủ đề con (nhỏ hơn chương) đang có, theo thứ tự xuất hiện trong sách."""
    sql, params = "SELECT topic, MIN(id) AS first_id FROM questions WHERE topic <> ''", []
    if book_ids:
        sql += f" AND book_id IN ({','.join('?' * len(book_ids))})"
        params += list(book_ids)
    if chapters:
        sql += f" AND chapter IN ({','.join('?' * len(chapters))})"
        params += list(chapters)
    sql += " GROUP BY topic ORDER BY first_id"
    return [r["topic"] for r in conn.execute(sql, params).fetchall()]


def set_topics(conn, mapping: dict[int, str]) -> None:
    with conn:
        for qid, topic in mapping.items():
            conn.execute("UPDATE questions SET topic=? WHERE id=?", (topic, qid))


def rename_topic(conn, old: str, new: str, book_ids: list[int] | None = None) -> None:
    sql, params = "UPDATE questions SET topic=? WHERE topic=?", [new, old]
    if book_ids:
        sql += f" AND book_id IN ({','.join('?' * len(book_ids))})"
        params += list(book_ids)
    with conn:
        conn.execute(sql, params)


# ---------------- làm bài & ôn tập ----------------

def start_session(conn, mode: str, n_questions: int) -> int:
    with conn:
        return conn.execute(
            "INSERT INTO sessions(mode, started_at, n_questions) VALUES (?,?,?)", (mode, now().isoformat(), n_questions)
        ).lastrowid


def finish_session(conn, session_id: int) -> None:
    with conn:
        conn.execute("UPDATE sessions SET finished_at=? WHERE id=?", (now().isoformat(), session_id))


def record_attempt(conn, qid: int, chosen: list[str], is_correct: bool, seconds: float | None,
                   session_id: int | None, at: datetime | None = None) -> tuple[int, datetime]:
    at = at or now()
    row = conn.execute("SELECT box, lapses FROM review WHERE question_id=?", (qid,)).fetchone()
    box, due = srs.next_state(row["box"] if row else None, is_correct, at)
    lapses = (row["lapses"] if row else 0) + (0 if is_correct else 1)
    with conn:
        conn.execute(
            "INSERT INTO attempts(question_id, session_id, chosen_json, is_correct, seconds, answered_at) VALUES (?,?,?,?,?,?)",
            (qid, session_id, json.dumps(sorted(chosen)), int(is_correct), seconds, at.isoformat()),
        )
        conn.execute(
            """INSERT INTO review(question_id, box, due_at, last_seen, lapses) VALUES (?,?,?,?,?)
               ON CONFLICT(question_id) DO UPDATE SET box=excluded.box, due_at=excluded.due_at,
                   last_seen=excluded.last_seen, lapses=excluded.lapses""",
            (qid, box, due.isoformat(), at.isoformat(), lapses),
        )
    return box, due


PRACTICE_MODES = {
    "smart": "Smart (due for review → often wrong → new)",
    "sequential": "In book order (start to end)",
    "shuffle_all": "Whole book, shuffled (every question once)",
    "due": "Review due questions",
    "weak": "Focus on weak areas",
    "new": "New questions",
    "wrong": "Redo wrong answers",
    "flagged": "Flagged questions",
    "random": "Random",
    "exam": "Mock exam (scored at the end)",
}


def pick_questions(conn, mode: str, n: int, book_ids: list[int] | None = None,
                   chapter_filter: list[str] | None = None, weak_chapters: list[str] | None = None,
                   seed: int | None = None, topic_filter: list[str] | None = None,
                   weak_topics: list[str] | None = None, start: str | int = "resume") -> list[int]:
    """Chọn câu cho một lượt luyện. n=None: không giới hạn (dùng cho "In book order", đi hết sách).

    start (chỉ cho mode "sequential"): "resume" = từ câu chưa làm đầu tiên theo thứ tự sách,
    "beginning" = từ câu đầu tiên, hoặc id của một câu cụ thể.
    """
    rng = random.Random(seed)
    pool = [q for q in find_questions(conn, book_ids=book_ids, chapters=chapter_filter, topics=topic_filter)
            if q["practicable"]]
    t = now().isoformat()
    due = [q for q in pool if q["due_at"] and q["due_at"] <= t]
    new = [q for q in pool if q["box"] is None]
    wrong = [q for q in pool if q["n_wrong"]]

    def ids(qs):
        return [q["id"] for q in qs]

    if mode == "sequential":
        # find_questions đã trả về đúng thứ tự trong sách (theo sách, rồi theo thứ tự câu)
        pos = sequential_start(pool, start)
        chosen = ids(pool[pos:] if n is None else pool[pos:pos + n])
        return chosen
    if mode == "shuffle_all":
        # mỗi câu một lần, thứ tự ngẫu nhiên; "resume": câu chưa làm trước, câu đã làm xếp sau
        if start == "beginning":
            chosen = ids(pool)
            rng.shuffle(chosen)
        else:
            fresh, seen = ids(new), [q["id"] for q in pool if q["box"] is not None]
            rng.shuffle(fresh)
            rng.shuffle(seen)
            chosen = fresh + seen
        return chosen if n is None else chosen[:n]
    if n is None:
        n = len(pool)
    if mode == "due":
        due.sort(key=lambda q: (q["box"], q["due_at"]))
        chosen = ids(due[:n])
    elif mode == "new":
        chosen = ids(new[:n])  # theo thứ tự trong sách
    elif mode == "wrong":
        wrong.sort(key=lambda q: (-(q["n_wrong"] / max(q["n_attempts"], 1)), q["box"] or 0))
        chosen = ids(wrong[:n])
    elif mode == "flagged":
        chosen = ids([q for q in pool if q["flagged"]][:n])
    elif mode == "weak":
        weak = set(weak_chapters or [])
        weak_t = set(weak_topics or [])
        def score(q):
            s = 0.0
            if q["chapter"] in weak:
                s += 2
            if q["topic"] and q["topic"] in weak_t:
                s += 2.5  # chủ đề con yếu: cụ thể hơn chương nên ưu tiên cao hơn
            if q["n_attempts"]:
                s += 3 * q["n_wrong"] / q["n_attempts"]
            if q["box"] is not None and q["box"] < 2:
                s += 1
            if q["due_at"] and q["due_at"] <= t:
                s += 1
            return s + rng.random() * 0.5
        cands = [q for q in pool if q["chapter"] in weak or q["topic"] in weak_t or q["n_wrong"]] or pool
        chosen = ids(sorted(cands, key=score, reverse=True)[:n])
    elif mode == "smart":
        due.sort(key=lambda q: (q["box"], q["due_at"]))
        chosen = ids(due[:n])
        if len(chosen) < n:
            rest = [q for q in wrong if q["id"] not in chosen and (q["box"] or 0) < srs.MASTERED_BOX]
            chosen += ids(rest[: n - len(chosen)])
        if len(chosen) < n:
            chosen += [i for i in ids(new) if i not in chosen][: n - len(chosen)]
        rng.shuffle(chosen)
    else:  # random, exam
        chosen = ids(rng.sample(pool, min(n, len(pool))))
    return chosen


def sequential_start(pool: list[dict], start: str | int = "resume") -> int:
    """Vị trí bắt đầu khi luyện theo thứ tự sách."""
    if start == "beginning":
        return 0
    if isinstance(start, int):
        return next((i for i, q in enumerate(pool) if q["id"] == start), 0)
    # "resume": câu chưa làm đầu tiên; đã làm hết thì quay lại đầu
    return next((i for i, q in enumerate(pool) if q["box"] is None), 0)


def export_json(conn, book_ids: list[int] | None = None) -> str:
    qs = find_questions(conn, book_ids=book_ids)
    out = [
        {k: q[k] for k in ("book_title", "chapter", "topic", "number", "stem", "options", "answer", "explanation", "page")}
        for q in qs
    ]
    return json.dumps({"questions": out}, ensure_ascii=False, indent=2)


# ---------------- sao lưu & khôi phục toàn bộ ----------------

BACKUP_FORMAT = "mcq-practice-backup"
BACKUP_TABLES = ("books", "questions", "sessions", "attempts", "review", "insights", "settings")  # thứ tự theo khóa ngoại


def _table_columns(conn, table: str) -> list[str]:
    if is_postgres(conn):
        return sorted(conn.column_names(table))
    return [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]


def dump_all(conn) -> str:
    """Toàn bộ dữ liệu (sách, câu hỏi, lịch sử làm bài, lịch ôn, ghi chú) dạng JSON."""
    import base64

    tables = {}
    for t in BACKUP_TABLES:
        rows = []
        for r in conn.execute(f"SELECT * FROM {t}").fetchall():
            d = dict(r)
            if t == "settings" and _is_secret_setting(d.get("key", "")):
                continue  # không bao giờ đưa API key vào file sao lưu
            for k, v in d.items():
                if isinstance(v, (bytes, bytearray, memoryview)):
                    d[k] = {"__b64__": base64.b64encode(bytes(v)).decode()}
            rows.append(d)
        tables[t] = rows
    return json.dumps({"format": BACKUP_FORMAT, "version": 1, "created_at": now().isoformat(), "tables": tables},
                      ensure_ascii=False)


def _is_secret_setting(key: str) -> bool:
    return key.endswith("_api_key")


def is_backup(data: bytes) -> bool:
    try:
        return json.loads(data.decode("utf-8-sig")).get("format") == BACKUP_FORMAT
    except Exception:
        return False


def restore_all(conn, data: bytes) -> dict[str, int]:
    """Thay TOÀN BỘ dữ liệu hiện có bằng bản sao lưu. Trả về số dòng đã khôi phục mỗi bảng."""
    import base64

    payload = json.loads(data.decode("utf-8-sig"))
    if payload.get("format") != BACKUP_FORMAT:
        raise ValueError("This file is not an MCQ Practice backup.")
    counts = {}
    with conn:
        for t in reversed(BACKUP_TABLES):
            if t == "settings":  # giữ API key đã lưu trong app (file sao lưu không chứa khoá)
                conn.execute("DELETE FROM settings WHERE key NOT LIKE '%\\_api\\_key' ESCAPE '\\'")
            else:
                conn.execute(f"DELETE FROM {t}")
        for t in BACKUP_TABLES:
            cols = set(_table_columns(conn, t))
            groups: dict[tuple, list] = {}  # các dòng cùng bộ cột → ghi một lô
            for row in payload["tables"].get(t, []):
                if t == "settings" and _is_secret_setting(str(row.get("key", ""))):
                    continue
                row = {k: (base64.b64decode(v["__b64__"]) if isinstance(v, dict) and "__b64__" in v else v)
                       for k, v in row.items() if k in cols}
                if row:
                    keys = tuple(row)
                    groups.setdefault(keys, []).append([row[k] for k in keys])
            for keys, rows in groups.items():
                conn.executemany(f"INSERT INTO {t}({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})", rows)
            counts[t] = sum(len(r) for r in groups.values())
        if is_postgres(conn):
            conn.reset_sequences()
    return counts
