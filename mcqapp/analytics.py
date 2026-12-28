"""Thống kê tiến độ, phát hiện phần cần cải thiện / cần ôn tập."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

from . import db, srs

WEAK_ACCURACY = 0.6  # độ chính xác gần đây dưới mức này → cần cải thiện
GOOD_ACCURACY = 0.8
MIN_ATTEMPTS = 5  # cần ít nhất chừng này lượt làm mới đánh giá một chương
RECENT_WINDOW = 20  # số lượt làm gần nhất dùng để tính "độ chính xác gần đây"
STALE_DAYS = 14  # lâu chừng này không luyện → cần ôn lại

STATUS_ORDER = ["Needs improvement", "Due for revision", "Not started", "In progress", "Good", "Strong"]


def _book_filter(book_ids, alias="q"):
    if not book_ids:
        return "", []
    return f" AND {alias}.book_id IN ({','.join('?' * len(book_ids))})", list(book_ids)


def attempts_frame(conn, book_ids=None) -> pd.DataFrame:
    flt, params = _book_filter(book_ids)
    df = db.query_df(
        conn,
        f"""SELECT a.question_id, a.is_correct, a.seconds, a.answered_at, a.session_id,
                   q.chapter, q.topic, q.book_id, b.title AS book_title
            FROM attempts a JOIN questions q ON q.id = a.question_id JOIN books b ON b.id = q.book_id
            WHERE 1=1 {flt} ORDER BY a.answered_at""",
        params,
    )
    df["answered_at"] = pd.to_datetime(df["answered_at"])
    return df


def questions_frame(conn, book_ids=None) -> pd.DataFrame:
    flt, params = _book_filter(book_ids)
    return db.query_df(
        conn,
        f"""SELECT q.id, q.book_id, b.title AS book_title, q.chapter, q.topic, q.answer_json, r.box, r.due_at, r.last_seen
            FROM questions q JOIN books b ON b.id = q.book_id LEFT JOIN review r ON r.question_id = q.id
            WHERE 1=1 {flt} ORDER BY q.id""",
        params,
    )


def overview(conn, book_ids=None, today: date | None = None) -> dict:
    today = today or date.today()
    qs = questions_frame(conn, book_ids)
    at = attempts_frame(conn, book_ids)
    now_iso = datetime.now().isoformat()
    seen = qs["box"].notna()
    last7 = at[at["answered_at"] >= pd.Timestamp(today - timedelta(days=6))]
    days_active = sorted({d.date() for d in at["answered_at"]}, reverse=True)
    streak = 0
    cursor = today if (days_active and days_active[0] == today) else today - timedelta(days=1)
    for d in days_active:
        if d == cursor:
            streak += 1
            cursor -= timedelta(days=1)
        elif d < cursor:
            break
    return {
        "n_questions": len(qs),
        "n_seen": int(seen.sum()),
        "n_mastered": int((qs["box"] >= srs.MASTERED_BOX).sum()),
        "n_due": int(((qs["due_at"].notna()) & (qs["due_at"] <= now_iso)).sum()),
        "n_attempts": len(at),
        "accuracy": float(at["is_correct"].mean()) if len(at) else None,
        "accuracy_7d": float(last7["is_correct"].mean()) if len(last7) else None,
        "attempts_today": int((at["answered_at"].dt.date == today).sum()) if len(at) else 0,
        "streak_days": streak,
        "minutes_total": float(at["seconds"].fillna(0).sum() / 60) if len(at) else 0.0,
    }


def group_stats(conn, by: str = "chapter", book_ids=None, now: datetime | None = None) -> pd.DataFrame:
    """Thống kê theo chương (by='chapter') hoặc chủ đề (by='topic')."""
    now = now or datetime.now()
    qs = questions_frame(conn, book_ids)
    at = attempts_frame(conn, book_ids)
    keys = ["book_title", by]
    if qs.empty:
        return pd.DataFrame(columns=keys + ["status"])
    qs = qs[qs[by].fillna("") != ""] if by == "topic" else qs
    now_iso = now.isoformat()
    rows = []
    for (book, grp_name), g in qs.groupby(keys, sort=False):
        a = at[(at["book_title"] == book) & (at[by] == grp_name)]
        n = len(g)
        n_seen = int(g["box"].notna().sum())
        recent = a.tail(RECENT_WINDOW)
        last = a["answered_at"].max() if len(a) else None
        due = int(((g["due_at"].notna()) & (g["due_at"] <= now_iso)).sum())
        row = {
            "book_title": book,
            by: grp_name,
            "n_questions": n,
            "n_seen": n_seen,
            "coverage": n_seen / n if n else 0.0,
            "n_attempts": len(a),
            "accuracy": float(a["is_correct"].mean()) if len(a) else None,
            "recent_accuracy": float(recent["is_correct"].mean()) if len(recent) else None,
            "mastered": float((g["box"] >= srs.MASTERED_BOX).sum() / n) if n else 0.0,
            "n_due": due,
            "last_practiced": last,
            "avg_seconds": float(a["seconds"].mean()) if len(a) and a["seconds"].notna().any() else None,
        }
        row["status"], row["reason"] = _status(row, now)
        row["priority"] = _priority(row)
        rows.append(row)
    if not rows:  # vd chưa chia chủ đề: trả về bảng rỗng có đủ cột
        return pd.DataFrame(columns=keys + ["n_questions", "n_seen", "coverage", "n_attempts", "accuracy",
                                            "recent_accuracy", "mastered", "n_due", "last_practiced", "avg_seconds",
                                            "status", "reason", "priority"])
    df = pd.DataFrame(rows)
    return df.sort_values("priority", ascending=False).reset_index(drop=True)


def _status(r: dict, now: datetime) -> tuple[str, str]:
    if r["n_seen"] == 0:
        return "Not started", "No questions answered yet"
    ra = r["recent_accuracy"]
    if r["n_attempts"] >= MIN_ATTEMPTS and ra is not None and ra < WEAK_ACCURACY:
        return "Needs improvement", f"{ra:.0%} correct in the last {min(r['n_attempts'], RECENT_WINDOW)} attempts"
    days_idle = (now - r["last_practiced"]).days if r["last_practiced"] is not None else None
    if r["n_due"] >= max(3, 0.2 * r["n_seen"]):
        return "Due for revision", f"{r['n_due']} questions due for review"
    if days_idle is not None and days_idle >= STALE_DAYS:
        return "Due for revision", f"Not practised for {days_idle} days"
    if r["coverage"] < 0.5:
        return "In progress", f"Only {r['coverage']:.0%} of questions done"
    if ra is None or ra < WEAK_ACCURACY:
        # tỉ lệ đúng thấp nhưng chưa đủ lượt làm để kết luận là điểm yếu
        return "In progress", f"{ra or 0:.0%} correct, only {r['n_attempts']} attempts (needs ≥{MIN_ATTEMPTS} to rate)"
    if ra >= GOOD_ACCURACY and r["mastered"] >= 0.6:
        return "Strong", f"{ra:.0%} correct, {r['mastered']:.0%} mastered"
    return "Good", f"{ra:.0%} correct"


def _priority(r: dict) -> float:
    """Điểm ưu tiên ôn luyện: càng cao càng nên làm trước."""
    score = 0.0
    if r["recent_accuracy"] is not None and r["n_attempts"]:
        confidence = min(r["n_attempts"], MIN_ATTEMPTS * 2) / (MIN_ATTEMPTS * 2)
        score += (1 - r["recent_accuracy"]) * 3 * confidence
    score += min(r["n_due"], 30) / 10
    score += (1 - r["coverage"]) * 0.8
    score += (1 - r["mastered"]) * 0.5
    return round(score, 3)


def weak_groups(df: pd.DataFrame, by: str = "chapter") -> list[str]:
    if df.empty:
        return []
    return df[df["status"] == "Needs improvement"][by].tolist()


def daily_activity(conn, book_ids=None, days: int = 30, today: date | None = None) -> pd.DataFrame:
    today = today or date.today()
    at = attempts_frame(conn, book_ids)
    idx = pd.date_range(today - timedelta(days=days - 1), today, freq="D").date
    if at.empty:
        return pd.DataFrame({"date": idx, "attempts": 0, "correct": 0, "accuracy": None})
    at["date"] = at["answered_at"].dt.date
    g = at.groupby("date").agg(attempts=("is_correct", "size"), correct=("is_correct", "sum"))
    g = g.reindex(idx, fill_value=0)
    g["accuracy"] = (g["correct"] / g["attempts"]).where(g["attempts"] > 0)
    return g.rename_axis("date").reset_index()


def mastery_distribution(conn, book_ids=None) -> pd.DataFrame:
    qs = questions_frame(conn, book_ids)
    labels = qs["box"].map(lambda b: srs.mastery_label(None if pd.isna(b) else int(b)))
    order = ["Not seen", "Learning", "Remembering", "Mastered"]
    counts = labels.value_counts().reindex(order, fill_value=0)
    return counts.rename_axis("level").reset_index(name="count")


def hardest_questions(conn, book_ids=None, limit: int = 15) -> pd.DataFrame:
    flt, params = _book_filter(book_ids)
    return db.query_df(
        conn,
        f"""SELECT q.id, q.chapter, q.number, q.stem, COUNT(*) AS attempts,
                   SUM(1 - a.is_correct) AS wrong, AVG(a.is_correct) AS accuracy
            FROM attempts a JOIN questions q ON q.id = a.question_id
            WHERE 1=1 {flt}
            GROUP BY q.id, q.chapter, q.number, q.stem HAVING SUM(1 - a.is_correct) > 0
            ORDER BY accuracy ASC, wrong DESC LIMIT ?""",
        params + [limit],
    )


def recommendations(ov: dict, chapters_df: pd.DataFrame, n_needs_review: int = 0) -> list[str]:
    tips: list[str] = []
    if ov["n_questions"] == 0:
        return ["Import your first book in **Import a book**."]
    if n_needs_review:
        tips.append(
            f"🔍 **{n_needs_review} questions have an answer to check** (left out of practice): confirm them in the *Question bank*."
        )
    if ov["n_due"]:
        tips.append(f"**{ov['n_due']} questions are due for review**: do *Review due questions* first so you don't forget them.")
    if not chapters_df.empty:
        weak = chapters_df[chapters_df["status"] == "Needs improvement"]
        for _, r in weak.head(3).iterrows():
            tips.append(f"**{r['chapter']}** needs improvement ({r['reason']}). Re-read the theory, then use *Focus on weak areas*.")
        review = chapters_df[chapters_df["status"] == "Due for revision"]
        for _, r in review.head(3).iterrows():
            tips.append(f"**{r['chapter']}** is due for revision ({r['reason']}).")
        fresh = chapters_df[chapters_df["status"] == "Not started"]
        if len(fresh):
            tips.append(f"**{len(fresh)} chapters not started yet**, for example *{fresh.iloc[0]['chapter']}*.")
    if ov["accuracy_7d"] is not None and ov["accuracy"] is not None and ov["accuracy_7d"] < ov["accuracy"] - 0.1:
        tips.append("Your accuracy over the last 7 days is below your average: slow down and read the explanations carefully.")
    if ov["attempts_today"] == 0:
        tips.append("No practice yet today. Just 20 questions a day keeps your streak going.")
    if not tips:
        tips.append("Good progress! Keep doing *Smart* mode every day.")
    return tips
