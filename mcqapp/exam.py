"""Mock exam: questions drawn in the same proportions as the real exam, scored at the end."""
from __future__ import annotations

import random
import re
from collections import defaultdict

from . import db

MOCK_MODE = "mock"
PRESETS = {
    "full": ("Full exam — 150 questions, 4 hours", 150, 240),
    "half": ("Half exam — 75 questions, 2 hours", 75, 120),
    "quick": ("Quick check — 25 questions, 40 minutes", 25, 40),
    "custom": ("Custom", None, None),
}
_PCT_RE = re.compile(r"\((\d{1,3})\s*%\s*\)?")


def chapter_weights(pool: list[dict]) -> dict[str, float]:
    """Weight of each chapter: the "(26%)" printed in domain titles when every chapter has one,
    otherwise proportional to how many questions each chapter has."""
    counts = defaultdict(int)
    for q in pool:
        counts[q["chapter"]] += 1
    printed = {}
    for ch in counts:
        m = _PCT_RE.search(ch)
        if m:
            printed[ch] = float(m.group(1))
    if printed and len(printed) == len(counts) and sum(printed.values()) > 0:
        total = sum(printed.values())
        return {ch: w / total for ch, w in printed.items()}
    total = sum(counts.values()) or 1
    return {ch: c / total for ch, c in counts.items()}


def allocate(weights: dict[str, float], n: int, available: dict[str, int]) -> dict[str, int]:
    """Split n questions across chapters by weight (largest remainder), never more than a chapter has."""
    n = min(n, sum(available.values()))
    raw = {ch: weights.get(ch, 0) * n for ch in available}
    alloc = {ch: min(int(v), available[ch]) for ch, v in raw.items()}
    order = sorted(available, key=lambda ch: raw[ch] - int(raw[ch]), reverse=True)
    while sum(alloc.values()) < n:
        progressed = False
        for ch in order:
            if sum(alloc.values()) >= n:
                break
            if alloc[ch] < available[ch]:
                alloc[ch] += 1
                progressed = True
        if not progressed:
            break
    return alloc


def build_exam(conn, n: int, book_ids=None, chapters=None, seed: int | None = None) -> list[int]:
    rng = random.Random(seed)
    pool = [q for q in db.find_questions(conn, book_ids=book_ids, chapters=chapters) if q["practicable"]]
    by_ch: dict[str, list[dict]] = defaultdict(list)
    for q in pool:
        by_ch[q["chapter"]].append(q)
    alloc = allocate(chapter_weights(pool), n, {ch: len(v) for ch, v in by_ch.items()})
    chosen = []
    for ch, k in alloc.items():
        chosen += [q["id"] for q in rng.sample(by_ch[ch], k)]
    rng.shuffle(chosen)
    return chosen


def score(questions: dict[int, dict], answers: dict[int, list[str]]) -> dict:
    """Score a finished exam. questions: id → question dict; answers: id → chosen labels."""
    per_ch: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    correct = 0
    for qid, q in questions.items():
        ok = sorted(answers.get(qid) or []) == sorted(q["answer"])
        correct += ok
        per_ch[q["chapter"]][0] += ok
        per_ch[q["chapter"]][1] += 1
    total = len(questions)
    return {
        "correct": correct,
        "total": total,
        "pct": correct / total if total else 0.0,
        "unanswered": sum(1 for qid in questions if not answers.get(qid)),
        "by_chapter": {ch: {"correct": c, "total": t, "pct": c / t if t else 0.0} for ch, (c, t) in per_ch.items()},
    }


def save_result(conn, session_id: int, questions: dict[int, dict], answers: dict[int, list[str]],
                seconds_per_question: float | None) -> None:
    """Record every exam question as an attempt (unanswered = wrong) so it feeds the review schedule."""
    for qid, q in questions.items():
        chosen = answers.get(qid) or []
        db.record_attempt(conn, qid, chosen, sorted(chosen) == sorted(q["answer"]), seconds_per_question, session_id)
    db.finish_session(conn, session_id)


def history(conn) -> list[dict]:
    rows = conn.execute(
        """SELECT s.id, s.started_at, s.finished_at, s.n_questions,
                  COUNT(a.id) AS answered, COALESCE(SUM(a.is_correct), 0) AS correct
           FROM sessions s LEFT JOIN attempts a ON a.session_id = s.id
           WHERE s.mode = ? AND s.finished_at IS NOT NULL
           GROUP BY s.id, s.started_at, s.finished_at, s.n_questions
           ORDER BY s.started_at""",
        (MOCK_MODE,),
    ).fetchall()
    out = []
    for r in rows:
        total = r["n_questions"] or r["answered"] or 1
        out.append({"session_id": r["id"], "date": r["started_at"], "finished_at": r["finished_at"],
                    "questions": total, "correct": int(r["correct"]), "pct": int(r["correct"]) / total})
    return out
