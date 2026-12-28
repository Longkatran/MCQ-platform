"""Định dạng kiểu sách luyện thi chứng chỉ (ISACA...) và lỗi OCR hay gặp. Nội dung câu hỏi là ví dụ tự viết."""
from mcqapp.importers.merge import merge_answers
from mcqapp.importers.readers import Page
from mcqapp.importers.rule_parser import parse_pages


def page(n, body, header="DOMAIN 1—PLANNING (30%)"):
    return Page(n, f"Logo junk {header}\n{body}\nExam Prep Manual 2nd Edition {n}\nAll Rights Reserved.")


def q(num_text, stem, answer_line, first_option="A. first option", why_b="B. Why B."):
    return (
        f"{num_text} {stem}\n{first_option}\nB. second option\nC. third option\nD. fourth option\n"
        f"{answer_line}\nJustification:\nA. Why A.\n{why_b}\nC. Why C.\nD. Why D.\n"
    )


PAGES = [
    page(1, "DOMAIN 1—PLANNING (30%)\n"
         + q("1.", "What is first?", "D is the correct answer.")
         + q("2.", "What is second?", "Ais the correct answer."), header="QUESTIONS BY DOMAIN"),
    page(2, q("3...", "What is third?", "B is the correct answer.")
         + q("1.", "What is fourth?", "C is the correct answer.", first_option="h A. first option", why_b="| B. Why B.")),
    page(3, q("5,", "What is fifth?", "€ is the correct answer.")
         + q("I6.", "What is sixth?", "Dis the correct answer.")),
    page(4, "DOMAIN 2—EXECUTION (70%)\n" + q("1.", "Domain two first?", "A is the correct answer."),
         header="DOMAIN 2—EXECUTION (70%)"),
    page(5, "SAMPLE EXAM\n1. What is first?\nA. first option\nB. second option\nC. third option\nD. fourth option",
         header="SAMPLE EXAM"),
]


def test_certification_book_format_with_ocr_noise():
    r = merge_answers(parse_pages(PAGES))
    got = [(x.chapter.split(":")[0], x.number, x.answer) for x in r.questions]
    assert got == [
        ("Domain 1", 1, ["D"]), ("Domain 1", 2, ["A"]), ("Domain 1", 3, ["B"]), ("Domain 1", 4, ["C"]),
        ("Domain 1", 5, ["C"]), ("Domain 1", 6, ["D"]), ("Domain 2", 1, ["A"]),
    ]
    assert r.questions[0].explanation.splitlines() == ["A. Why A.", "B. Why B.", "C. Why C.", "D. Why D."]
    assert r.questions[3].options[0].text == "first option"
    assert "Rights Reserved" not in " ".join(x.explanation for x in r.questions)
    assert "Logo junk" not in " ".join(x.explanation + x.stem for x in r.questions)
    assert any("repeated" in w for w in r.warnings)  # câu trong đề thi mẫu bị bỏ vì trùng
