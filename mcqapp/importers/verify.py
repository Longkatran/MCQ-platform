"""Kiểm tra chéo đáp án đọc từ trang scan (OCR).

Rủi ro lớn nhất khi OCR là đọc nhầm chính chữ cái đáp án (C → €, B → 8...). Với mỗi dòng đáp án
("B is the correct answer.", "Đáp án: B"), module này:

1. lấy độ tin cậy Tesseract của chữ cái đó trong lần OCR cả trang;
2. cắt riêng ô chữ cái, phóng to, OCR lại ở chế độ một ký tự và chỉ chấp nhận đúng một chữ A–H (lần đọc độc lập thứ hai);
3. chỉ coi là "đã xác minh" khi hai lần đọc giống nhau và độ tin cậy đủ cao.

Đáp án không xác minh được sẽ bị đánh dấu "cần kiểm tra" kèm ảnh cắt dòng đáp án làm bằng chứng,
và không được đưa vào luyện tập cho tới khi người dùng xác nhận.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

MIN_CONFIDENCE = 75.0  # độ tin cậy tối thiểu (0–100) của chữ cái đáp án trong lần OCR đầu
_LETTER_TOKEN = re.compile(r"^\W*([A-H€©8])(?:is|are)?\W*$")
_OCR_FIX = str.maketrans({"€": "C", "©": "C", "8": "B"})


@dataclass
class AnswerCheck:
    line: str  # dòng đáp án đã làm sạch, đúng như parser nhìn thấy
    letters: list[str]  # đáp án đọc được ở lần OCR đầu
    verified: bool
    reason: str = ""
    evidence_png: bytes | None = field(default=None, repr=False)  # ảnh cắt dòng đáp án


def ocr_page(img, lang: str) -> tuple[str, list[AnswerCheck]]:
    """OCR một trang: trả về chữ của trang và kết quả kiểm tra từng dòng đáp án trên trang."""
    import pytesseract
    from pytesseract import Output

    from .rule_parser import ANSWER_IS_RE, ANSWER_RE, _clean_ocr_line, _split_letters

    data = pytesseract.image_to_data(img, lang=lang, config="--psm 6", output_type=Output.DICT)
    lines: list[list[dict]] = []
    key = None
    for i, word in enumerate(data["text"]):
        k = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        if k != key:
            lines.append([])
            key = k
        if word.strip():
            lines[-1].append(
                {
                    "text": word,
                    "conf": float(data["conf"][i]),
                    "box": (data["left"][i], data["top"][i], data["width"][i], data["height"][i]),
                }
            )
    lines = [ln for ln in lines if ln]

    text_lines, checks = [], []
    for words in lines:
        raw = " ".join(w["text"] for w in words)
        text_lines.append(raw)
        cleaned = _clean_ocr_line(raw)
        m_is = ANSWER_IS_RE.match(cleaned)
        m_ans = ANSWER_RE.match(cleaned) if not m_is else None
        if not (m_is or m_ans):
            continue
        letters = _split_letters((m_is.group(1) or m_is.group(2)) if m_is else m_ans.group(1))
        checks.append(_check_line(img, words, cleaned, letters, after_label=bool(m_ans)))
    return "\n".join(text_lines), checks


def _check_line(img, words: list[dict], cleaned: str, letters: list[str], after_label: bool) -> AnswerCheck:
    evidence = _crop_png(img, _union([w["box"] for w in words]), pad=10, max_width=1000)
    if len(letters) != 1:
        return AnswerCheck(cleaned, letters, False, "Multiple-answer question: please check", evidence)

    # Tìm từ chứa chữ cái đáp án: "B" / "Bis" ở đầu dòng, hoặc chữ cái sau "Đáp án:" / "Answer:"
    candidates = list(enumerate(words))
    if after_label:
        idx = next((i for i, w in candidates if re.search(r"(?:án|answer|ans|key|chọn|ĐA)\W*$", w["text"], re.I)), -1)
        candidates = candidates[idx + 1 :]
    found = next(((i, w) for i, w in candidates if _LETTER_TOKEN.match(w["text"])), None)
    token = found[1] if found else None
    if token is None:
        return AnswerCheck(cleaned, letters, False, "Could not locate the answer letter in the image", evidence)

    first_read = _LETTER_TOKEN.match(token["text"]).group(1).translate(_OCR_FIX)
    # Khung chữ Tesseract trả về đôi khi chỉ bao nét dọc bên trái (B, D...): cắt tới sát từ kế tiếp
    nxt = words[found[0] + 1]["box"] if found[0] + 1 < len(words) else None
    second_read = _read_single_letter(img, token["box"], len(token["text"].strip("|'‘’.,:; ")), nxt)
    conf = token["conf"]
    if first_read != letters[0] or second_read != letters[0]:
        return AnswerCheck(
            cleaned, letters, False,
            f"The two reads of the answer letter disagree ({first_read} vs {second_read or '?'})", evidence,
        )
    if conf < MIN_CONFIDENCE:
        return AnswerCheck(cleaned, letters, False, f"Low OCR confidence ({conf:.0f}%)", evidence)
    return AnswerCheck(cleaned, letters, True, "", evidence)


def _read_single_letter(img, box, n_chars: int, next_box=None) -> str:
    """OCR lại riêng ô chữ cái: phóng to 3 lần, chế độ một ký tự; trả về "" nếu không ra đúng một chữ A–H."""
    import pytesseract
    from PIL import Image, ImageOps

    left, top, width, height = box
    if n_chars > 1:  # "Bis" → chỉ lấy phần chữ cái đầu
        right = left + max(width // n_chars, int(height * 0.75))
    elif next_box is not None and next_box[0] > left:
        right = next_box[0] - 2  # tới sát từ kế tiếp ("is")
    else:
        right = left + max(width, int(height * 0.8))
    right = min(right, left + 2 * height)
    pad = max(4, height // 5)
    crop = img.crop((max(0, left - pad), max(0, top - pad), right, top + height + pad))
    crop = crop.resize((crop.width * 3, crop.height * 3), Image.LANCZOS)
    crop = ImageOps.expand(crop, border=30, fill=255)
    # Không dùng tessedit_char_whitelist: với một số bản Tesseract 5, whitelist làm kết quả rỗng.
    # Chế độ "một ký tự" (psm 10) hay trả về rỗng với chữ đậm đứng riêng, nên thử thêm vài chế độ khác.
    # Lần đọc này không biết đáp án của lần đầu: chỉ dừng khi ra đúng MỘT chữ A–H rồi mới đem so.
    for psm in (10, 8, 7, 13):
        out = re.sub(r"[\s.,:;|'‘’]", "", pytesseract.image_to_string(crop, lang="eng", config=f"--psm {psm}"))
        if re.fullmatch(r"[A-H]", out):
            return out
        if out:  # đọc ra ký tự khác (8, €, nhiều ký tự...) → không xác minh được, không thử tiếp
            return ""
    return ""


def _union(boxes):
    left = min(b[0] for b in boxes)
    top = min(b[1] for b in boxes)
    right = max(b[0] + b[2] for b in boxes)
    bottom = max(b[1] + b[3] for b in boxes)
    return left, top, right - left, bottom - top


def _crop_png(img, box, pad: int, max_width: int) -> bytes:
    left, top, width, height = box
    crop = img.crop((max(0, left - pad), max(0, top - pad), left + width + pad, top + height + pad))
    if crop.width > max_width:
        crop = crop.resize((max_width, max(1, int(crop.height * max_width / crop.width))))
    buf = io.BytesIO()
    crop.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def apply_answer_checks(result, pages) -> None:
    """Đánh dấu "cần kiểm tra" mọi đáp án lấy từ trang scan mà chưa được xác minh bằng hai lần đọc."""
    by_page = {p.number: p for p in pages}
    pools: dict[int, list[AnswerCheck]] = {p.number: list(p.answer_checks) for p in pages if p.ocr}
    for q in result.questions:
        if not q.has_answer or not q.answer_line:
            continue
        page_no, line = q.answer_line
        page = by_page.get(page_no)
        if page is None or not page.ocr:
            continue  # chữ thật trong file: đáp án đúng như sách in
        if q.answer_source == "star":
            q.flag("Answer taken from a * mark on a scanned page")
            continue
        pool = pools.get(page_no, [])
        check = next((c for c in pool if c.line.strip() == line.strip()), None)
        if check is None:
            q.flag("Could not check the answer line on the scanned page (e.g. answer taken from a table)")
            continue
        pool.remove(check)
        if not check.verified:
            q.flag(check.reason, check.evidence_png)
        elif check.letters != q.answer:
            q.flag(f"Answer differs from the check read ({', '.join(check.letters)})", check.evidence_png)
