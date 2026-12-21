"""LLM 래퍼 테스트 (가짜 client, 네트워크 없음)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from google.genai import errors

import llm
from llm import LLM, LLMHTTPError, Rewrite, split_model


def _gemini_response(parsed):
    usage = SimpleNamespace(prompt_token_count=100, candidates_token_count=20, thoughts_token_count=5)
    return SimpleNamespace(parsed=parsed, usage_metadata=usage, text="{}")


class FakeModels:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append((model, contents, config))
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _gemini(results) -> tuple[LLM, FakeModels]:
    models = FakeModels(results)
    return LLM(gemini_client=SimpleNamespace(models=models)), models


def test_split_model() -> None:
    assert split_model("groq:openai/gpt-oss-120b") == ("groq", "openai/gpt-oss-120b")
    assert split_model("gemini-4-hydrogen") == ("gemini", "gemini-4-hydrogen")


def test_rewrite_records_usage_and_trims_domains() -> None:
    g, models = _gemini([_gemini_response(Rewrite(query="정당방위",
                                                  domains=["폭행·시비", "폭행·시비", "임대차", "교통사고"]))])
    r = g.rewrite("맞아서 밀쳤어요", model="gemini-x")
    assert r.domains == ["폭행·시비", "임대차"]
    assert g.usage[0]["prompt_tokens"] == 100 and g.usage[0]["schema"] == "Rewrite"
    assert models.calls[0][0] == "gemini-x" and models.calls[0][2].response_schema is Rewrite


def test_retry_on_503(monkeypatch) -> None:
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    g, models = _gemini([errors.APIError(503, {"error": {"message": "busy"}}),
                         _gemini_response(Rewrite(query="q", domains=["임대차"]))])
    assert g.rewrite("q", model="gemini-x").query == "q"
    assert len(models.calls) == 2


def test_no_retry_on_400() -> None:
    g, _ = _gemini([errors.APIError(400, {"error": {"message": "bad"}})])
    with pytest.raises(LLMHTTPError):
        g.rewrite("q", model="gemini-x")


class FakeHTTP:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, json, headers, timeout):
        self.calls.append(json)
        status, body = self.responses.pop(0)
        return SimpleNamespace(status_code=status, text=str(body), json=lambda: body)


def _groq_body(content: str) -> dict:
    return {"choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 80, "completion_tokens": 30,
                      "completion_tokens_details": {"reasoning_tokens": 10}}}


def test_groq_parses_json_and_sends_schema(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test")
    http = FakeHTTP([(200, _groq_body(json.dumps({"query": "임금체불", "domains": ["임금·근로"]})))])
    g = LLM(http=http)
    r = g.rewrite("월급을 안 줘요", model="groq:openai/gpt-oss-120b")
    assert r.query == "임금체불" and r.domains == ["임금·근로"]
    sent = http.calls[0]
    assert sent["model"] == "openai/gpt-oss-120b" and sent["response_format"] == {"type": "json_object"}
    assert "JSON 스키마" in sent["messages"][0]["content"]
    assert g.usage[0]["output_tokens"] == 30 and g.usage[0]["thoughts_tokens"] == 10


def test_groq_invalid_domain_raises(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test")
    http = FakeHTTP([(200, _groq_body(json.dumps({"query": "q", "domains": ["없는분야"]})))])
    with pytest.raises(ValueError):
        LLM(http=http).rewrite("q", model="groq:m")


def test_groq_retry_on_429(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    http = FakeHTTP([(429, {"error": "rate"}), (200, _groq_body('{"query": "q", "domains": ["임대차"]}'))])
    assert LLM(http=http).rewrite("q", model="groq:m").query == "q"
    assert len(http.calls) == 2


def test_groq_missing_key(monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        LLM(http=FakeHTTP([])).rewrite("q", model="groq:m")


def test_groq_parses_terms_and_defaults_empty(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test")
    body = {"query": "쌍방폭행", "domains": ["폭행·시비"], "terms": ["폭행죄", "정당방위"]}
    http = FakeHTTP([(200, _groq_body(json.dumps(body))),
                     (200, _groq_body(json.dumps({"query": "q", "domains": ["임대차"]})))])
    g = LLM(http=http)
    assert g.rewrite("맞아서 밀쳤어요", model="groq:m").terms == ["폭행죄", "정당방위"]
    assert g.rewrite("q", model="groq:m").terms == []      # terms가 없는 응답도 받아들인다


class FakeClaude:
    """anthropic 클라이언트 흉내: beta.messages.parse 호출을 기록하고 정해진 결과를 돌려준다."""
    def __init__(self, results):
        self.results, self.calls = list(results), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self.parse))

    def parse(self, **kw):
        self.calls.append(kw)
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _claude_response(parsed, stop_reason="end_turn"):
    return SimpleNamespace(parsed_output=parsed, stop_reason=stop_reason, stop_details=None,
                           usage=SimpleNamespace(input_tokens=120, output_tokens=40))


def _claude_error(code: int):
    import anthropic
    import httpx2
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.APIStatusError("err", response=httpx2.Response(code, request=req), body=None)


def test_claude_parses_and_records_usage() -> None:
    fake = FakeClaude([_claude_response(Rewrite(query="정당방위", domains=["폭행·시비"]))])
    g = LLM(claude_client=fake)
    r = g.rewrite("맞아서 밀쳤어요", model="claude:claude-sonnet-5-5")
    assert r.query == "정당방위" and g.usage[0]["prompt_tokens"] == 120 and g.usage[0]["output_tokens"] == 40
    kw = fake.calls[0]
    assert kw["model"] == "claude-sonnet-5-5" and kw["output_format"] is Rewrite
    assert "temperature" not in kw and kw["fallbacks"] == "default"


def test_claude_haiku_has_no_fallback() -> None:
    fake = FakeClaude([_claude_response(Rewrite(query="q", domains=["임대차"]))])
    LLM(claude_client=fake).rewrite("q", model="claude:claude-haiku-5-5")
    assert "fallbacks" not in fake.calls[0]


def test_claude_retry_on_429(monkeypatch) -> None:
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    fake = FakeClaude([_claude_error(429), _claude_response(Rewrite(query="q", domains=["임대차"]))])
    assert LLM(claude_client=fake).rewrite("q", model="claude:claude-sonnet-5-5").query == "q"
    assert len(fake.calls) == 2


def test_claude_refusal_raises() -> None:
    fake = FakeClaude([_claude_response(None, stop_reason="refusal")])
    with pytest.raises(RuntimeError):
        LLM(claude_client=fake).rewrite("q", model="claude:claude-sonnet-5-5")
