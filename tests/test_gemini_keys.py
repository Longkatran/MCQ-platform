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


def test_openai_compatible_providers(monkeypatch):
    from mcqapp import openai_compat
    from mcqapp.ui import ai_keys

    calls = []

    def fake_urlopen(req, timeout):
        calls.append((req.full_url, req.headers.get("Authorization"), json.loads(req.data) if req.data else None))
        if req.full_url.endswith("/models"):
            return FakeResp(json.dumps({"data": [{"id": "llama-b"}, {"id": "llama-a"}]}).encode())
        if calls[-1][2].get("response_format") and "groq" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(b'{"error":{"message":"no"}}'))
        text = "```json\n" + json.dumps(NOTES) + "\n```"
        return FakeResp(json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": text}}]}).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ai_keys, "_secret", lambda name: None)
    conn = db.connect(":memory:")
    db.set_setting(conn, "groq_api_key", "gsk_" + "x" * 30)
    assert ai_keys.notes_provider(conn) == "groq"
    assert ai_keys.list_models(conn, "groq") == ["llama-a", "llama-b"]
    client, model, p = ai_keys.notes_client(conn)
    notes = insights.generate(client, Q)
    assert notes["core_concept"] == "c" and [w["label"] for w in notes["why_others_wrong"]] == ["A"]
    url, auth, body = calls[-1]
    assert url == "https://api.groq.com/openai/v1/chat/completions" and auth == "Bearer gsk_" + "x" * 30
    assert "response_format" not in body  # nhà cung cấp từ chối → thử lại không có tuỳ chọn này
    assert body["model"] == "llama-3.3-70b-versatile"
    db.set_setting(conn, "custom_api_key", "k" * 30)
    db.set_setting(conn, "custom_base_url", "https://api.together.xyz/v1/")
    assert ai_keys.client_for(conn, "custom").base_url == "https://api.together.xyz/v1"


def test_openai_compat_errors(monkeypatch):
    from mcqapp import openai_compat

    def fake(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, io.BytesIO(b"{}"))

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake)
    c = openai_compat.OpenAICompatClient("https://x/v1", "k" * 20, "m", "DeepSeek")
    with pytest.raises(insights.InsightError, match="DeepSeek did not accept"):
        insights.generate(c, Q)


def test_retired_model_is_replaced_automatically(monkeypatch):
    from mcqapp.ui import ai_keys, insight_view

    monkeypatch.setattr(ai_keys, "_secret", lambda name: None)
    conn = db.connect(":memory:")
    db.set_setting(conn, "gemini_api_key", "AIza" + "x" * 30)
    used = []

    def fake_urlopen(req, timeout):
        if req.full_url.split("?")[0].endswith("/models"):
            return FakeResp(json.dumps({"models": [
                {"name": "models/gemini-3.1-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.1-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]}]}).encode())
        used.append(req.full_url)
        if "gemini-2.5-flash" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "gone", {}, io.BytesIO(b'{"error":{"message":"not found"}}'))
        return FakeResp(json.dumps({"candidates": [{"finishReason": "STOP",
                                                    "content": {"parts": [{"text": json.dumps(NOTES)}]}}]}).encode())

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(insight_view.st, "toast", lambda *a, **k: None)
    notes, model = insight_view._generate_with_repair(conn, Q, "en")
    assert model == "gemini-3.1-flash" and notes["core_concept"] == "c"
    assert ai_keys.model_for(conn, "gemini") == "gemini-3.1-flash"  # lưu lại cho lần sau
    assert "gemini-2.5-flash" in used[0] and "gemini-3.1-flash:" in used[-1]


def _busy(req):
    return urllib.error.HTTPError(req.full_url, 503, "busy", {}, io.BytesIO(
        b'{"error":{"message":"This model is currently experiencing high demand."}}'))


def test_busy_server_is_retried(monkeypatch):
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    n = {"calls": 0}

    def fake_urlopen(req, timeout):
        n["calls"] += 1
        if n["calls"] < 3:
            raise _busy(req)
        return FakeResp(json.dumps({"candidates": [{"finishReason": "STOP",
                                                    "content": {"parts": [{"text": json.dumps(NOTES)}]}}]}).encode())

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)
    assert insights.generate(gemini.GeminiClient("k" * 30), Q)["core_concept"] == "c"
    assert n["calls"] == 3


def test_still_busy_uses_another_model_once(monkeypatch):
    from mcqapp.ui import ai_keys, insight_view

    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    monkeypatch.setattr(ai_keys, "_secret", lambda name: None)
    monkeypatch.setattr(insight_view.st, "toast", lambda *a, **k: None)
    conn = db.connect(":memory:")
    db.set_setting(conn, "gemini_api_key", "AIza" + "x" * 30)
    db.set_setting(conn, "gemini_model", "gemini-3.1-flash")

    def fake_urlopen(req, timeout):
        if req.full_url.split("?")[0].endswith("/models"):
            return FakeResp(json.dumps({"models": [
                {"name": f"models/{m}", "supportedGenerationMethods": ["generateContent"]}
                for m in ("gemini-3.1-flash", "gemini-3.0-flash", "gemini-3.1-pro")]}).encode())
        if "gemini-3.1-flash:" in req.full_url:
            raise _busy(req)
        return FakeResp(json.dumps({"candidates": [{"finishReason": "STOP",
                                                    "content": {"parts": [{"text": json.dumps(NOTES)}]}}]}).encode())

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)
    notes, model = insight_view._generate_with_repair(conn, Q, "en")
    assert model == "gemini-3.0-flash" and notes["core_concept"] == "c"
    assert ai_keys.model_for(conn, "gemini") == "gemini-3.1-flash"  # lựa chọn đã lưu không đổi
    with pytest.raises(insights.BusyInsightError, match="very busy"):  # thông báo dễ hiểu
        insights.generate(gemini.GeminiClient("k" * 30, "gemini-3.1-flash"), Q)


def test_timeout_retried_once_then_friendly(monkeypatch):
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    n = {"calls": 0}

    def slow(req, timeout):
        n["calls"] += 1
        raise TimeoutError("The read operation timed out")

    monkeypatch.setattr(gemini.urllib.request, "urlopen", slow)
    with pytest.raises(insights.BusyInsightError, match="took too long"):
        insights.generate(gemini.GeminiClient("k" * 30), Q)
    assert n["calls"] == 2  # thử lại đúng một lần (mỗi lần hết giờ đã tốn hơn một phút)


def test_thinking_is_limited_and_dropped_if_unsupported(monkeypatch):
    bodies = []

    def fake(req, timeout):
        body = json.loads(req.data)
        bodies.append(body)
        if "thinkingConfig" in body["generationConfig"]:
            raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(
                b'{"error":{"message":"Unknown name \\"thinkingConfig\\""}}'))
        return FakeResp(json.dumps({"candidates": [{"finishReason": "STOP",
                                                    "content": {"parts": [{"text": json.dumps(NOTES)}]}}]}).encode())

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake)
    assert insights.generate(gemini.GeminiClient("k" * 30), Q)["core_concept"] == "c"
    assert bodies[0]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}  # tắt suy nghĩ cho nhanh
    assert bodies[1]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 512}  # không cho tắt → mức thấp
    assert "thinkingConfig" not in bodies[2]["generationConfig"]  # vẫn không nhận → bỏ hẳn


def test_switching_language_translates_existing_notes(monkeypatch):
    from mcqapp.ui import ai_keys, insight_view

    monkeypatch.setattr(ai_keys, "_secret", lambda name: None)
    conn = db.connect(":memory:")
    db.set_setting(conn, "gemini_api_key", "AIza" + "x" * 30)
    db.set_setting(conn, "gemini_model", "gemini-3.1-flash")
    sent = []

    def fake_urlopen(req, timeout):
        body = json.loads(req.data)
        sent.append(body)
        vi = dict(NOTES, core_concept="Ý chính bằng tiếng Việt")
        return FakeResp(json.dumps({"candidates": [{"finishReason": "STOP",
                                                    "content": {"parts": [{"text": json.dumps(vi)}]}}]}).encode())

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)
    english = dict(NOTES, core_concept="Risk is owned by the business")
    notes, _ = insight_view._generate_with_repair(conn, Q, "vi", source=english)
    assert notes["core_concept"] == "Ý chính bằng tiếng Việt"
    text = sent[0]["contents"][0]["parts"][0]["text"]
    assert "Risk is owned by the business" in text and "<question>" not in text  # dịch bản có sẵn, không phân tích lại
    assert "Translate" in sent[0]["systemInstruction"]["parts"][0]["text"]
    assert [w["label"] for w in notes["why_others_wrong"]] == ["A"]
