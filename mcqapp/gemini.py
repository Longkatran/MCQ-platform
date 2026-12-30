"""Google Gemini (has a free tier) as an alternative to Claude for study notes.

Uses the public REST API with Python's standard library, so no extra package is needed.
Get a free key at https://aistudio.google.com → Get API key.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

DEFAULT_MODEL = "gemini-2.5-flash"
API = "https://generativelanguage.googleapis.com/v1beta"


class GeminiError(RuntimeError):
    pass


class BusyError(GeminiError):
    """Máy chủ quá tải tạm thời (503...): thử lại sau, hoặc dùng model khác."""


class SlowError(BusyError):
    """Hết thời gian chờ câu trả lời."""


def _openapi_schema(schema: dict) -> dict:
    """Gemini's responseSchema is an OpenAPI subset: drop keys it does not accept (additionalProperties)."""
    if isinstance(schema, dict):
        return {k: _openapi_schema(v) for k, v in schema.items() if k != "additionalProperties"}
    if isinstance(schema, list):
        return [_openapi_schema(v) for v in schema]
    return schema


class GeminiClient:
    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, timeout: int = 75):
        self.api_key, self.model, self.timeout = api_key, model, timeout

    RETRY_WAITS = (2, 4, 8)  # giây chờ trước mỗi lần thử lại khi máy chủ quá tải

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        """Gọi API; máy chủ quá tải (500/502/503/504) thì tự thử lại, chờ lâu dần."""
        timeouts = 0
        for wait in (*self.RETRY_WAITS, None):
            try:
                return self._call_once(method, path, body)
            except SlowError:
                timeouts += 1  # mỗi lần hết giờ đã tốn cả phút: chỉ thử lại một lần
                if timeouts > 1 or wait is None:
                    raise
            except BusyError:
                if wait is None:
                    raise
                time.sleep(wait)

    def _call_once(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(
            f"{API}/{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read()).get("error", {}).get("message", "")
            except Exception:
                msg = ""
            if e.code in (500, 502, 503, 504):
                raise BusyError("Gemini is very busy right now (Google's servers are overloaded). This is "
                                "temporary — try again in a minute.") from e
            if e.code == 429:
                raise GeminiError("Gemini's free limit was reached. Wait a minute (or until tomorrow for the "
                                  "daily limit) and try again.") from e
            if e.code in (400, 401, 403) and ("API key" in msg or "API_KEY" in msg or e.code != 400):
                raise GeminiError("Gemini did not accept this API key. Check it in ⚙️ Settings.") from e
            if e.code == 404:
                raise GeminiError(f"Gemini model “{self.model}” was not found. Choose another in ⚙️ Settings.") from e
            raise GeminiError(f"Gemini error {e.code}: {msg or e.reason}") from e
        except (TimeoutError, OSError) as e:
            if isinstance(e, TimeoutError) or "timed out" in str(e):
                raise SlowError("Gemini took too long to answer (its servers are probably busy). "
                                "Try again in a minute.") from e
            if isinstance(e, urllib.error.URLError):
                raise GeminiError(f"Could not reach Gemini: {e.reason}") from e
            raise GeminiError(f"Could not reach Gemini: {e}") from e

    def list_models(self) -> list[str]:
        data = self._call("GET", "models?pageSize=1000")
        return sorted(m["name"].removeprefix("models/") for m in data.get("models", [])
                      if "generateContent" in m.get("supportedGenerationMethods", []))

    def check(self) -> None:
        """Raise GeminiError if the key or model does not work."""
        self._call("GET", f"models/{self.model}")

    def generate_json(self, system: str, prompt: str, schema: dict, max_tokens: int = 4000) -> str:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "responseSchema": _openapi_schema(schema), "maxOutputTokens": max_tokens + 1024,
                                 # model mới "suy nghĩ" trước khi trả lời; viết giải thích không cần → tắt cho nhanh
                                 "thinkingConfig": {"thinkingBudget": 0}},
        }
        for fallback in ({"thinkingBudget": 512}, None):  # model không cho tắt → mức thấp → bỏ tuỳ chọn
            try:
                data = self._call("POST", f"models/{self.model}:generateContent", body)
                break
            except GeminiError as e:
                if "thinking" not in str(e).lower() or isinstance(e, BusyError):
                    raise
                if fallback is None:
                    body["generationConfig"].pop("thinkingConfig", None)
                else:
                    body["generationConfig"]["thinkingConfig"] = fallback
        else:
            data = self._call("POST", f"models/{self.model}:generateContent", body)
        cands = data.get("candidates") or []
        if not cands:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "no answer")
            raise GeminiError(f"Gemini gave no answer ({reason}).")
        c = cands[0]
        if c.get("finishReason") == "MAX_TOKENS":
            raise GeminiError("The analysis was cut off. Please try again.")
        if c.get("finishReason") in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST"):
            raise GeminiError("Gemini declined to analyse this question.")
        return "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts", []))
