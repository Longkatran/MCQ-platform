"""Chấm điểm kết quả đọc sách, để app tự nhận ra khi đọc kém và thử cách đọc khác.

Điểm 0–100, dựa trên những dấu hiệu sách bị đọc sai mà ta đã gặp thật:
- nhiều câu không có đáp án (đáp án bị ghép lệch hoặc bảng đáp án không được nhận ra),
- số câu trong một chương bị nhảy hoặc lặp (đánh số sai, hai chương bị gộp),
- dòng đáp án không khớp được với câu nào,
- đáp án không nằm trong các phương án.
"""
from __future__ import annotations

from collections import Counter, OrderedDict
from dataclasses import dataclass, field

from ..models import ParseResult


@dataclass
class ChapterReport:
    chapter: str
    questions: int
    answered: int
    missing_numbers: list[int] = field(default_factory=list)  # số bị nhảy (vd có 1..10 nhưng thiếu 7)
    repeated_numbers: list[int] = field(default_factory=list)  # số xuất hiện hơn một lần
    unanswered_numbers: list[int] = field(default_factory=list)


@dataclass
class Quality:
    score: int  # 0–100
    answered_share: float
    chapters: list[ChapterReport]
    issues: list[str]  # mô tả ngắn, bằng tiếng Anh (hiện trên trang Import)

    @property
    def good(self) -> bool:
        return self.score >= 90


def _ranges(nums: list[int], limit: int = 8) -> str:
    """[3,4,5,9] → "3–5, 9" (rút gọn để hiện trên màn hình)."""
    out, nums = [], sorted(set(nums))
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(f"{nums[i]}–{nums[j]}" if j > i else str(nums[i]))
        i = j + 1
    return ", ".join(out[:limit]) + (" …" if len(out) > limit else "")


def assess(result: ParseResult) -> Quality:
    qs = result.questions
    if not qs:
        return Quality(0, 0.0, [], ["No questions found."])
    by_ch: OrderedDict[str, list] = OrderedDict()
    for q in qs:
        by_ch.setdefault(q.chapter or "(No chapter)", []).append(q)

    chapters = []
    n_gaps = n_repeats = 0
    for ch, items in by_ch.items():
        nums = [q.number for q in items if q.number is not None]
        counts = Counter(nums)
        repeated = sorted(n for n, k in counts.items() if k > 1)
        missing = []
        if nums:
            lo, hi = min(nums), max(nums)
            if hi - lo < 2000:
                missing = [n for n in range(lo, hi + 1) if n not in counts]
        rep = ChapterReport(
            chapter=ch, questions=len(items), answered=sum(q.has_answer for q in items),
            missing_numbers=missing, repeated_numbers=repeated,
            unanswered_numbers=sorted(q.number for q in items if not q.has_answer and q.number is not None),
        )
        chapters.append(rep)
        n_gaps += len(missing)
        n_repeats += sum(counts[n] - 1 for n in repeated)

    n = len(qs)
    answered = sum(q.has_answer for q in qs) / n
    numbering = max(0.0, 1 - (n_gaps + n_repeats) / n)
    bad_answer = sum(1 for q in qs if q.answer and not set(q.answer) <= {o.label for o in q.options}) / n
    unmatched = 0.0
    for w in result.warnings:  # "N answer-key lines could not be matched to any question."
        if "could not be matched" in w:
            try:
                unmatched = min(1.0, int(w.split()[0]) / n)
            except ValueError:
                pass
    score = round(100 * (0.6 * answered + 0.2 * numbering + 0.1 * (1 - unmatched) + 0.1 * (1 - bad_answer)))

    issues = []
    if answered < 0.9:
        issues.append(f"Only {answered:.0%} of questions have an answer.")
    for c in chapters:
        if c.repeated_numbers:
            issues.append(f"{c.chapter}: question numbers repeated ({_ranges(c.repeated_numbers)}) — "
                          "two lists may have been joined.")
        if len(c.missing_numbers) > max(2, c.questions // 20):
            issues.append(f"{c.chapter}: question numbers missing ({_ranges(c.missing_numbers)}).")
    if unmatched > 0.05:
        issues.append("Many answer-key lines did not match a question.")
    return Quality(score, answered, chapters, issues)


def describe_numbers(nums: list[int]) -> str:
    return _ranges(nums) if nums else ""
