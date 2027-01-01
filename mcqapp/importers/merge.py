"""Ghép đáp án / lời giải nằm ở phần riêng (cuối chương, cuối sách) vào đúng câu hỏi."""
from __future__ import annotations

import re
from collections import defaultdict

from ..models import AnswerEntry, ParsedQuestion, ParseResult


def _norm_chapter(ch: str) -> str:
    """'Chương 1: Tim mạch' và 'CHƯƠNG 1' đều thành 'chương 1'."""
    ch = ch.strip().lower()
    m = re.match(r"^(\S+\s+[0-9ivxlc]+)", ch)
    return m.group(1) if m else ch


def merge_answers(result: ParseResult) -> ParseResult:
    questions = result.questions
    entries = result.answer_entries
    if not entries:
        return _finalize(result)

    used: set[int] = set()

    def apply(q: ParsedQuestion, idx: int, weak: bool = False) -> None:
        e = entries[idx]
        if q.answer and e.answer and sorted(q.answer) != sorted(e.answer):
            q.flag(f"Answer in the question ({', '.join(q.answer)}) differs from the answer key ({', '.join(e.answer)})")
        if not q.answer:
            q.answer = list(e.answer)
            q.answer_source = "key-order" if weak else "key"
            q.answer_line = e.answer_line
            if weak:
                q.flag("Answer matched to the answer key by order only (chapter and question number did not match)")
        if e.explanation and not q.explanation:
            q.explanation = e.explanation
        used.add(idx)

    # 1) Khớp theo (chương, số câu)
    by_chapter: dict[tuple[str, int], list[int]] = defaultdict(list)
    for idx, e in enumerate(entries):
        if e.chapter:
            by_chapter[(_norm_chapter(e.chapter), e.number)].append(idx)
    pending: list[ParsedQuestion] = []
    for q in questions:
        if q.number is None:
            continue
        cands = [k for k in by_chapter.get((_norm_chapter(q.chapter), q.number), []) if k not in used]
        if q.chapter and cands:
            apply(q, cands[0])
        else:
            pending.append(q)

    # 2) Khớp theo số câu nếu số câu là duy nhất trong cả sách
    q_count: dict[int, int] = defaultdict(int)
    for q in questions:
        if q.number is not None:
            q_count[q.number] += 1
    e_by_num: dict[int, list[int]] = defaultdict(list)
    for idx, e in enumerate(entries):
        if idx not in used:
            e_by_num[e.number].append(idx)
    still: list[ParsedQuestion] = []
    for q in pending:
        cands = e_by_num.get(q.number, [])
        if q_count[q.number] == 1 and len(cands) == 1 and cands[0] not in used:
            apply(q, cands[0])
        else:
            still.append(q)

    # 3) Khớp theo thứ tự các đợt đánh số (đợt câu hỏi thứ k ↔ đợt đáp án thứ k)
    if still:
        q_sections: dict[int, dict[int, ParsedQuestion]] = defaultdict(dict)
        for q in questions:
            if q.number is not None:
                q_sections[q.section][q.number] = q
        e_sections: dict[int, dict[int, int]] = defaultdict(dict)
        for idx, e in enumerate(entries):
            e_sections[e.section][e.number] = idx
        q_keys, e_keys = sorted(q_sections), sorted(e_sections)
        if len(q_keys) == len(e_keys):
            still_ids = {id(q) for q in still}
            for qk, ek in zip(q_keys, e_keys):
                for num, q in q_sections[qk].items():
                    idx = e_sections[ek].get(num)
                    if id(q) in still_ids and idx is not None and idx not in used:
                        apply(q, idx, weak=True)

    unused = len(entries) - len(used)
    if unused:
        result.warnings.append(f"{unused} answer-key lines could not be matched to any question.")
    return _finalize(result)


def _stem_key(q: ParsedQuestion) -> str:
    # chỉ lấy phần đầu mỗi phương án: phương án cuối trang hay bị dính chữ chân trang khi OCR
    return re.sub(r"\W+", "", (q.stem + "|".join(o.text[:30] for o in q.options)).lower())


def _drop_unanswered_duplicates(result: ParseResult) -> None:
    """Bỏ câu chưa có đáp án nếu trùng với một câu đã có đáp án.

    Thường gặp ở sách có "đề thi mẫu" in lại các câu đã có ở các chương.
    """
    from difflib import SequenceMatcher

    answered = [_stem_key(q) for q in result.questions if q.has_answer]
    exact = set(answered)

    def is_dup(key: str) -> bool:
        if key in exact:
            return True
        # so gần đúng: bản in lại qua OCR thường lệch vài ký tự.
        # Dựng chỉ mục cho `key` một lần (set_seq2) rồi đổi câu so sánh (set_seq1) — nhanh hơn nhiều lần;
        # bỏ qua ngay các câu dài/ngắn hơn hẳn (không thể giống > 90%).
        sm = SequenceMatcher(None, autojunk=False)
        sm.set_seq2(key)
        n = len(key)
        for other in answered:
            m = len(other)
            if 2 * min(n, m) / max(n + m, 1) <= 0.9:
                continue
            sm.set_seq1(other)
            if sm.quick_ratio() > 0.9 and sm.ratio() > 0.9:
                return True
        return False

    kept = [q for q in result.questions if q.has_answer or not is_dup(_stem_key(q))]
    dropped = len(result.questions) - len(kept)
    if dropped:
        result.questions = kept
        result.warnings.append(f"Skipped {dropped} repeated questions (reprinted from other chapters, e.g. a sample exam).")


def _finalize(result: ParseResult) -> ParseResult:
    _drop_unanswered_duplicates(result)
    for q in result.questions:
        labels = {o.label for o in q.options}
        bad = [a for a in q.answer if a not in labels]
        if bad:
            result.warnings.append(
                f"Question {q.number} ({q.chapter or 'no chapter'}): answer {', '.join(bad)} is not one of the options."
            )
    missing = result.n_missing_answer
    if missing:
        result.warnings.append(f"{missing} questions have no single answer (for example matching questions, or the "
                               "answer was not found). They are not saved unless you untick “Save only questions "
                               "with an answer” below.")
    return result


def dedupe(questions: list[ParsedQuestion]) -> list[ParsedQuestion]:
    """Bỏ câu trùng (xảy ra khi các đoạn AI đọc chồng lên nhau). Giữ bản đầy đủ hơn."""
    out: dict[tuple, ParsedQuestion] = {}
    for q in questions:
        key = (_norm_chapter(q.chapter), q.number, re.sub(r"\W+", "", q.stem.lower())[:80])
        prev = out.get(key)
        if prev is None or _richness(q) > _richness(prev):
            out[key] = q
    return list(out.values())


def _richness(q: ParsedQuestion) -> int:
    return len(q.stem) + sum(len(o.text) for o in q.options) + len(q.explanation) + (100 if q.answer else 0)
