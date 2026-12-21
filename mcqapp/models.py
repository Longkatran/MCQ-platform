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


@dataclass
class ParseResult:
    questions: list[ParsedQuestion]
    answer_entries: list[AnswerEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def n_missing_answer(self) -> int:
        return sum(1 for q in self.questions if not q.has_answer)
