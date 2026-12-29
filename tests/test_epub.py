import io
import zipfile

import pytest

from mcqapp.importers import parse_with_rules
from mcqapp.importers.readers import read_pages

CONTAINER = """<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""

OPF = """<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">
<manifest>
 <item id="c2" href="text/ch2.xhtml" media-type="application/xhtml+xml"/>
 <item id="c1" href="text/ch1.xhtml" media-type="application/xhtml+xml"/>
 <item id="css" href="style.css" media-type="text/css"/>
</manifest>
<spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>"""

CH1 = """<html><head><title>x</title><style>p{color:red}</style></head><body>
<h1>Chapter 1: Governance</h1>
<p>1. Which of the following is MOST important when defining risk strategy?</p>
<p>A. Risk assessment criteria</p><p><b>B. Business objectives</b></p><p>C. IT complexity</p><p>D. DR plan</p>
<p>Explanation: Strategy follows <i>business</i> objectives.</p>
<p>2. Who owns the risk?</p>
<p>A. The board</p><p>B. Internal audit</p><p><strong>C. The business unit</strong></p><p>D. IT</p>
</body></html>"""

CH2 = """<html><body><h1>Chapter 2: Assessment</h1>
<p>1. Statistical derivation of likelihood is BEST described as:</p>
<ol><li>A. quantitative analysis</li><li>B. scenario analysis</li><li>C. qualitative analysis</li></ol>
<h2>Answers</h2><p>1. A</p></body></html>"""


def make_epub(drm=False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        if drm:
            z.writestr("META-INF/encryption.xml", "<encryption><EncryptedData/></encryption>")
        z.writestr("OEBPS/content.opf", OPF)
        z.writestr("OEBPS/text/ch1.xhtml", CH1)
        z.writestr("OEBPS/text/ch2.xhtml", CH2)
        z.writestr("OEBPS/style.css", "p{}")
    return buf.getvalue()


def test_epub_reads_chapters_in_spine_order():
    pages = read_pages("book.epub", make_epub())
    assert [p.number for p in pages] == [1, 2]
    assert pages[0].text.startswith("Chapter 1: Governance")  # ch1 trước dù manifest liệt kê ch2 trước
    assert "color:red" not in pages[0].text and "\nx\n" not in pages[0].text  # bỏ <style>, <title>
    assert "*B. Business objectives" in pages[0].text  # phương án in đậm = đáp án


def test_epub_questions_answers_and_key():
    res = parse_with_rules("book.epub", make_epub())
    qs = {(q.chapter, q.number): q for q in res.questions}
    assert len(qs) == 3
    q1 = qs[("Chapter 1: Governance", 1)]
    assert q1.answer == ["B"] and "business objectives" in q1.explanation
    assert qs[("Chapter 1: Governance", 2)].answer == ["C"]
    q3 = qs[("Chapter 2: Assessment", 1)]
    assert [o.label for o in q3.options] == ["A", "B", "C"] and q3.answer == ["A"]


def test_drm_epub_gives_a_clear_message():
    with pytest.raises(ValueError, match="DRM"):
        read_pages("book.epub", make_epub(drm=True))


def test_not_an_epub():
    with pytest.raises(ValueError, match="damaged"):
        read_pages("book.epub", b"not a zip")



def _wiley_chapter(n, title):
    return f"""<html><body><section><h1><span>Chapter {n}</span> <span>{title}</span></h1>
<p>Some reading text about {title}.</p>
<section><h2>Review Questions</h2><ol class="decimal">
<li><p>Which of the following is the <i>primary</i> goal of {title}?</p>
<ol class="upper-alpha"><li>Confidentiality</li><li>Integrity</li><li>Availability</li><li>All of the above</li></ol></li>
<li><p>Who is accountable for data?</p>
<ol class="upper-alpha"><li>Custodian</li><li>Owner</li><li>User</li><li>Auditor</li></ol></li>
</ol></section></section></body></html>"""


WILEY_APPENDIX = """<html><body><h1>Appendix Answers to Review Questions</h1>
<section><h2>Chapter 1: Security Principles</h2><ol class="decimal">
<li><p><b>D.</b> All three are goals of security.</p></li><li><p>B. The owner is accountable.</p></li></ol></section>
<section><h2>Chapter 2: Access Control</h2><ol class="decimal">
<li><p>A. Confidentiality comes first here.</p></li><li><p>B. Owner again.</p></li></ol></section></body></html>"""


def make_wiley_epub() -> bytes:
    opf = """<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0"><manifest>
<item id="c1" href="c01.xhtml" media-type="application/xhtml+xml"/>
<item id="c2" href="c02.xhtml" media-type="application/xhtml+xml"/>
<item id="ap" href="bapp01.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="c1"/><itemref idref="c2"/><itemref idref="ap"/></spine></package>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/c01.xhtml", _wiley_chapter(1, "Security Principles"))
        z.writestr("OEBPS/c02.xhtml", _wiley_chapter(2, "Access Control"))
        z.writestr("OEBPS/bapp01.xhtml", WILEY_APPENDIX)
    return buf.getvalue()


def test_wiley_style_epub_with_auto_numbered_lists_and_answer_appendix():
    """Sybex/Wiley (sách ISC2...): số câu và chữ A–D do <ol> tự đánh, đáp án ở phụ lục cuối sách."""
    res = parse_with_rules("book.epub", make_wiley_epub())
    got = {(q.chapter, q.number): (q.answer, [o.label for o in q.options]) for q in res.questions}
    assert got == {
        ("Chapter 1: Security Principles", 1): (["D"], ["A", "B", "C", "D"]),
        ("Chapter 1: Security Principles", 2): (["B"], ["A", "B", "C", "D"]),
        ("Chapter 2: Access Control", 1): (["A"], ["A", "B", "C", "D"]),
        ("Chapter 2: Access Control", 2): (["B"], ["A", "B", "C", "D"]),
    }
    assert "owner is accountable" in res.questions[1].explanation
