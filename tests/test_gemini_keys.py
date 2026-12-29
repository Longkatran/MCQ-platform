import io
import json
import urllib.error

import pytest

from mcqapp import db, gemini, insights

Q = {"id": 1, "chapter": "C1", "stem": "Who owns risk?", "answer": ["B"], "explanation": "The business owns it.",
     "options": [{"label": "A", "text": "IT"}, {"label": "B", "text": "Business"}, {"label": "C", "text": "Audit"}]}
NOTES = {"core_concept": "c", "why_correct": "w", "exam_trap": "t", "memory_hook": "m", "apply_at_work": "a",
         "rule_of_thumb": "r", "why_others_wrong": [{"label": "A", "reason": "x"}, {"label": "B", "reason": "!"}]}


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_gemini_notes_request_and_answer(monkeypatch):
    sent = {}

    def fake_urlopen(req, timeout):
        sent["url"], sent["key"] = req.full_url, req.headers["X-goog-api-key"]
        sent["body"] = json.loads(req.data)
        return FakeResp(json.dumps({"candidates": [{"finishReason": "STOP",
                                                    "content": {"parts": [{"text": json.dumps(NOTES)}]}}]}).encode())

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)
    notes = insights.generate(gemini.GeminiClient("AIzaTEST", "gemini-2.5-flash"), Q, "vi")
    assert sent["url"].endswith("/models/gemini-2.5-flash:generateContent") and sent["key"] == "AIzaTEST"
    cfg = sent["body"]["generationConfig"]
    assert cfg["responseMimeType"] == "application/json"
    assert "additionalProperties" not in json.dumps(cfg["responseSchema"])  # Gemini không nhận khóa này
    assert "Vietnamese" in sent["body"]["contents"][0]["parts"][0]["text"]
    assert [w["label"] for w in notes["why_others_wrong"]] == ["A"]  # không cãi đáp án của sách


@pytest.mark.parametrize("code,body,expect", [
    (429, {"error": {"message": "quota"}}, "free limit"),
    (400, {"error": {"message": "API key not valid. Please pass a valid API key."}}, "did not accept"),
    (404, {"error": {"message": "not found"}}, "not found"),
])
def test_gemini_errors_are_friendly(monkeypatch, code, body, expect):
    def fake_urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, code, "err", {}, io.BytesIO(json.dumps(body).encode()))

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(insights.InsightError, match=expect):
        insights.generate(gemini.GeminiClient("k" * 30), Q)


def test_cut_off_or_blocked_answers(monkeypatch):
    for reason, expect in (("MAX_TOKENS", "cut off"), ("SAFETY", "declined")):
        monkeypatch.setattr(gemini.urllib.request, "urlopen", lambda req, timeout, r=reason: FakeResp(
            json.dumps({"candidates": [{"finishReason": r, "content": {"parts": [{"text": "{"}]}}]}).encode()))
        with pytest.raises(insights.InsightError, match=expect):
            insights.generate(gemini.GeminiClient("k" * 30), Q)


def test_key_lookup_prefers_secrets_then_settings(monkeypatch):
    from mcqapp.ui import ai_keys

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(ai_keys, "_secret", lambda name: __import__("os").environ.get(name))
    conn = db.connect(":memory:")
    assert ai_keys.notes_provider(conn) is None
    db.set_setting(conn, "gemini_api_key", "AIza-saved-in-app-1234567")
    assert ai_keys.key_source(conn, "gemini") == ("AIza-saved-in-app-1234567", "settings")
    assert ai_keys.notes_provider(conn) == "gemini"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-secrets-123456")
    db.set_setting(conn, "ai_provider", "claude")
    assert ai_keys.notes_provider(conn) == "claude"
    assert ai_keys.key_source(conn, "claude")[1] == "secrets"
    db.set_setting(conn, "gemini_api_key", "")  # xoá khoá Gemini
    db.set_setting(conn, "ai_provider", "gemini")
    assert ai_keys.notes_provider(conn) == "claude"  # chọn Gemini nhưng không còn khoá → dùng Claude
    assert ai_keys.mask("AIzaSyABCDEFGHIJKLMNOP1234") == "AIzaSyA…1234"
