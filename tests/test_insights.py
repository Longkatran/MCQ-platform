"""Study notes: grounded in the book's answer, cached per question and language."""
import json
from types import SimpleNamespace

import pytest

from mcqapp import db, insights
from mcqapp.models import Option, ParsedQuestion

NOTES = {
    "core_concept": "Business impact drives compliance priorities.",
    "why_correct": "A compliance BIA links requirements to business objectives.",
    "why_others_wrong": [{"label": "A", "reason": "Only finds gaps."}, {"label": "D", "reason": "model argues"}],
    "exam_trap": "MOST effective = covers impact, not just gaps.",
    "memory_hook": "Gaps tell you what's missing; BIA tells you what it costs.",
    "apply_at_work": "Before a new regulation lands, run a compliance BIA with process owners.",
    "rule_of_thumb": "When the question says 'impact on business objectives', look for BIA.",
}


class FakeClient:
    def __init__(self, stop_reason="end_turn", payload=NOTES, fail_ids=()):
        self.calls, self.stop_reason, self.payload, self.fail_ids = [], stop_reason, payload, set(fail_ids)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        if any(f"<question>Q{i}?" in kw["messages"][0]["content"] for i in self.fail_ids):
            raise RuntimeError("overloaded")
        return SimpleNamespace(stop_reason=self.stop_reason,
                               content=[SimpleNamespace(type="text", text=json.dumps(self.payload))])


Q = {"id": 1, "chapter": "Domain 1", "stem": "What is the MOST effective method?",
     "options": [{"label": x, "text": f"opt {x}"} for x in "ABCD"], "answer": ["D"],
     "explanation": "D. A compliance-oriented BIA assesses effect on objectives."}


def test_request_is_grounded_in_book_answer_and_language():
    fake = FakeClient()
    notes = insights.generate(fake, Q, "vi")
    sent = fake.calls[0]
    prompt = sent["messages"][0]["content"]
    assert "<correct_answer>D</correct_answer>" in prompt and "compliance-oriented BIA" in prompt
    assert "Vietnamese" in prompt
    assert sent["model"] == "claude-opus-5-6" and sent["fallbacks"] == "default"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert "Never contradict" in sent["system"]
    # an explanation 'against' the book's correct option is dropped
    assert [w["label"] for w in notes["why_others_wrong"]] == ["A"]


def test_refusal_and_cutoff_raise():
    with pytest.raises(insights.InsightError):
        insights.generate(FakeClient(stop_reason="refusal"), Q)
    with pytest.raises(insights.InsightError):
        insights.generate(FakeClient(stop_reason="max_tokens"), Q)


def test_bulk_generation_survives_failures():
    qs = [dict(Q, id=i, stem=f"Q{i}?") for i in range(1, 6)]
    out = list(insights.generate_many(FakeClient(fail_ids={3}), qs, "en", workers=2))
    assert len(out) == 5
    assert {qid for qid, notes, err in out if err} == {3}


def test_notes_are_cached_per_question_and_language():
    conn = db.connect(":memory:")
    qs = [ParsedQuestion(chapter="C", number=i, stem=f"q{i}?", options=[Option("A", "x"), Option("B", "y")],
                         answer=["A"]) for i in (1, 2)]
    qs.append(ParsedQuestion(chapter="C", number=3, stem="q3?", options=[Option("A", "x"), Option("B", "y")],
                             answer=["A"], needs_review=True))
    db.add_book(conn, "b", "b.txt", "rules", qs)
    ids = [q["id"] for q in db.find_questions(conn)]
    assert len(db.questions_without_insight(conn, "en")) == 2  # unverified answers get no notes
    db.save_insight(conn, ids[0], "en", NOTES, "m")
    assert db.get_insight(conn, ids[0], "en")["memory_hook"] == NOTES["memory_hook"]
    assert db.get_insight(conn, ids[0], "vi") is None
    assert [q["id"] for q in db.questions_without_insight(conn, "en")] == [ids[1]]
    db.delete_insight(conn, ids[0], "en")
    assert db.get_insight(conn, ids[0], "en") is None


def test_cost_estimate():
    assert 8 < insights.estimate_cost(600) < 16
