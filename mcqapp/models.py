"""Cấu trúc dữ liệu dùng chung cho bước trích xuất câu hỏi."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Option:
    label: str  # "A", "B", ...
    text: str


@dataclass
class ParsedQuestion:
    chapter: str
    number: int | None
    stem: str
    options: list[Option]
    answer: list[str] = field(default_factory=list)  # nhãn đáp án đúng, vd ["B"] hoặc ["A", "C"]
    explanation: str = ""
    topic: str = ""
    page: int | None = None
    section: int = 0  # tăng mỗi khi số câu bị đánh lại từ đầu (dùng để ghép đáp án)
    # Nguồn gốc đáp án, để kiểm soát độ chính xác
    answer_source: str = ""  # "inline", "star", "key", "key-order", "ai", "json"
    answer_line: tuple[int, str] | None = None  # (trang, dòng đáp án) — để đối chiếu kết quả kiểm tra OCR
    needs_review: bool = False  # đáp án chưa chắc chắn: không đưa vào luyện tập cho tới khi xác nhận
    review_reason: str = ""
    evidence_png: bytes | None = field(default=None, repr=False)  # ảnh cắt dòng đáp án trong sách

    def flag(self, reason: str, evidence: bytes | None = None) -> None:
        self.needs_review = True
        self.review_reason = "; ".join(x for x in (self.review_reason, reason) if x)
        if evidence and not self.evidence_png:
            self.evidence_png = evidence

    @property
    def has_answer(self) -> bool:
        labels = {o.label for o in self.options}
        return bool(self.answer) and all(a in labels for a in self.answer)


@dataclass
class AnswerEntry:
    """Một dòng trong bảng đáp án / phần lời giải tách rời khỏi câu hỏi."""

    chapter: str
    number: int
    answer: list[str]
    explanation: str = ""
    section: int = 0
    answer_line: tuple[int, str] | None = None


@dataclass
class ParseResult:
    questions: list[ParsedQuestion]
    answer_entries: list[AnswerEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    quality: object | None = None  # importers.quality.Quality: điểm và báo cáo từng chương

    @property
    def n_missing_answer(self) -> int:
        return sum(1 for q in self.questions if not q.has_answer)

    @property
    def n_needs_review(self) -> int:
        return sum(1 for q in self.questions if q.has_answer and q.needs_review)
