from pathlib import Path

from mcqapp.importers import parse_json, parse_with_rules
from mcqapp.importers.merge import merge_answers
from mcqapp.importers.rule_parser import parse_text

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sach_mau.txt"


def parse(text):
    return merge_answers(parse_text(text))


def test_sample_book_all_questions_with_answers():
    r = parse_with_rules("sach_mau.txt", SAMPLE.read_bytes())
    assert len(r.questions) == 9
    assert all(q.has_answer for q in r.questions)
    assert [q.answer for q in r.questions] == [["A"], ["C"], ["A", "C"], ["A"], ["D"], ["B"], ["B"], ["C"], ["B"]]
    assert {q.chapter.split(":")[0] for q in r.questions} == {"Chương 1", "Chương 2", "Chương 3"}
    assert r.warnings == []


def test_inline_options_and_explanation_after_answer():
    r = parse("Câu 1. Hỏi gì?\nA. một   B. hai   C. ba   D. bốn\nĐáp án: C. Vì ba là đúng.\n")
    q = r.questions[0]
    assert [o.text for o in q.options] == ["một", "hai", "ba", "bốn"]
    assert q.answer == ["C"]
    assert q.explanation == "Vì ba là đúng."


def test_multiline_stem_and_options():
    r = parse("Câu 5: Dòng một của câu hỏi\ntiếp tục dòng hai?\nA. Phương án\ndài hai dòng\nB. Ngắn\nĐáp án: A\n")
    q = r.questions[0]
    assert q.stem == "Dòng một của câu hỏi tiếp tục dòng hai?"
    assert q.options[0].text == "Phương án dài hai dòng"


def test_answer_key_at_end_of_book_global_numbering():
    text = "1. Hỏi một?\nA. x\nB. y\n2. Hỏi hai?\nA. x\nB. y\n\nĐÁP ÁN\n1-B 2-A\n"
    r = parse(text)
    assert [q.answer for q in r.questions] == [["B"], ["A"]]


def test_numbered_list_inside_stem_is_not_a_new_question():
    text = "Câu 1. Cho các mệnh đề:\n1. Mệnh đề một\n2. Mệnh đề hai\nSố mệnh đề đúng là:\nA. 0\nB. 1\nC. 2\nĐáp án: C\n"
    r = parse(text)
    assert len(r.questions) == 1
    assert "Mệnh đề hai" in r.questions[0].stem


def test_key_sections_per_chapter_without_headings_in_key():
    text = (
        "Chương 1\nCâu 1. a?\nA. x\nB. y\nCâu 2. b?\nA. x\nB. y\nĐáp án\n1.A 2.B\n"
        "Chương 2\nCâu 1. c?\nA. x\nB. y\nCâu 2. d?\nA. x\nB. y\nĐáp án\n1.B 2.A\n"
    )
    r = parse(text)
    assert [q.answer for q in r.questions] == [["A"], ["B"], ["B"], ["A"]]


def test_two_row_answer_table():
    text = "Câu 1. a?\nA. x\nB. y\nCâu 2. b?\nA. x\nB. y\nCâu 3. c?\nA. x\nB. y\nBẢNG ĐÁP ÁN\n1 2 3\nB A B\n"
    r = parse(text)
    assert [q.answer for q in r.questions] == [["B"], ["A"], ["B"]]


def test_english_book_and_lowercase_options():
    text = "Question 1: What is 2+2?\na) 3\nb) 4\nc) 5\nAnswer: b\nExplanation: basic arithmetic.\n"
    q = parse(text).questions[0]
    assert q.answer == ["B"] and q.explanation == "basic arithmetic."


def test_starred_option_marks_answer_but_not_when_all_starred():
    r = parse("Câu 1. a?\n*A. x\nB. y\nCâu 2. b?\n*A. x\n*B. y\n")
    assert r.questions[0].answer == ["A"]
    assert r.questions[1].answer == []
    assert r.n_missing_answer == 1


def test_answer_on_next_line_after_label():
    r = parse("Câu 1. a?\nA. x\nB. y\nĐáp án:\nB\nCâu 2. b?\nA. x\nB. y\nĐáp án: A\n")
    assert [q.answer for q in r.questions] == [["B"], ["A"]]


def test_question_without_options_is_reported():
    r = parse("Câu 1. Câu tự luận không có phương án.\nCâu 2. b?\nA. x\nB. y\nĐáp án: A\n")
    assert len(r.questions) == 1
    assert any("không tìm thấy đủ phương án" in w for w in r.warnings)


def test_json_import_reference_dataset_format():
    data = b'[{"original_question_num": "3", "question": "Q?", "options": ["A. x", "B. y"], "answer": "B. y"}]'
    q = parse_json(data).questions[0]
    assert q.number == 3 and q.answer == ["B"] and q.options[1].text == "y"
