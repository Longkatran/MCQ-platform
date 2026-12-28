"""Lặp lại ngắt quãng (spaced repetition) theo hệ hộp Leitner.

Mỗi câu nằm trong một "hộp" từ 0 đến 5. Trả lời đúng → lên một hộp, khoảng cách ôn dài ra.
Trả lời sai → về hộp 0 và phải ôn lại ngay. Câu ở hộp 4–5 được coi là đã thành thạo.
"""
from __future__ import annotations

from datetime import datetime, timedelta

INTERVAL_DAYS = {0: 0, 1: 1, 2: 3, 3: 7, 4: 16, 5: 35}
MAX_BOX = 5
MASTERED_BOX = 4
RELEARN_DELAY = timedelta(minutes=10)


def next_state(box: int | None, is_correct: bool, now: datetime) -> tuple[int, datetime]:
    """Trả về (hộp mới, thời điểm đến hạn ôn tiếp theo)."""
    if not is_correct:
        return 0, now + RELEARN_DELAY
    new_box = 1 if box is None else min(box + 1, MAX_BOX)
    return new_box, now + timedelta(days=INTERVAL_DAYS[new_box])


def mastery_label(box: int | None) -> str:
    if box is None:
        return "Not seen"
    if box >= MASTERED_BOX:
        return "Mastered"
    if box >= 2:
        return "Remembering"
    return "Learning"
