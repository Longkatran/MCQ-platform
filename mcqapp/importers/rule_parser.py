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
from dataclasses import dataclass

from ..models import AnswerEntry, Option, ParsedQuestion, ParseResult
from .readers import Page

_I = re.IGNORECASE

CHAPTER_RE = re.compile(
    r"^\s*(?:CHƯƠNG|CHAPTER|PHẦN|PART|CHỦ\s*ĐỀ|UNIT|BÀI|SECTION|MODULE|DOMAIN|LĨNH\s*VỰC)\s+"
    r"([0-9]{1,3}|[IVXLC]{1,6})(?!\w)\s*[.:\-–—]?\s*(.*)$",
    _I,
)
# Tiêu đề phần không đánh số: đề thi mẫu, bài kiểm tra...
SECTION_HEADING_RE = re.compile(
    r"(?:^|\s)((?:SAMPLE\s+EXAM|PRACTICE\s+(?:EXAM|TEST)|MOCK\s+EXAM|POST-?\s?TEST|PRE-?\s?TEST|FINAL\s+EXAM|"
    r"ĐỀ\s+THI\s+(?:THỬ|MẪU)|ĐỀ\s+MẪU|ĐỀ\s+KIỂM\s+TRA|BÀI\s+KIỂM\s+TRA(?:\s+CUỐI\s+KHÓA)?)(?:\s+\d{1,3})?)(?=\s|$)",
    _I,
)
QUESTION_RE = re.compile(r"^\s*(?:Câu\s*hỏi|Câu|Question|Q)\s*(\d{1,4})\s*[.:)\-–—]?\s*(.*)$", _I)
# "12. ..." và các dạng OCR đọc lệch: "12...", "12,", "1I." (1 bị đọc thành I/l)
BARE_QUESTION_RE = re.compile(r"^\s*((?=[\dIl|O]*\d)[\dIl|O]{1,4})\s*(?:[.)][.,]*|,)\s+(\S.*)$")
_OCR_DIGITS = str.maketrans({"I": "1", "l": "1", "|": "1", "O": "0"})


def _bare_number(m: re.Match) -> int:
    return int(m.group(1).translate(_OCR_DIGITS))
OPTION_RE = re.compile(r"^\s*(\*)?\s*\(?([A-Ha-h])\s*(?:[.)\]:]|,(?=\s))\s*(.*)$")
INLINE_OPTION_RE = re.compile(r"(?:^|(?<=\s))(\*?)\(?([A-H])\s*(?:[.)]|,(?=\s))\s+")
_LETTERS = r"[A-H](?:\s*(?:,|;|&|\+|và|and)\s*[A-H])*"
ANSWER_RE = re.compile(
    r"^\s*(?:Đáp\s*án(?:\s*đúng)?|Đ\.?\s*/?\s*A\.?|Answer|Correct\s*answer|Ans|Chọn|Key)"
    rf"\s*[:.\-–—)]?\s*(?:là\s*)?(?:câu\s*)?\(?({_LETTERS})\)?(?!\w)\s*[.:\-–—]?\s*(.*)$",
    _I,
)
# "D is the correct answer." / "The correct answer is D" / "Đáp án đúng là D"
ANSWER_IS_RE = re.compile(
    rf"^\s*(?:\(?({_LETTERS}|[€©8])\)?\s*(?:is|are)\s+the\s+(?:correct|right|best)\s+answers?"
    rf"|The\s+(?:correct|right|best)\s+answers?\s+(?:is|are)\s*:?\s*\(?({_LETTERS})\)?(?!\w))\s*[.:\-–—]?\s*(.*)$",
    _I,
)
EXPLANATION_RE = re.compile(
    r"^\s*(?:Giải\s*thích|Lời\s*giải|Hướng\s*dẫn(?:\s*giải)?|Giải|Explanation|Rationale|Justification|Reasoning|"
    r"Bình\s*luận|Phân\s*tích|Ghi\s*chú)(?:\s*chi\s*tiết)?\s*[:.\-–—]\s*(.*)$",
    _I,
)
KEY_HEADING_RE = re.compile(
    r"^\s*(?:BẢNG\s*|GỢI\s*Ý\s*)?(?:ĐÁP\s*ÁN|ANSWER\s*KEYS?|ANSWERS|HƯỚNG\s*DẪN\s*GIẢI|LỜI\s*GIẢI)"
    r"(?:\s*(?:VÀ|&|AND)\s*(?:LỜI\s*GIẢI|GIẢI\s*THÍCH|HƯỚNG\s*DẪN\s*GIẢI|EXPLANATIONS?)(?:\s*CHI\s*TIẾT)?)?"
    r"(?:\s*CHI\s*TIẾT)?(?:\s*(?:CHƯƠNG|CHAPTER|PHẦN)\s*\S+)?\s*[:.]?\s*$"
    # Sách tiếng Anh (Sybex/Wiley, ISC2...): "Appendix A: Answers to Review Questions", "Answers to Chapter 3 Questions"
    r"|^\s*(?:APPENDIX\s*[A-Z0-9]{0,2}\s*[:.\-–—]?\s*)?ANSWERS?\s+(?:TO|FOR)\s+(?:THE\s+)?"
    r"(?:(?:REVIEW|PRACTICE|ASSESSMENT|CHAPTER(?:\s+\d{1,3})?|SELF[-\s]?TEST|END[-\s]OF[-\s]CHAPTER|EXAM)\s*)+"
    r"(?:QUESTIONS|TESTS?|EXAMS?)\s*[:.]?\s*$",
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
    s = s.translate(str.maketrans({"€": "C", "©": "C", "8": "B"}))
    return sorted(set(re.findall(r"[A-H]", s.upper())))


def _join(a: str, b: str) -> str:
    if not a:
        return b
    if a.endswith("-") and not a.endswith(" -"):
        return a[:-1] + b  # nối từ bị ngắt dòng bằng gạch nối
    return a + " " + b


@dataclass(frozen=True)
class ParseOptions:
    """Các lựa chọn khi tách câu. Mặc định hợp với phần lớn sách; khi kết quả kém, app thử các biến thể khác
    (xem importers.parse_with_rules) và giữ cách cho điểm cao nhất."""
    name: str = "default"
    strip_running: bool = True  # bỏ dòng lặp ở đầu/cuối trang (tiêu đề sách, số trang...)
    key_jump: int = 3  # trong bảng đáp án: số câu được phép nhảy mà vẫn coi là đáp án (0 = thoát ngay)
    title_after_chapter: bool = True  # "Chapter 9" rồi dòng "Practice Test 1" = tên chương


DEFAULT_OPTIONS = ParseOptions()


class _Parser:
    def __init__(self, options: ParseOptions = DEFAULT_OPTIONS) -> None:
        self.opt = options
        self.questions: list[ParsedQuestion] = []
        self.entries: list[AnswerEntry] = []
        self.warnings: list[str] = []
        self.chapter = ""
        self.cur_page = 0
        self.chapter_key: tuple[str, str] | None = None
        self.title_votes: dict[tuple[str, str], list[str]] = {}  # các cách viết tên mỗi chương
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
            label = f"Question {q.number}" if q.number is not None else "A question"
            self.warnings.append(f"{label} ({q.chapter or 'no chapter'}): not enough options found, skipped.")
            return
        if not q.answer and self.stars and len(self.stars) < len(q.options):
            q.answer = sorted(self.stars)
            q.answer_source = "star"
            q.answer_line = (q.page or 0, "")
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
            if q.explanation and OPTION_RE.match(text):
                q.explanation += "\n" + text
            else:
                q.explanation = _join(q.explanation, text)

    # ---------- bảng đáp án ----------
    def add_entry(self, number: int, letters: str, explanation: str = "", line: str = "") -> None:
        if self.last_key_number is not None and number <= self.last_key_number:
            self.key_section += 1
        self.last_key_number = number
        entry = AnswerEntry(
            chapter=self.chapter,
            number=number,
            answer=_split_letters(letters),
            explanation=explanation.strip(),
            section=self.key_section,
            answer_line=(self.cur_page, line.strip()),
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
            self.cur_page = page
            line = raw.rstrip()
            i += 1
            if not line.strip() or PAGE_NUMBER_RE.match(line):
                continue

            m = CHAPTER_RE.match(line)
            if m and not OPTION_RE.match(line):
                kw = line.strip().split()[0].capitalize()
                key = (kw.lower(), m.group(1).upper())
                title = m.group(2).strip()
                self.title_votes.setdefault(key, []).append(f"{kw} {m.group(1)}" + (f": {title}" if title else ""))
                if key == self.chapter_key:
                    continue  # tiêu đề chạy ở đầu trang của chính chương đang đọc
                self.finish_question()
                self.chapter_key = key
                title = m.group(2).strip()
                self.chapter = f"{kw} {m.group(1)}" + (f": {title}" if title else "")
                self.last_entry = None
                self.chapter_line_at = i  # dòng kế tiếp có thể là tên chương ("Chapter 9" / "Practice Test 1")
                continue

            m = SECTION_HEADING_RE.search(line) if len(line.strip()) <= 45 else None
            if m and self.opt.title_after_chapter and getattr(self, "chapter_line_at", -1) == i - 1 and self.chapter_key \
                    and self.chapter_key[0] != "section" and ":" not in self.chapter:
                # "Chapter 9" rồi xuống dòng "Practice Test 1": đó là tên của chương, không phải phần mới
                self.chapter = f"{self.chapter}: {line.strip()}"
                kw, num = self.chapter_key
                self.title_votes.setdefault(self.chapter_key, []).append(self.chapter)
                continue
            if m:
                key = ("section", re.sub(r"\W+", " ", m.group(1).upper()))
                if key != self.chapter_key:
                    self.finish_question()
                    self.chapter_key = key
                    self.chapter = m.group(1).strip().title()
                    self.last_entry = None
                continue

            if KEY_HEADING_RE.match(line):
                nxt = self._next_nonempty(lines, i)
                if self.q is not None and self.q.options and not self.q.answer and nxt and re.match(r"^\s*\(?([A-H])\)?\s*(?:[.:\-–—]\s*(.*))?$", nxt):
                    # "Đáp án:" rồi xuống dòng mới ghi chữ cái → đáp án của câu hiện tại
                    mm = re.match(r"^\s*\(?([A-H])\)?\s*(?:[.:\-–—]\s*(.*))?$", nxt)
                    self.q.answer = [mm.group(1)]
                    self.q.answer_source = "inline"
                    self.q.answer_line = (lines[i][0], nxt.strip())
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
                # Có vẻ là câu hỏi mới (có phương án theo sau) → quay lại chế độ đọc câu hỏi.
                # Trừ khi nó mang đúng số đáp án kế tiếp (vd câu 100 là câu nối cặp: lời giải có dòng "A. …"
                # nhưng vẫn là đáp án) → bỏ qua mục đó, vẫn ở phần đáp án.
                num = self._question_number(line, lines, i)
                if num is not None and self.last_key_number is not None and self.opt.key_jump and \
                        self.last_key_number < num <= self.last_key_number + self.opt.key_jump:
                    self.last_key_number = num
                    self.last_entry = None
                    continue
                if num is not None and self._options_follow(lines, i):
                    self.mode = "q"
                else:
                    if self.last_entry is not None:
                        em = EXPLANATION_RE.match(line)
                        self.last_entry.explanation = _join(self.last_entry.explanation, (em.group(1) if em else line).strip())
                    continue

            self._handle_question_line(page, line, lines, i)
        self.finish_question()
        self._unify_chapter_titles()

    def _unify_chapter_titles(self) -> None:
        """Tên chương lấy theo cách viết xuất hiện nhiều nhất (tiêu đề đầu trang hay bị OCR đọc lệch)."""
        from collections import Counter

        rename = {}
        for votes in self.title_votes.values():
            counts = Counter(votes)
            # nhiều nhất; hòa thì lấy tên đầy đủ hơn ("Chapter 1: Security..." thay vì "Chapter 1")
            best = max(counts, key=lambda v: (counts[v], len(v)))
            for v in set(votes):
                rename[v] = best
        for item in (*self.questions, *self.entries):
            item.chapter = rename.get(item.chapter, item.chapter)

    _consumed_next = False

    def _handle_key_line(self, line: str, lines, i: int) -> bool:
        self._consumed_next = False
        s = line.strip()
        if DENSE_KEY_LINE_RE.match(s):
            for num, letter in DENSE_PAIR_RE.findall(s):
                self.add_entry(int(num), letter, line=s)
            return True
        if NUMBER_ROW_RE.match(s):
            nxt = self._next_nonempty(lines, i)
            nums = re.findall(r"\d{1,4}", s)
            if nxt and LETTER_ROW_RE.match(nxt.strip()):
                letters = re.findall(r"[A-H]", nxt)
                if len(letters) == len(nums):
                    for num, letter in zip(nums, letters):
                        self.add_entry(int(num), letter, line=s)
                    self._consumed_next = True
                    return True
        m = KEY_ENTRY_RE.match(s)
        if m:
            rest = m.group(3)
            em = EXPLANATION_RE.match(rest) if rest else None
            self.add_entry(int(m.group(1)), m.group(2), em.group(1) if em else rest, line=s)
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
        m = ANSWER_IS_RE.match(line)
        if m and q.options:
            q.answer = _split_letters(m.group(1) or m.group(2))
            q.answer_source, q.answer_line = "inline", (page, line.strip())
            if m.group(3):
                q.explanation = _join(q.explanation, m.group(3))
            self.field = "explanation"
            return
        m = ANSWER_RE.match(line)
        if m and q.options:
            q.answer = _split_letters(m.group(1))
            q.answer_source, q.answer_line = "inline", (page, line.strip())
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
        num = _bare_number(m)
        raw = m.group(1)
        if self.last_q_number is not None and num != self.last_q_number + 1 and re.search(r"[Il|O]", raw):
            digits = re.sub(r"[Il|O]", "", raw)  # "I6" có thể là "6" kèm ký tự rác
            if digits and int(digits) == self.last_q_number + 1:
                num = int(digits)
        # Tránh nhầm danh sách đánh số "1. 2. 3." bên trong đề bài/lời giải với câu hỏi mới:
        # chỉ coi là câu hỏi khi câu trước đã đủ phương án và ngay sau đó có phương án A.
        if self.q is not None and len(self.q.options) < 2:
            return None
        if not self._options_follow(lines, i):
            return None
        if self.last_q_number is not None and num != self.last_q_number + 1:
            # OCR hay đọc nhầm số (7 → 1, 8 → 3...): nếu câu kế tiếp mang số last+2 thì câu này là last+1
            if self._next_bare_number(lines, i) == self.last_q_number + 2:
                return self.last_q_number + 1
        if self.last_q_number is None or num == self.last_q_number + 1 or num == 1 or not self.uses_labeled_questions:
            return num
        return None

    def _next_bare_number(self, lines, i: int, limit: int = 120) -> int | None:
        for j in range(i, min(len(lines), i + limit)):
            m = BARE_QUESTION_RE.match(lines[j][1])
            if m and not OPTION_RE.match(lines[j][1]) and self._options_follow(lines, j + 1):
                return _bare_number(m)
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


EDGE_LINES = 3  # số dòng đầu/cuối trang được xem là vùng tiêu đề/chân trang


def _norm_edge(line: str) -> str:
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", line.strip().lower()))


def _running_lines(pages: list[Page]) -> set[str]:
    """Dòng lặp lại ở đầu/cuối nhiều trang (tên sách, bản quyền, số trang...) → bỏ đi."""
    from collections import Counter

    if len(pages) < 4:
        return set()
    counts: Counter[str] = Counter()
    for p in pages:
        ls = [ln for ln in p.text.splitlines() if ln.strip()]
        edge = ls[:EDGE_LINES] + ls[-EDGE_LINES:]
        counts.update({_norm_edge(ln) for ln in edge if not _is_heading(ln)})
    limit = max(3, int(0.03 * len(pages)))
    return {
        k for k, c in counts.items()
        if c >= limit and not CHAPTER_RE.match(k) and not OPTION_RE.match(k) and not QUESTION_RE.match(k)
        and not ANSWER_IS_RE.match(k) and not BARE_QUESTION_RE.match(k)
    }


_OCR_LEAD_JUNK = re.compile(
    r"^\s*(?:[|_‘’`'\\/]+(?=\s|[A-Z])|[.,:;]\s|\)\s(?=\d)"
    r"|(?:[^\sA-Za-z]|[^\x00-\x7f]|[a-z])\s(?=[A-H€©]\s*is\s+the\b|[A-H][.,)]\s))\s*"
)
_OCR_TRAIL_JUNK = re.compile(r"\s+(?:[|_‘’`'\\/!;}{]+|[ìíị])\s*$")
_STEM_LEAD_JUNK = re.compile(r"^(\s*(?:Câu\s*hỏi|Câu|Question|Q)?\s*\d{1,4}\s*[.:)\-–—]?)\s*[_|‘’`'\\/]+\s*", re.I)


def _clean_ocr_line(line: str) -> str:
    """Bỏ ký tự rác hay gặp khi OCR: '| reassessment.', '10. _ An enterprise', 'Xis the correct answer. |'."""
    line = _OCR_LEAD_JUNK.sub("", line)
    line = _OCR_TRAIL_JUNK.sub("", line)
    return _STEM_LEAD_JUNK.sub(r"\1 ", line)


def _is_noise(line: str) -> bool:
    """Dòng rác OCR: không có chữ/số nào (vd '.', '~', '| ;')."""
    return bool(line.strip()) and not re.search(r"[^\W_]", line)


_CHAPTER_ANYWHERE_RE = re.compile(CHAPTER_RE.pattern.replace("^\\s*", "(?:^|\\s)", 1), _I)


def _strip_edge_junk(line: str) -> str:
    """'Gast Seem, DOMAIN 1—GOVERNANCE' (logo bị OCR thành chữ rác) → 'DOMAIN 1—GOVERNANCE'."""
    # Dòng bắt đầu như câu hỏi/phương án ("1. ...", "Question 3 ...", "A. ...") là nội dung thật, kể cả khi
    # trong đề có chữ "chapter 1"/"domain 2" — không được cắt (lỗi cũ làm mất câu ở đầu/cuối trang).
    if QUESTION_RE.match(line) or BARE_QUESTION_RE.match(line) or OPTION_RE.match(line):
        return line
    m = _CHAPTER_ANYWHERE_RE.search(line)
    if m and 0 < m.start() <= 30:
        return line[m.start():].strip()
    return line


def _is_heading(line: str) -> bool:
    """Tiêu đề chương/phần: không bao giờ coi là dòng lặp để xóa (cần để biết đang ở chương nào)."""
    return bool(CHAPTER_RE.match(line) or (len(line.strip()) <= 45 and SECTION_HEADING_RE.search(line)))


def _similar(a: str, b: str) -> bool:
    from difflib import SequenceMatcher

    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.8


def parse_pages(pages: list[Page], options: ParseOptions = DEFAULT_OPTIONS) -> ParseResult:
    import copy

    pages = copy.deepcopy(pages)  # không sửa trang gốc: có thể cần tách lại theo cách khác
    for p in pages:
        cleaned = [ln for ln in (_clean_ocr_line(x) for x in p.text.splitlines()) if not _is_noise(ln)]
        nonempty = [i for i, ln in enumerate(cleaned) if ln.strip()]
        for i in nonempty[:EDGE_LINES] + nonempty[-EDGE_LINES:]:
            cleaned[i] = _strip_edge_junk(cleaned[i])
        p.text = "\n".join(cleaned)
    running = _running_lines(pages) if options.strip_running else set()
    lines: list[tuple[int, str]] = []
    for p in pages:
        raw = p.text.splitlines()
        nonempty = [i for i, ln in enumerate(raw) if ln.strip()]
        edge = set(nonempty[:EDGE_LINES] + nonempty[-EDGE_LINES:])
        for i, ln in enumerate(raw):
            if i in edge and not _is_heading(ln):
                k = _norm_edge(ln)
                if k in running or (len(k) <= 80 and any(_similar(k, r) for r in running)):
                    continue
            lines.append((p.number, ln))
    parser = _Parser(options)
    parser.run(lines)
    return ParseResult(parser.questions, parser.entries, parser.warnings)


def parse_text(text: str) -> ParseResult:
    return parse_pages([Page(1, text)])
