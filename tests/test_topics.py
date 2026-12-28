import json
from types import SimpleNamespace

from mcqapp import db, topics
from mcqapp.models import Option, ParsedQuestion


class FakeClient:
    """Đề xuất 2 chủ đề; gán câu có số chẵn → A, lẻ → B; lần đầu cố tình bỏ sót 1 câu."""

    def __init__(self):
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        schema = kw["output_config"]["format"]["schema"]
        if "topics" in schema["properties"]:
            out = {"topics": [{"name": "Risk appetite", "description": "a"}, {"name": "Control ownership", "description": "b"},
                              {"name": "risk appetite", "description": "duplicate"}]}
        else:
            enum = schema["properties"]["assignments"]["items"]["properties"]["topic"]["enum"]
            ids = [int(x) for x in __import__("re").findall(r'<q id="(\d+)">', kw["messages"][0]["content"])]
            first = len(self.calls) == 2
            out = {"assignments": [{"id": i, "topic": enum[i % 2]} for i in ids[(1 if first else 0):]]}
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(out))])


def test_organise_assigns_every_question_within_proposed_topics():
    conn = db.connect(":memory:")
    qs = [ParsedQuestion(chapter="Domain 1", number=i, stem=f"q{i}?", options=[Option("A", "x"), Option("B", "y")],
                         answer=["A"]) for i in range(1, 8)]
    db.add_book(conn, "B", "b.pdf", "rules", qs)
    pool = db.find_questions(conn)
    fake = FakeClient()
    results = list(topics.organise(fake, pool))
    (chapter, mapping), = results
    assert chapter == "Domain 1" and set(mapping) == {q["id"] for q in pool}  # câu bị sót được gán lại
    assert set(mapping.values()) == {"Risk appetite", "Control ownership"}  # bỏ chủ đề trùng tên
    enum = fake.calls[1]["output_config"]["format"]["schema"]["properties"]["assignments"]["items"]["properties"]["topic"]["enum"]
    assert enum == ["Risk appetite", "Control ownership"]
    db.set_topics(conn, mapping)
    assert db.topics(conn) == ["Control ownership", "Risk appetite"] or set(db.topics(conn)) == set(mapping.values())
    assert len(db.find_questions(conn, topics=["Risk appetite"])) == sum(1 for t in mapping.values() if t == "Risk appetite")
    db.rename_topic(conn, "Risk appetite", "Appetite & tolerance")
    assert "Appetite & tolerance" in db.topics(conn)
    ids = db.pick_questions(conn, "weak", 3, weak_topics=["Control ownership"], seed=0)
    assert all(db.get_question(conn, i)["topic"] == "Control ownership" for i in ids)
