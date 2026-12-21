import json
from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest

from mcqapp.importers import parse_with_ai, parse_with_rules

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sach_mau.txt"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


@pytest.mark.skipif(not Path(FONT).exists(), reason="cần font Unicode để tạo PDF tiếng Việt")
def test_two_column_pdf():
    lines = SAMPLE.read_text().splitlines()
    cut = next(i for i, ln in enumerate(lines) if ln.startswith("CHƯƠNG 2"))
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_font(fontname="F0", fontfile=FONT)
    for part, x in ((lines[:cut], 30), (lines[cut:], 310)):
        y = 40
        for ln in part:
            page.insert_text((x, y), ln[:48], fontname="F0", fontsize=7)
            y += 11.5
    r = parse_with_rules("book.pdf", doc.tobytes())
    assert len(r.questions) == 9 and all(q.has_answer for q in r.questions)


class FakeStream:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(self.payload))])


class FakeClient:
    """Giả lập client Anthropic: trả lần lượt các kết quả đã chuẩn bị, ghi lại tham số gửi đi."""

    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.calls.append(kwargs)
        return FakeStream(self.payloads.pop(0))


def test_ai_pipeline_merges_answer_key_across_chunks(monkeypatch):
    import mcqapp.importers.ai_parser as ai

    q = lambda n, stem: {"chapter": "Chương 1", "topic": "Tim", "number": n, "stem": stem,
                         "options": [{"label": "A", "text": "x"}, {"label": "B", "text": "y"}],
                         "answer": [], "explanation": "", "page": 1}
    payloads = [
        {"chapter_at_end": "Chương 1", "questions": [q(1, "Một?"), q(2, "Hai?")], "answer_entries": []},
        # đoạn sau chồng lấn 1 trang: câu 2 lặp lại, kèm bảng đáp án
        {"chapter_at_end": "Chương 1", "questions": [q(2, "Hai?")],
         "answer_entries": [{"chapter": "Chương 1", "number": 1, "answer": ["B"], "explanation": "vì B"},
                            {"chapter": "Chương 1", "number": 2, "answer": ["A"], "explanation": ""}]},
    ]
    fake = FakeClient(payloads)
    monkeypatch.setattr(ai, "PAGES_PER_CHUNK", 2)
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page()
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", lambda: fake)
    r = parse_with_ai("book.pdf", doc.tobytes(), model="claude-opus-5-5")
    assert [(x.number, x.answer, x.explanation) for x in r.questions] == [(1, ["B"], "vì B"), (2, ["A"], "")]
    call = fake.calls[1]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["messages"][0]["content"][0]["type"] == "document"
    assert 'Chương 1' in call["messages"][0]["content"][1]["text"]  # chương được chuyển tiếp sang đoạn sau
