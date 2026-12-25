"""Đọc nội dung chữ từ file sách (PDF, DOCX, TXT/MD)."""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".txt", ".md")


@dataclass
class Page:
    number: int  # bắt đầu từ 1
    text: str
    ocr: bool = False  # chữ của trang có được nhận dạng từ ảnh (OCR) không
    answer_checks: list = field(default_factory=list)  # verify.AnswerCheck của các dòng đáp án trên trang


def read_pages(
    filename: str,
    data: bytes,
    page_range: tuple[int, int] | None = None,
    ocr_lang: str | None = "eng+vie",
    on_progress=None,
) -> list[Page]:
    """Đọc chữ theo trang.

    page_range: (từ trang, đến trang), tính từ 1, chỉ áp dụng cho PDF.
    ocr_lang: ngôn ngữ Tesseract để nhận dạng chữ trên trang scan; None = không OCR.
    on_progress(i, n, label): báo tiến độ OCR.
    """
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return _read_pdf(data, page_range, ocr_lang, on_progress)
    if ext == ".docx":
        return [Page(1, _read_docx(data))]
    if ext in (".txt", ".md"):
        return [Page(1, _decode(data))]
    raise ValueError(f"Chưa hỗ trợ định dạng {ext}. Hãy dùng: {', '.join(SUPPORTED_EXTENSIONS)}")


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1258", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


MIN_TEXT_CHARS = 30  # trang có ít chữ hơn thế coi như trang scan
OCR_DPI = 300


def pdf_page_count(data: bytes) -> int:
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return doc.page_count


def _read_pdf(data: bytes, page_range, ocr_lang, on_progress) -> list[Page]:
    import pymupdf

    pages: list[Page] = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        first, last = page_range or (1, doc.page_count)
        first, last = max(1, first), min(doc.page_count, last)
        for no in range(first, last + 1):
            pages.append(Page(no, _page_text(doc[no - 1])))
        scanned = [p for p in pages if len(p.text.strip()) < MIN_TEXT_CHARS]
        if scanned and ocr_lang and ocr_available():
            _ocr_pages(doc, scanned, ocr_lang, on_progress)
    return pages


def ocr_available() -> bool:
    try:
        import pytesseract

        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def ocr_languages() -> list[str]:
    try:
        import pytesseract

        return [x for x in pytesseract.get_languages(config="") if x != "osd"]
    except Exception:
        return []


def _ocr_pages(doc, scanned: list[Page], lang: str, on_progress) -> None:
    """Nhận dạng chữ các trang scan bằng Tesseract.

    Ảnh trang được tạo theo từng lô nhỏ (đỡ tốn RAM), mỗi lô OCR song song nhiều trang.
    """
    import os
    from concurrent.futures import ThreadPoolExecutor

    import pymupdf
    import pytesseract
    from PIL import Image

    # Mỗi tiến trình Tesseract mặc định tự dùng nhiều luồng; khi chạy song song nhiều trang
    # thì giới hạn 1 luồng/tiến trình, nếu không các tiến trình tranh CPU và chậm đi rất nhiều.
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    available = set(ocr_languages())
    lang = "+".join(x for x in lang.split("+") if x in available) or "eng"
    workers = max(1, min(8, os.cpu_count() or 1))

    from .verify import ocr_page

    def work(item):
        page, png = item
        page.text, page.answer_checks = ocr_page(Image.open(io.BytesIO(png)), lang)
        page.ocr = True

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i in range(0, len(scanned), workers * 2):
            batch = scanned[i : i + workers * 2]
            items = [
                (p, doc[p.number - 1].get_pixmap(dpi=OCR_DPI, colorspace=pymupdf.csGRAY).tobytes("png"))
                for p in batch
            ]
            list(pool.map(work, items))
            done += len(batch)
            if on_progress:
                on_progress(done, len(scanned), f"trang {batch[-1].number}")


def _page_text(page) -> str:
    """Lấy chữ của trang theo từng khối, xử lý được sách 2 cột.

    Khối nằm hẳn ở nửa trái được đọc trước nửa phải; khối trải rộng cả trang (tiêu đề) giữ vị trí theo chiều dọc.
    """
    width = page.rect.width
    blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
    left = [b for b in blocks if b[2] <= width * 0.55]
    right = [b for b in blocks if b[0] >= width * 0.45]
    total = sum(len(b[4]) for b in blocks) or 1
    # Cần cả hai cột đều nhiều chữ, tránh nhầm các phương án xếp ngang ("A. ...   C. ...") với cột thứ hai
    two_columns = (
        len(left) >= 3 and len(right) >= 3
        and sum(len(b[4]) for b in left) / total > 0.25
        and sum(len(b[4]) for b in right) / total > 0.25
    )
    if not two_columns:
        return "\n".join(b[4] for b in sorted(blocks, key=lambda b: (round(b[1]), b[0])))

    def column(b):
        if b[2] <= width * 0.55:
            return 0
        if b[0] >= width * 0.45:
            return 1
        return -1  # khối trải rộng

    out, cur_band = [], []
    # Chia trang thành các dải ngăn cách bởi khối trải rộng; trong mỗi dải đọc cột trái rồi cột phải
    for b in sorted(blocks, key=lambda b: b[1]):
        if column(b) == -1:
            out += [x[4] for x in sorted(cur_band, key=lambda x: (column(x), x[1]))]
            out.append(b[4])
            cur_band = []
        else:
            cur_band.append(b)
    out += [x[4] for x in sorted(cur_band, key=lambda x: (column(x), x[1]))]
    return "\n".join(out)


def pdf_text_ratio(pages: list[Page]) -> float:
    """Tỉ lệ trang có chữ. Thấp => PDF scan, nên dùng chế độ AI."""
    if not pages:
        return 0.0
    return sum(1 for p in pages if len(p.text.strip()) > 50) / len(pages)


def _read_docx(data: bytes) -> str:
    import docx

    document = docx.Document(io.BytesIO(data))
    lines: list[str] = []
    # Duyệt theo đúng thứ tự trong tài liệu: đoạn văn và bảng xen kẽ
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            lines.append(_docx_paragraph_text(child, document))
        elif tag == "tbl":
            from docx.table import Table

            table = Table(child, document)
            for row in table.rows:
                cells = []
                for cell in row.cells:
                    t = cell.text.strip()
                    if t and (not cells or cells[-1] != t):
                        cells.append(t)
                lines.append("   ".join(cells))
    return "\n".join(lines)


def _docx_paragraph_text(p_element, document) -> str:
    from docx.text.paragraph import Paragraph

    para = Paragraph(p_element, document)
    text = para.text
    # Một số sách đánh dấu đáp án đúng bằng chữ in đậm/gạch chân: giữ dấu * trước phương án đó
    runs = [r for r in para.runs if r.text.strip()]
    if runs and all((r.bold or r.underline) for r in runs) and _looks_like_option(text):
        text = "*" + text.lstrip()
    return text


def _looks_like_option(text: str) -> bool:
    from .rule_parser import OPTION_RE

    return bool(OPTION_RE.match(text))
