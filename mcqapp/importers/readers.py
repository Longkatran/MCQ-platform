"""Đọc nội dung chữ từ file sách (PDF, DOCX, TXT/MD)."""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".txt", ".md")


@dataclass
class Page:
    number: int  # bắt đầu từ 1
    text: str


def read_pages(filename: str, data: bytes) -> list[Page]:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return _read_pdf(data)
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


def _read_pdf(data: bytes) -> list[Page]:
    import pymupdf

    pages = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for i, page in enumerate(doc, start=1):
            pages.append(Page(i, _page_text(page)))
    return pages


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
