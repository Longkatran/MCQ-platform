"""Bộ tách câu hỏi trắc nghiệm theo quy tắc (không cần AI, chạy offline).

Nhận dạng các định dạng phổ biến trong sách tiếng Việt và tiếng Anh:

    Chương 1: Tên chương
    Câu 1. Nội dung câu hỏi ...           (hoặc "Question 1:", "1.", "Câu hỏi 1")
    A. phương án   B. phương án             (mỗi dòng một phương án hoặc nhiều trên một dòng)
    *C. phương án đúng được đánh dấu sao
    Đáp án: B                                (hoặc "Answer: B", "ĐA: B", "Chọn B")
    Giải thích: ...                          (hoặc "Lời giải:", "Explanation:")

và bảng đáp án / lời giải tách riêng ở cuối chương hoặc cuối sách:

    ĐÁP ÁN
    1.A  2.C  3.B ...          hoặc   Câu 1: B. Giải thích ...
"""
from __future__ import annotations

import re

from ..models import AnswerEntry, Option, ParsedQuestion, ParseResult
from .readers import Page

_I = re.IGNORECASE

CHAPTER_RE = re.compile(
    r"^\s*(?:CHƯƠNG|CHAPTER|PHẦN|PART|CHỦ\s*ĐỀ|UNIT|BÀI|SECTION|MODULE)\s+"
    r"([0-9]{1,3}|[IVXLC]{1,6})(?!\w)\s*[.:\-–—]?\s*(.*)$",
    _I,
)
QUESTION_RE = re.compile(r"^\s*(?:Câu\s*hỏi|Câu|Question|Q)\s*(\d{1,4})\s*[.:)\-–—]?\s*(.*)$", _I)
BARE_QUESTION_RE = re.compile(r"^\s*(\d{1,4})\s*[.)]\s+(\S.*)$")
OPTION_RE = re.compile(r"^\s*(\*)?\s*\(?([A-Ha-h])\s*[.)\]:]\s*(.*)$")
INLINE_OPTION_RE = re.compile(r"(?:^|(?<=\s))(\*?)\(?([A-H])\s*[.)]\s+")
_LETTERS = r"[A-H](?:\s*(?:,|;|&|\+|và|and)\s*[A-H])*"
ANSWER_RE = re.compile(
    r"^\s*(?:Đáp\s*án(?:\s*đúng)?|Đ\.?\s*/?\s*A\.?|Answer|Correct\s*answer|Ans|Chọn|Key)"
    rf"\s*[:.\-–—)]?\s*(?:là\s*)?(?:câu\s*)?\(?({_LETTERS})\)?(?!\w)\s*[.:\-–—]?\s*(.*)$",
    _I,
)
EXPLANATION_RE = re.compile(
    r"^\s*(?:Giải\s*thích|Lời\s*giải|Hướng\s*dẫn(?:\s*giải)?|Giải|Explanation|Rationale|"
    r"Bình\s*luận|Phân\s*tích|Ghi\s*chú)(?:\s*chi\s*tiết)?\s*[:.\-–—]\s*(.*)$",
    _I,
)
KEY_HEADING_RE = re.compile(
    r"^\s*(?:BẢNG\s*|GỢI\s*Ý\s*)?(?:ĐÁP\s*ÁN|ANSWER\s*KEYS?|ANSWERS|HƯỚNG\s*DẪN\s*GIẢI|LỜI\s*GIẢI)"
    r"(?:\s*(?:VÀ|&|AND)\s*(?:LỜI\s*GIẢI|GIẢI\s*THÍCH|HƯỚNG\s*DẪN\s*GIẢI|EXPLANATIONS?)(?:\s*CHI\s*TIẾT)?)?"
    r"(?:\s*CHI\s*TIẾT)?(?:\s*(?:CHƯƠNG|CHAPTER|PHẦN)\s*\S+)?\s*[:.]?\s*$",
    _I,
)
KEY_ENTRY_RE = re.compile(
    rf"^\s*(?:Câu\s*(?:hỏi)?\s*|Question\s*)?(\d{{1,4}})\s*[.:)\-–—]?\s*(?:Đáp\s*án\s*[:.]?\s*)?\(?({_LETTERS})\)?(?!\w)"
    r"\s*[.:\-–—]?\s*(.*)$",
    _I,
)
DENSE_KEY_LINE_RE = re.compile(r"^(?:\s*\d{1,4}\s*[.:)\-–—]?\s*[A-H]\s*[,;|]?)+\s*$")
DENSE_PAIR_RE = re.compile(r"(\d{1,4})\s*[.:)\-–—]?\s*([A-H])")
NUMBER_ROW_RE = re.compile(r"^(?:\s*\d{1,4}\s*[|]?)+\s*$")
LETTER_ROW_RE = re.compile(r"^(?:\s*[A-H]\s*[|]?)+\s*$")
PAGE_NUMBER_RE = re.compile(r"^\s*(?:Trang|Page)?\s*[-–]?\s*\d{1,4}\s*[-–]?\s*$", _I)
CORRECT_SUFFIX_RE = re.compile(r"\s*(?:\((?:đúng|correct|đ)\)|✓|✔|\[x\])\s*$", _I)


def _split_letters(s: str) -> list[str]:
    return sorted(set(re.findall(r"[A-H]", s.upper())))


def _join(a: str, b: str) -> str:
    if not a:
        return b
    if a.endswith("-") and not a.endswith(" -"):
        return a[:-1] + b  # nối từ bị ngắt dòng bằng gạch nối
    return a + " " + b


class _Parser:
    def __init__(self) -> None:
        self.questions: list[ParsedQuestion] = []
        self.entries: list[AnswerEntry] = []
        self.warnings: list[str] = []
        self.chapter = ""
        self.mode = "q"  # "q": đang đọc câu hỏi; "key": đang đọc bảng đáp án/lời giải
        self.q: ParsedQuestion | None = None
        self.field = "stem"
        self.stars: set[str] = set()
        self.last_q_number: int | None = None
        self.q_section = 0
        self.last_key_number: int | None = None
        self.key_section = 0
        self.last_entry: AnswerEntry | None = None
        self.uses_labeled_questions = False

    # ---------- câu hỏi ----------
    def finish_question(self) -> None:
        q = self.q
        self.q = None
        if q is None:
            return
        if len(q.options) < 2:
            label = f"Câu {q.number}" if q.number is not None else "Một câu hỏi"
            self.warnings.append(f"{label} ({q.chapter or 'không rõ chương'}): không tìm thấy đủ phương án, đã bỏ qua.")
            return
        if not q.answer and self.stars and len(self.stars) < len(q.options):
            q.answer = sorted(self.stars)
        q.stem = q.stem.strip()
        q.explanation = q.explanation.strip()
        for o in q.options:
            o.text = o.text.strip()
        self.questions.append(q)

    def start_question(self, number: int | None, text: str, page: int) -> None:
        self.finish_question()
        if number is not None:
            if self.last_q_number is not None and number <= self.last_q_number:
                self.q_section += 1
            self.last_q_number = number
        self.q = ParsedQuestion(
            chapter=self.chapter, number=number, stem=text.strip(), options=[], page=page, section=self.q_section
        )
        self.field = "stem"
        self.stars = set()

    def add_options_from_line(self, line: str) -> bool:
        """Thêm phương án nếu dòng bắt đầu bằng nhãn phương án kế tiếp. Trả về True nếu đã xử lý."""
        q = self.q
        assert q is not None
        expected = chr(ord("A") + len(q.options))
        m = OPTION_RE.match(line)
        if not m or m.group(2).upper() != expected:
            return False
        # Tách nhiều phương án trên cùng một dòng: "A. x   B. y   C. z"
        matches = [mm for mm in INLINE_OPTION_RE.finditer(line)]
        seq = []
        want = expected
        for mm in matches:
            if mm.group(2) == want:
                seq.append(mm)
                want = chr(ord(want) + 1)
        if len(seq) <= 1 or m.group(2) != m.group(2).upper():
            self._add_option(expected, m.group(3), bool(m.group(1)))
            return True
        for i, mm in enumerate(seq):
            end = seq[i + 1].start() if i + 1 < len(seq) else len(line)
            self._add_option(mm.group(2), line[mm.end():end], bool(mm.group(1)))
        return True

    def _add_option(self, label: str, text: str, starred: bool) -> None:
        assert self.q is not None
        text = text.strip()
        if CORRECT_SUFFIX_RE.search(text):
            text = CORRECT_SUFFIX_RE.sub("", text)
            starred = True
        if starred:
            self.stars.add(label)
        self.q.options.append(Option(label, text))
        self.field = "option"

    def append_text(self, line: str) -> None:
        q = self.q
        if q is None:
            return
        text = line.strip()
        if self.field == "stem":
            q.stem = _join(q.stem, text)
        elif self.field == "option" and q.options:
            q.options[-1].text = _join(q.options[-1].text, text)
        elif self.field == "explanation":
            q.explanation = _join(q.explanation, text)

    # ---------- bảng đáp án ----------
    def add_entry(self, number: int, letters: str, explanation: str = "") -> None:
        if self.last_key_number is not None and number <= self.last_key_number:
            self.key_section += 1
        self.last_key_number = number
        entry = AnswerEntry(
            chapter=self.chapter,
            number=number,
            answer=_split_letters(letters),
            explanation=explanation.strip(),
            section=self.key_section,
        )
        self.entries.append(entry)
        self.last_entry = entry

    # ---------- vòng lặp chính ----------
    def run(self, lines: list[tuple[int, str]]) -> None:
        self.uses_labeled_questions = sum(1 for _, ln in lines if QUESTION_RE.match(ln)) >= 2
        i = 0
        n = len(lines)
        while i < n:
            page, raw = lines[i]
            line = raw.rstrip()
            i += 1
            if not line.strip() or PAGE_NUMBER_RE.match(line):
                continue

            m = CHAPTER_RE.match(line)
            if m and not OPTION_RE.match(line):
                self.finish_question()
                title = m.group(2).strip()
                kw = line.strip().split()[0].capitalize()
                self.chapter = f"{kw} {m.group(1)}" + (f": {title}" if title else "")
                self.last_entry = None
                continue

            if KEY_HEADING_RE.match(line):
                nxt = self._next_nonempty(lines, i)
                if self.q is not None and self.q.options and not self.q.answer and nxt and re.match(r"^\s*\(?([A-H])\)?\s*(?:[.:\-–—]\s*(.*))?$", nxt):
                    # "Đáp án:" rồi xuống dòng mới ghi chữ cái → đáp án của câu hiện tại
                    mm = re.match(r"^\s*\(?([A-H])\)?\s*(?:[.:\-–—]\s*(.*))?$", nxt)
                    self.q.answer = [mm.group(1)]
                    if mm.group(2):
                        self.q.explanation = _join(self.q.explanation, mm.group(2))
                    self.field = "explanation"
                    i = self._index_after_next_nonempty(lines, i)
                    continue
                self.finish_question()
                self.mode = "key"
                self.last_entry = None
                continue

            if self.mode == "key" and QUESTION_RE.match(line) and self._options_follow(lines, i):
                self.mode = "q"  # bảng đáp án đã hết, gặp câu hỏi mới

            if self.mode == "key":
                if self._handle_key_line(line, lines, i):
                    if self._consumed_next:
                        i = self._index_after_next_nonempty(lines, i)
                    continue
                # Có vẻ là câu hỏi mới (có phương án theo sau) → quay lại chế độ đọc câu hỏi
                if self._question_number(line, lines, i) is not None and self._options_follow(lines, i):
                    self.mode = "q"
                else:
                    if self.last_entry is not None:
                        em = EXPLANATION_RE.match(line)
                        self.last_entry.explanation = _join(self.last_entry.explanation, (em.group(1) if em else line).strip())
                    continue

            self._handle_question_line(page, line, lines, i)
        self.finish_question()

    _consumed_next = False

    def _handle_key_line(self, line: str, lines, i: int) -> bool:
        self._consumed_next = False
        s = line.strip()
        if DENSE_KEY_LINE_RE.match(s):
            for num, letter in DENSE_PAIR_RE.findall(s):
                self.add_entry(int(num), letter)
            return True
        if NUMBER_ROW_RE.match(s):
            nxt = self._next_nonempty(lines, i)
            nums = re.findall(r"\d{1,4}", s)
            if nxt and LETTER_ROW_RE.match(nxt.strip()):
                letters = re.findall(r"[A-H]", nxt)
                if len(letters) == len(nums):
                    for num, letter in zip(nums, letters):
                        self.add_entry(int(num), letter)
                    self._consumed_next = True
                    return True
        m = KEY_ENTRY_RE.match(s)
        if m:
            rest = m.group(3)
            em = EXPLANATION_RE.match(rest) if rest else None
            self.add_entry(int(m.group(1)), m.group(2), em.group(1) if em else rest)
            return True
        return False

    def _handle_question_line(self, page: int, line: str, lines, i: int) -> None:
        num = self._question_number(line, lines, i)
        if num is not None:
            m = QUESTION_RE.match(line) or BARE_QUESTION_RE.match(line)
            self.start_question(num, m.group(2), page)
            return
        q = self.q
        if q is None:
            return
        if self.field in ("stem", "option") and self.add_options_from_line(line):
            return
        m = ANSWER_RE.match(line)
        if m and q.options:
            q.answer = _split_letters(m.group(1))
            if m.group(2):
                em = EXPLANATION_RE.match(m.group(2))
                q.explanation = _join(q.explanation, em.group(1) if em else m.group(2))
            self.field = "explanation"
            return
        m = EXPLANATION_RE.match(line)
        if m and q.options:
            self.field = "explanation"
            q.explanation = _join(q.explanation, m.group(1))
            return
        self.append_text(line)

    def _question_number(self, line: str, lines, i: int) -> int | None:
        m = QUESTION_RE.match(line)
        if m:
            return int(m.group(1))
        m = BARE_QUESTION_RE.match(line)
        if not m:
            return None
        num = int(m.group(1))
        # Tránh nhầm danh sách đánh số "1. 2. 3." bên trong đề bài/lời giải với câu hỏi mới:
        # chỉ coi là câu hỏi khi câu trước đã đủ phương án và ngay sau đó có phương án A.
        if self.q is not None and len(self.q.options) < 2:
            return None
        if not self._options_follow(lines, i):
            return None
        if self.last_q_number is None or num == self.last_q_number + 1 or num == 1 or not self.uses_labeled_questions:
            return num
        return None

    @staticmethod
    def _next_nonempty(lines, i: int) -> str | None:
        while i < len(lines):
            if lines[i][1].strip() and not PAGE_NUMBER_RE.match(lines[i][1]):
                return lines[i][1]
            i += 1
        return None

    @staticmethod
    def _index_after_next_nonempty(lines, i: int) -> int:
        while i < len(lines):
            if lines[i][1].strip() and not PAGE_NUMBER_RE.match(lines[i][1]):
                return i + 1
            i += 1
        return i

    @staticmethod
    def _options_follow(lines, i: int) -> bool:
        seen = 0
        while i < len(lines) and seen < 6:
            text = lines[i][1]
            if text.strip():
                seen += 1
                m = OPTION_RE.match(text)
                if m and m.group(2).upper() == "A":
                    return True
                if QUESTION_RE.match(text) or CHAPTER_RE.match(text) or KEY_HEADING_RE.match(text) or (
                    BARE_QUESTION_RE.match(text) and not OPTION_RE.match(text)
                ):
                    return False  # gặp câu/chương khác trước khi thấy phương án
            i += 1
        return False


def parse_pages(pages: list[Page]) -> ParseResult:
    lines: list[tuple[int, str]] = []
    for p in pages:
        for ln in p.text.splitlines():
            lines.append((p.number, ln))
    parser = _Parser()
    parser.run(lines)
    return ParseResult(parser.questions, parser.entries, parser.warnings)


def parse_text(text: str) -> ParseResult:
    return parse_pages([Page(1, text)])
