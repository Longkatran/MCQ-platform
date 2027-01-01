"""Đọc nội dung chữ từ file sách (PDF, DOCX, TXT/MD)."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path

SUPPORTED_EXTENSIONS = (".pdf", ".epub", ".docx", ".txt", ".md")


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
    list_numbers: bool = True,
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
    if ext == ".epub":
        return _read_epub(data, list_numbers)
    if ext in (".txt", ".md"):
        return [Page(1, _decode(data))]
    raise ValueError(f"{ext} files are not supported. Use: {', '.join(SUPPORTED_EXTENSIONS)}")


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
                on_progress(done, len(scanned), f"page {batch[-1].number}")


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


# ---------------- EPUB ----------------

_EPUB_BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "blockquote",
               "dt", "dd", "table", "ol", "ul", "pre", "figcaption", "header", "footer"}
_EPUB_BOLD = {"b", "strong", "u"}
_EPUB_SKIP = {"script", "style", "head", "title", "nav"}  # <nav>: mục lục


def _read_epub(data: bytes, list_numbers: bool = True) -> list[Page]:
    """Đọc EPUB theo thứ tự đọc của sách (spine). Mỗi tệp chương = một "trang"."""
    import posixpath
    import zipfile
    from xml.etree import ElementTree as ET

    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValueError("This EPUB file is damaged or not a real EPUB.") from e
    names = set(z.namelist())
    if "META-INF/container.xml" not in names:
        raise ValueError("This EPUB file has no table of contents (META-INF/container.xml).")
    ns = {"c": "urn:oasis:names:tc:opendocument:xmlns:container", "o": "http://www.idpf.org/2007/opf"}
    opf_path = ET.fromstring(z.read("META-INF/container.xml")).find(".//c:rootfile", ns).get("full-path")
    opf = ET.fromstring(z.read(opf_path))
    base = posixpath.dirname(opf_path)
    manifest = {it.get("id"): it for it in opf.iterfind(".//o:manifest/o:item", ns)}
    if any(it.get("properties", "").find("encryption") >= 0 for it in manifest.values()) or \
            "META-INF/encryption.xml" in names and b"EncryptedData" in z.read("META-INF/encryption.xml"):
        raise ValueError("This EPUB is DRM-protected (encrypted), so its text can't be read. "
                         "Use a DRM-free copy or a PDF of the book.")
    pages = []
    for ref in opf.iterfind(".//o:spine/o:itemref", ns):
        item = manifest.get(ref.get("idref"))
        if item is None or "html" not in (item.get("media-type") or ""):
            continue
        if "nav" in (item.get("properties") or "").split():
            continue  # trang mục lục chuẩn của EPUB 3
        path = posixpath.normpath(posixpath.join(base, item.get("href").split("#")[0]))
        if path not in names:
            continue
        text, link_share = _epub_html_to_text(_decode(z.read(path)), with_link_share=True, list_numbers=list_numbers)
        if link_share > 0.5:
            continue  # phần lớn chữ là đường link: trang mục lục, danh mục hình/bảng...
        if text.strip():
            pages.append(Page(len(pages) + 1, text))
    if not pages:
        raise ValueError("No text found in this EPUB.")
    return pages


_HAS_LABEL = re.compile(r"^\(?([0-9]{1,4}|[A-Ha-h])[.):]\s")


def _ol_kind(attrs: dict, nested: bool) -> str:
    """Kiểu đánh số của <ol>: theo type=, theo class/style (upper-alpha...), nếu không thì
    danh sách lồng trong danh sách số được coi là phương án A, B, C."""
    t = attrs.get("type")
    if t in ("1", "A", "a", "I", "i"):
        return {"a": "A", "I": "1", "i": "1"}.get(t, t)
    hint = f"{attrs.get('class', '')} {attrs.get('style', '')}".lower()
    if "alpha" in hint or "latin" in hint or "letter" in hint:
        return "A"
    if "decimal" in hint or "number" in hint:
        return "1"
    return "A" if nested else "1"


def _ol_label(kind: str, n: int) -> str:
    return f"{chr(ord('A') + n - 1)}." if kind == "A" and 1 <= n <= 26 else f"{n}."


def _epub_html_to_text(html: str, with_link_share: bool = False, list_numbers: bool = True):
    """HTML của một chương → các dòng chữ: mỗi đoạn/khối một dòng; phương án in đậm cả dòng → thêm dấu *."""
    from html.parser import HTMLParser

    lines: list[str] = []

    class P(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.buf: list[tuple[str, bool]] = []  # (chữ, đang in đậm?)
            self.bold = 0
            self.skip = 0
            # Danh sách <ol>: nhiều EPUB (Wiley/Sybex...) không ghi số "1." hay "A." trong chữ mà để
            # trình duyệt tự đánh. Ta đánh lại: [kiểu "1"/"A"/"a"/"i", số hiện tại]
            self.lists: list[list] = []
            self.pending = ""  # nhãn cần gắn vào đầu dòng kế tiếp
            self.link = 0
            self.n_link = self.n_all = 0  # số ký tự trong đường link / tổng số ký tự

        def flush(self):
            text = " ".join("".join(t for t, _ in self.buf).split())
            if text and self.pending:
                m = _HAS_LABEL.match(text)
                if not m:
                    text = f"{self.pending} {text}"
                elif self.pending[0].isdigit() and not m.group(1).isdigit():
                    # chữ đã có "B. ..." trong danh sách số: là phương án (A, B, C theo thứ tự) hay đáp án ở
                    # phụ lục ("1. B. giải thích", chữ cái lộn xộn)? Quyết định khi danh sách kết thúc.
                    self.lists[-1][2].append((len(lines), self.pending, m.group(1).upper()))
                self.pending = ""
            if text:
                visible = [b for t, b in self.buf if t.strip()]
                if visible and all(visible) and _looks_like_option(text):
                    text = "*" + text
                lines.append(text)
            self.buf = []

        def handle_starttag(self, tag, attrs):
            if tag == "ol":
                self.flush()
                a = dict(attrs)
                kind = _ol_kind(a, nested=any(l[0] == "1" for l in self.lists))
                start = int(a["start"]) if (a.get("start") or "").isdigit() else 1
                self.lists.append([kind, start - 1, []])
            elif tag == "ul":
                self.flush()
                self.lists.append([None, 0, []])
            elif tag == "li":
                self.flush()
                if self.lists and self.lists[-1][0]:
                    v = dict(attrs).get("value") or ""
                    # <li value="47">: số đánh lại giữa chừng (vd sau đoạn tình huống "For questions 47–49...")
                    self.lists[-1][1] = int(v) if v.isdigit() else self.lists[-1][1] + 1
                    if list_numbers:  # tắt được: sách đã ghi sẵn số trong chữ mà danh sách lại đánh số khác
                        self.pending = _ol_label(*self.lists[-1][:2])
            if tag in _EPUB_SKIP:
                self.skip += 1
            elif tag in _EPUB_BLOCK or tag == "br":
                self.flush()
            elif tag in _EPUB_BOLD:
                self.bold += 1
            elif tag == "a" and dict(attrs).get("href"):
                self.link += 1
            elif tag in ("td", "th"):
                self.buf.append(("   ", bool(self.bold)))

        def handle_startendtag(self, tag, attrs):
            if tag == "br":
                self.flush()

        def handle_endtag(self, tag):
            if tag in ("ol", "ul"):
                self.flush()
                if self.lists:
                    mixed = self.lists.pop()[2]
                    letters = [lt for _, _, lt in mixed]
                    before = lines[mixed[0][0] - 1].rstrip() if mixed and mixed[0][0] > 0 else ""
                    # là phương án: A, B, C… liên tiếp và (≥3 mục, hoặc ngay sau một câu hỏi "...?" / "...:")
                    options = letters == [chr(ord("A") + k) for k in range(len(letters))] and (
                        len(letters) >= 3 or before.endswith(("?", ":")))
                    if letters and not options:
                        for idx, label, _ in mixed:  # không phải A, B, C… liên tiếp → là đáp án: gắn số câu
                            lines[idx] = f"{label} {lines[idx]}"
                return
            if tag in _EPUB_SKIP:
                self.skip = max(0, self.skip - 1)
            elif tag in _EPUB_BLOCK:
                self.flush()
            elif tag in _EPUB_BOLD:
                self.bold = max(0, self.bold - 1)
            elif tag == "a":
                self.link = max(0, self.link - 1)

        def handle_data(self, d):
            if not self.skip:
                self.buf.append((d, bool(self.bold)))
                k = len(d.strip())
                self.n_all += k
                if self.link:
                    self.n_link += k

    p = P()
    p.feed(html)
    p.close()
    p.flush()
    text = "\n".join(lines)
    return (text, p.n_link / max(p.n_all, 1)) if with_link_share else text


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
