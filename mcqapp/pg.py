"""Postgres backend (e.g. a free Neon database) with the same small API the app uses on sqlite3.

The app's SQL is written for SQLite (`?` placeholders, `INSERT OR IGNORE`, `cursor.lastrowid`, `with conn:`
transactions). `PgConnection` translates those few things so the rest of the code works unchanged, and reconnects
by itself when a serverless database (Neon) has closed an idle connection.
"""
from __future__ import annotations

import re
import threading

PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    filename TEXT,
    method TEXT,
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS questions (
    id BIGSERIAL PRIMARY KEY,
    book_id BIGINT NOT NULL REFERENCES books(id) ON DELETE CASCADE,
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
    needs_review INTEGER NOT NULL DEFAULT 0,
    review_reason TEXT NOT NULL DEFAULT '',
    evidence_png BYTEA,
    answer_source TEXT NOT NULL DEFAULT '',
    UNIQUE (book_id, content_hash)
);
CREATE INDEX IF NOT EXISTS idx_questions_book ON questions(book_id, chapter);
CREATE TABLE IF NOT EXISTS sessions (
    id BIGSERIAL PRIMARY KEY,
    mode TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    n_questions INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS attempts (
    id BIGSERIAL PRIMARY KEY,
    question_id BIGINT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    session_id BIGINT REFERENCES sessions(id) ON DELETE SET NULL,
    chosen_json TEXT NOT NULL,
    is_correct INTEGER NOT NULL,
    seconds DOUBLE PRECISION,
    answered_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_q ON attempts(question_id, answered_at);
CREATE INDEX IF NOT EXISTS idx_attempts_time ON attempts(answered_at);
CREATE TABLE IF NOT EXISTS insights (
    question_id BIGINT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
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
    question_id BIGINT PRIMARY KEY REFERENCES questions(id) ON DELETE CASCADE,
    box INTEGER NOT NULL,
    due_at TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    lapses INTEGER NOT NULL DEFAULT 0
);
"""

# Bảng có cột id tự tăng: INSERT trả về id mới (thay cho cursor.lastrowid của SQLite)
SERIAL_TABLES = ("books", "questions", "sessions", "attempts")
_INSERT_RE = re.compile(r"^\s*INSERT\s+(OR\s+IGNORE\s+)?INTO\s+(\w+)", re.I)


class Row(dict):
    """Row usable both as row["column"] and row[0], like sqlite3.Row."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _row_factory(cursor):
    names = [c.name for c in cursor.description] if cursor.description else []
    return lambda values: Row(zip(names, values))


def translate(sql: str) -> tuple[str, bool]:
    """SQLite → Postgres. Returns (sql, returns_id)."""
    out = sql.replace("%", "%%").replace("?", "%s")
    out = re.sub(r"\bLIKE\b", "ILIKE", out)  # SQLite LIKE không phân biệt hoa thường
    returns_id = False
    m = _INSERT_RE.match(out)
    if m:
        if m.group(1):  # INSERT OR IGNORE
            out = _INSERT_RE.sub(lambda mm: f"INSERT INTO {mm.group(2)}", out, count=1) + " ON CONFLICT DO NOTHING"
        if m.group(2).lower() in SERIAL_TABLES and "RETURNING" not in out.upper():
            out += " RETURNING id"
            returns_id = True
    return out, returns_id


class Cursor:
    def __init__(self, cur, returns_id: bool):
        self._cur = cur
        self.lastrowid = None
        self.description = [(c.name,) for c in cur.description] if cur.description else None
        self.rowcount = cur.rowcount
        self._buffer = None
        if returns_id:
            row = cur.fetchone()
            self.lastrowid = row[0] if row else None

    def fetchone(self):
        return None if self.lastrowid is not None else self._cur.fetchone()

    def fetchall(self):
        return [] if self.lastrowid is not None else self._cur.fetchall()

    def __iter__(self):
        return iter(self.fetchall())


class PgConnection:
    is_postgres = True

    def __init__(self, url: str):
        self.url = url
        self._lock = threading.RLock()
        self._depth = 0
        self._tx = None
        self._connect()

    def _connect(self):
        import psycopg

        # prepare_threshold=None: không dùng prepared statement phía server, để chạy được cả qua
        # connection pooler (PgBouncer) của Neon lẫn kết nối trực tiếp
        self._conn = psycopg.connect(self.url, autocommit=True, row_factory=_row_factory, connect_timeout=15,
                                     prepare_threshold=None)

    def execute(self, sql: str, params=()):
        import psycopg

        pg_sql, returns_id = translate(sql)
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._conn.closed:
                        self._connect()
                    cur = self._conn.cursor()
                    cur.execute(pg_sql, list(params))
                    return Cursor(cur, returns_id)
                except psycopg.OperationalError:
                    # Neon đóng kết nối khi để lâu không dùng: kết nối lại và thử lại (chỉ khi ngoài giao dịch)
                    if attempt == 2 or self._depth:
                        raise
                    self._connect()

    def executemany(self, sql: str, rows) -> None:
        """Ghi nhiều dòng trong một lượt (psycopg gửi theo lô): nhanh hơn rất nhiều so với từng dòng qua mạng."""
        import psycopg

        pg_sql, returns_id = translate(sql)
        if returns_id:
            pg_sql = pg_sql[: -len(" RETURNING id")]
        rows = [list(r) for r in rows]
        if not rows:
            return
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._conn.closed:
                        self._connect()
                    self._conn.cursor().executemany(pg_sql, rows)
                    return
                except psycopg.OperationalError:
                    if attempt == 2 or self._depth:
                        raise
                    self._connect()

    def executescript(self, script: str) -> None:
        for stmt in script.split(";"):
            if stmt.strip():
                self.execute(stmt)

    def __enter__(self):
        self._lock.acquire()
        if self._depth == 0:
            if self._conn.closed:
                self._connect()
            self._tx = self._conn.transaction()
            self._tx.__enter__()
        self._depth += 1
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self._depth -= 1
            if self._depth == 0:
                tx, self._tx = self._tx, None
                tx.__exit__(exc_type, exc, tb)
        finally:
            self._lock.release()
        return False

    def column_names(self, table: str) -> set[str]:
        rows = self.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ?", (table,)
        ).fetchall()
        return {r["column_name"] for r in rows}

    def reset_sequences(self) -> None:
        for t in SERIAL_TABLES:
            self.execute(
                f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM {t}"
            )

    def close(self):
        self._conn.close()
