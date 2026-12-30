"""Any OpenAI-compatible chat API (OpenAI, DeepSeek, Groq, OpenRouter, Mistral, xAI, custom...) for study notes.

Standard library only. JSON output is requested with response_format=json_object (the schema is in the prompt);
if a provider rejects that option the request is retried without it and the JSON is cut out of the text.
"""
from __future__ import annotations

import json
import time
import re
import urllib.error
import urllib.request


class LLMError(RuntimeError):
    pass


class BusyError(LLMError):
    """Máy chủ quá tải tạm thời: thử lại sau, hoặc dùng model khác."""


class SlowError(BusyError):
    """Hết thời gian chờ câu trả lời."""


class OpenAICompatClient:
    def __init__(self, base_url: str, api_key: str, model: str, name: str = "The AI provider", timeout: int = 120,
                 headers: dict | None = None):
        self.base_url, self.api_key, self.model, self.name = base_url.rstrip("/"), api_key, model, name
        self.timeout, self.headers = timeout, headers or {}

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
            f"{self.base_url}/{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
                     "User-Agent": "mcq-practice", **self.headers},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read()).get("error", {})
                msg = err.get("message", "") if isinstance(err, dict) else str(err)
            except Exception:
                msg = ""
            if e.code in (401, 403):
                raise LLMError(f"{self.name} did not accept this API key. Check it in ⚙️ Settings.") from e
            if e.code == 402:
                raise LLMError(f"{self.name}: no credit left on this account.") from e
            if e.code in (500, 502, 503, 504, 529):
                raise BusyError(f"{self.name} is very busy right now (its servers are overloaded). This is "
                                "temporary — try again in a minute.") from e
            if e.code == 429:
                raise LLMError(f"{self.name}: rate or quota limit reached. Wait a little and try again.") from e
            if e.code == 404:
                raise LLMError(f"{self.name}: model “{self.model}” was not found. Pick another in ⚙️ Settings.") from e
            raise LLMError(f"{self.name} error {e.code}: {msg or e.reason}", e.code) from e
        except (TimeoutError, OSError) as e:
            if isinstance(e, TimeoutError) or "timed out" in str(e):
                raise SlowError(f"{self.name} took too long to answer (its servers are probably busy). "
                                "Try again in a minute.") from e
            if isinstance(e, urllib.error.URLError):
                raise LLMError(f"Could not reach {self.name}: {e.reason}") from e
            raise LLMError(f"Could not reach {self.name}: {e}") from e

    def list_models(self) -> list[str]:
        data = self._call("GET", "models")
        items = data.get("data", data if isinstance(data, list) else [])
        return sorted({m["id"] for m in items if isinstance(m, dict) and m.get("id")})

    def check(self) -> None:
        self.list_models()

    def generate_json(self, system: str, prompt: str, schema: dict, max_tokens: int = 4000) -> str:
        sys_msg = (f"{system}\n\nReply with ONE JSON object only, no other text, matching this JSON schema:\n"
                   f"{json.dumps(schema)}")
        body = {"model": self.model, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"}}
        try:
            data = self._call("POST", "chat/completions", body)
        except LLMError as e:
            if len(e.args) > 1 and e.args[1] in (400, 422):  # provider does not support response_format
                body.pop("response_format")
                data = self._call("POST", "chat/completions", body)
            else:
                raise
        choices = data.get("choices") or []
        if not choices:
            raise LLMError(f"{self.name} gave no answer.")
        c = choices[0]
        if c.get("finish_reason") == "length":
            raise LLMError("The analysis was cut off. Please try again.")
        if c.get("finish_reason") == "content_filter":
            raise LLMError(f"{self.name} declined to analyse this question.")
        return extract_json(((c.get("message") or {}).get("content")) or "")


def extract_json(text: str) -> str:
    """The JSON object in a reply that may wrap it in ```json fences or a sentence."""
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text.strip())
    if text.startswith("{"):
        return text
    a, b = text.find("{"), text.rfind("}")
    return text[a:b + 1] if a >= 0 and b > a else text
