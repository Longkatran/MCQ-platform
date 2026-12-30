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


def make_practice_tests_epub() -> bytes:
    """Giống "CISSP Official Practice Tests": mục lục, "Chapter 9 / Practice Test 1" hai dòng, phụ lục đáp án."""
    toc = """<html><body><nav epub:type="toc"><ol><li><a href="c01.xhtml">Chapter 1 Security</a></li>
<li><a href="c09.xhtml">Chapter 9 Practice Test 1</a></li></ol></nav></body></html>"""
    toc_page = """<html><body><h1>Contents</h1><ol><li><a href="intro.xhtml">Introduction</a>
<ol><li><a href="#a">CISSP Certification</a></li><li><a href="#b">Taking the Exam</a></li><li><a href="#c">Tips</a></li></ol></li>
<li><a href="ap.xhtml">Appendix: Answers to Review Questions</a><ol><li><a href="#x">Chapter 1: Security</a></li>
<li><a href="#y">Chapter 9: Practice Test 1</a></li><li><a href="#z">Index</a></li></ol></li></ol></body></html>"""
    def chapter(num, title, qs):
        items = "".join(f"<li><p>{q}?</p><ol class='upper-alpha'><li>Opt one</li><li>Opt two</li><li>Opt three</li>"
                        f"<li>Opt four</li></ol></li>" for q in qs)
        return (f"<html><body><h1><span>Chapter {num}</span><br/><span>{title}</span></h1>"
                f"<ol class='decimal'>{items}</ol></body></html>")
    appendix = """<html><body><h1>Appendix Answers to Review Questions</h1>
<h2>Chapter 1: Security and Risk Management (Domain 1)</h2><ol class="decimal">
<li><p>C. Because one.</p></li><li><p>A. Because two.</p><p>More detail.</p></li><li><p>D. Three.</p></li></ol>
<h2>Chapter 9: Practice Test 1</h2><ol class="decimal"><li><p>B. Test one.</p></li><li><p>B. Test two.</p></li>
<li><p>A. Test three.</p></li></ol></body></html>"""
    files = {"nav.xhtml": toc, "toc.xhtml": toc_page,
             "c01.xhtml": chapter(1, "Security and Risk Management (Domain 1)", ["Q one", "Q two", "Q three"]),
             "c09.xhtml": chapter(9, "Practice Test 1", ["T one", "T two", "T three"]), "ap.xhtml": appendix}
    manifest = "".join(f'<item id="i{k}" href="{n}" media-type="application/xhtml+xml"'
                       f'{" properties=\"nav\"" if n == "nav.xhtml" else ""}/>' for k, n in enumerate(files))
    spine = "".join(f'<itemref idref="i{k}"/>' for k in range(len(files)))
    opf = (f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
           f"<manifest>{manifest}</manifest><spine>{spine}</spine></package>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", opf)
        for n, html in files.items():
            z.writestr(f"OEBPS/{n}", html)
    return buf.getvalue()


def test_practice_tests_book_skips_contents_and_matches_every_answer():
    res = parse_with_rules("book.epub", make_practice_tests_epub())
    got = {(q.chapter.split(":")[0], q.number): q.answer for q in res.questions}
    assert got == {("Chapter 1", 1): ["C"], ("Chapter 1", 2): ["A"], ("Chapter 1", 3): ["D"],
                   ("Chapter 9", 1): ["B"], ("Chapter 9", 2): ["B"], ("Chapter 9", 3): ["A"]}
    assert not any("Introduction" in q.stem or "Appendix" in q.stem for q in res.questions)
    assert any(q.chapter == "Chapter 9: Practice Test 1" for q in res.questions)


def test_li_value_renumbering_and_matching_answers_in_key():
    """Như sách CISSP Practice Tests: <li value="3"> sau đoạn tình huống; đáp án nối cặp (dòng "A. …") giữa phụ lục."""
    ch = """<html><body><h1><span>Chapter 1</span><br/><span>Risk</span></h1><ol class="c">
<li>First?<ol class="upper-alpha"><li>a1</li><li>a2</li><li>a3</li></ol></li>
<li>Second?<ol class="upper-alpha"><li>b1</li><li>b2</li><li>b3</li></ol></li></ol>
<p>For questions 3–4, please refer to the following scenario:</p><p>Some company...</p>
<ol class="c"><li value="3">Third?<ol class="upper-alpha"><li>c1</li><li>c2</li><li>c3</li></ol></li>
<li>Match the numbered items with the letters:<ol class="upper-alpha"><li>x</li><li>y</li></ol></li>
<li>Fifth?<ol class="upper-alpha"><li>e1</li><li>e2</li><li>e3</li></ol></li></ol></body></html>"""
    ap = """<html><body><h1><span>Appendix</span><br/><span>Answers to Review Questions</span></h1>
<h2>Chapter 1: Risk</h2><ol class="c"><li>B.  Because.</li><li>C.  Because two.</li><li>A.  Three.</li>
<li><ol class="upper-alpha"><li>B</li><li>A</li></ol></li><li>C.  Five.</li></ol></body></html>"""
    opf = """<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0"><manifest>
<item id="c" href="c01.xhtml" media-type="application/xhtml+xml"/><item id="a" href="b01.xhtml" media-type="application/xhtml+xml"/>
</manifest><spine><itemref idref="c"/><itemref idref="a"/></spine></package>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/c01.xhtml", ch)
        z.writestr("OEBPS/b01.xhtml", ap)
    res = parse_with_rules("book.epub", buf.getvalue())
    got = {q.number: q.answer for q in res.questions}
    assert got == {1: ["B"], 2: ["C"], 3: ["A"], 4: [], 5: ["C"]}  # câu nối cặp (4) không có đáp án đơn
