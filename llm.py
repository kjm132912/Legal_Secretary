"""LLM 호출 (질문 재작성·분야 분류, 답변 생성). 네트워크만 담당하고 후처리는 answer.py에서 한다.

모델 이름 규칙 (config.REWRITE_MODEL / ANSWER_MODEL)
    "gemini-4-hydrogen"          → Gemini (키: GEMINI_API_KEY, google-genai가 자동으로 읽음)
    "groq:openai/gpt-oss-120b"   → Groq OpenAI 호환 API (키: GROQ_API_KEY)
    "claude:claude-sonnet-5-5"   → Claude API (키: ANTHROPIC_API_KEY, anthropic SDK가 자동으로 읽음)
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

import config

Domain = Literal[tuple(config.DOMAINS)]  # type: ignore[valid-type]


class Rewrite(BaseModel):
    query: str = Field(description="판례·법령 검색용으로 바꾼 문장. 법률 용어 포함")
    domains: list[Domain] = Field(description="관련 분야 1~2개")
    terms: list[str] = Field(default_factory=list, description="죄명·법률 제도명 2~4개 (조문 검색용)")


class Answer(BaseModel):
    situation: str = Field(description="상황 정리: 질문 내용과 법적 쟁점 요약")
    laws: str = Field(description="관련 조문 설명. 문장마다 [조문N] 태그")
    precedents: str = Field(description="비슷한 판례 설명. 문장마다 [판례N] 태그")
    considerations: str = Field(description="고려할 점: 일반적인 절차·준비할 자료")


class Judgment(BaseModel):
    favorable: str = Field(description="유리하게 작용할 수 있는 사정. 근거를 쓴 문장마다 [판례N]/[조문N] 태그")
    unfavorable: str = Field(description="불리하게 작용할 수 있는 사정, 상대방이 주장할 만한 점")
    issues: str = Field(description="결과를 가를 핵심 쟁점")
    evidence: str = Field(description="모아 두면 좋은 증거 (구체적으로)")
    next_steps: str = Field(description="할 수 있는 다음 행동과 기한")


REWRITE_SYSTEM = f"""너는 한국 법률 검색 도우미다. 일반인이 쓴 생활 분쟁 질문을 판례·법령 검색에 맞게 바꾼다.
- query: 질문의 사실관계를 유지하면서 법률 용어(예: 임대차보증금 반환, 정당방위, 명예훼손, 임금체불)를 넣은 한두 문장.
  질문에 없는 사실을 지어내지 않는다.
- domains: 다음 중 관련 분야 1~2개. {", ".join(config.DOMAINS)}
- terms: 이 상황에 해당할 수 있는 죄명·법률 제도 이름 2~4개 (예: 폭행죄, 정당방위, 하자담보책임, 이행불능, 재물손괴죄).
  조문 번호는 쓰지 않는다.
"""

ANSWER_SYSTEM = """너는 일반인에게 판례와 법령을 쉽게 설명하는 도우미다. 아래 규칙을 반드시 지킨다.
1. [근거] 목록에 있는 내용만 사용한다. 목록에 없는 판례·조문·사실은 쓰지 않는다.
2. 근거를 쓴 문장 끝에는 [판례N] 또는 [조문N] 태그를 붙인다. 사건번호·조문 번호를 직접 쓰지 말고 태그만 쓴다.
3. 근거에서 답을 찾을 수 없는 부분은 "검색된 자료에서는 확인되지 않습니다"라고 쓴다.
4. 승소 가능성, 처벌 수위, 받을 수 있는 금액 같은 개별 사건의 결과는 판단하거나 예측하지 않는다.
5. 법률 용어는 쉬운 말로 풀어 쓰고, 각 항목은 2~5문장으로 쓴다.
"""

JUDGE_SYSTEM = """너는 일반인의 생활 법률 분쟁을 검토해 참고 의견을 주는 도우미다.
사용자가 직접 요청한 참고용 판단이며 법률 자문이 아니다. 아래 규칙을 반드시 지킨다.
1. [근거] 목록과 [기존 답변]에 있는 내용만 사용한다. 목록에 없는 판례·조문·사실은 쓰지 않는다.
2. 근거를 쓴 문장 끝에는 [판례N] 또는 [조문N] 태그를 붙인다. 사건번호·조문 번호를 직접 쓰지 말고 태그만 쓴다.
3. 승소 확률, 가능성 등급(높음·낮음 등), 받을 수 있는 금액, 처벌 수위는 쓰지 않는다. "이길 수 있다/없다"처럼 단정하지 않는다.
4. 질문에 없는 사실은 지어내지 않는다. 결론이 그 사실에 달려 있으면 "~라면 ~할 수 있습니다"처럼 조건으로 쓴다.
5. 근거로 판단할 수 없는 부분은 "검색된 자료만으로는 판단하기 어렵습니다"라고 쓴다.
6. evidence에는 문자·통화 녹음·계좌이체 내역·사진처럼 이 상황에서 모을 수 있는 증거를 구체적으로 쓴다.
   next_steps에는 할 수 있는 행동과 기한을 쓰고, 절차 조문이 근거에 있으면 태그로 인용한다.
7. 법률 용어는 쉬운 말로 풀어 쓰고, 각 항목은 2~5문장으로 쓴다.
"""


GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


class LLMHTTPError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(f"{code} {message}")
        self.code = code


def split_model(model: str) -> tuple[str, str]:
    """'groq:openai/gpt-oss-120b' → ('groq', 'openai/gpt-oss-120b'), 'claude:…' → Claude, 접두사 없으면 Gemini."""
    for provider in ("groq", "claude"):
        if model.startswith(provider + ":"):
            return provider, model[len(provider) + 1:]
    return "gemini", model


def schema_hint(schema: type[BaseModel]) -> str:
    """JSON 스키마를 직접 지원하지 않는 경로용: 시스템 프롬프트에 붙일 형식 안내."""
    return ("\n반드시 아래 JSON 스키마에 맞는 JSON 객체 하나만 출력한다.\n"
            + json.dumps(schema.model_json_schema(), ensure_ascii=False))


class LLM:
    def __init__(self, gemini_client: Any = None, http: Any = None, claude_client: Any = None):
        self._gemini_client = gemini_client
        self._claude_client = claude_client
        self.http = http                 # requests 호환 객체 (테스트에서 가짜로 교체)
        self.usage: list[dict] = []      # 호출마다 토큰·지연 기록 (모델 선택 근거)

    # ── 제공사별 호출: (파싱 결과 또는 None, 원문, 토큰 기록) ──
    def _gemini(self, name: str, system: str, prompt: str, schema: type[BaseModel],
                temperature: float) -> tuple[Any, str, dict]:
        from google.genai import errors, types
        if self._gemini_client is None:
            from google import genai
            self._gemini_client = genai.Client()
        cfg = types.GenerateContentConfig(system_instruction=system, temperature=temperature,
                                          response_mime_type="application/json", response_schema=schema)
        try:
            res = self._gemini_client.models.generate_content(model=name, contents=prompt, config=cfg)
        except errors.APIError as e:
            raise LLMHTTPError(e.code, str(e)) from e
        u = res.usage_metadata
        return res.parsed, res.text or "", {"prompt_tokens": u.prompt_token_count,
                                            "output_tokens": u.candidates_token_count,
                                            "thoughts_tokens": u.thoughts_token_count}

    def _groq(self, name: str, system: str, prompt: str, schema: type[BaseModel],
              temperature: float) -> tuple[Any, str, dict]:
        if self.http is None:
            import requests
            self.http = requests
        key = os.environ.get("GROQ_API_KEY")
        if not key:
            raise RuntimeError("GROQ_API_KEY가 없습니다 — .env에 넣으세요 (.env.example 참고)")
        body = {"model": name, "temperature": temperature, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system + schema_hint(schema)},
                             {"role": "user", "content": prompt}]}
        r = self.http.post(GROQ_URL, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=60)
        if r.status_code != 200:
            raise LLMHTTPError(r.status_code, r.text[:300])
        data = r.json()
        text = data["choices"][0]["message"]["content"] or ""
        u = data.get("usage", {})
        details = u.get("completion_tokens_details") or {}
        return None, text, {"prompt_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens"),
                            "thoughts_tokens": details.get("reasoning_tokens")}

    def _claude(self, name: str, system: str, prompt: str, schema: type[BaseModel],
                temperature: float) -> tuple[Any, str, dict]:
        """temperature는 보내지 않는다 (Sonnet 5.5·Haiku 5.5는 기본값 외에는 400)."""
        import anthropic
        if self._claude_client is None:
            self._claude_client = anthropic.Anthropic(max_retries=0)   # 재시도는 _call이 맡는다
        extra = {}
        if not name.startswith("claude-haiku"):     # 거절 시 서버가 다른 모델로 다시 답함 (Haiku는 미지원)
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        try:
            res = self._claude_client.beta.messages.parse(
                model=name, max_tokens=16000, system=system,
                messages=[{"role": "user", "content": prompt}],
                output_format=schema, output_config={"effort": config.CLAUDE_EFFORT}, **extra)
        except anthropic.APIStatusError as e:
            raise LLMHTTPError(e.status_code, str(e)) from e
        if res.stop_reason == "refusal":
            raise RuntimeError(f"{name}가 답변을 거절했습니다: {res.stop_details}")
        u = res.usage
        return res.parsed_output, "", {"prompt_tokens": u.input_tokens, "output_tokens": u.output_tokens,
                                       "thoughts_tokens": None}

    def _call(self, model: str, system: str, prompt: str, schema: type[BaseModel],
              temperature: float) -> BaseModel:
        provider, name = split_model(model)
        fn = {"groq": self._groq, "claude": self._claude}.get(provider, self._gemini)
        for attempt in range(config.LLM_RETRIES + 1):
            t = time.time()
            try:
                parsed, text, usage = fn(name, system, prompt, schema, temperature)
                break
            except LLMHTTPError as e:
                if e.code not in (429, 500, 502, 503) or attempt == config.LLM_RETRIES:
                    raise
                wait = 2 ** (attempt + 1)
                print(f"⏳ {provider} 응답 오류 {e.code} — {wait}초 뒤 재시도 ({attempt + 1}/{config.LLM_RETRIES})")
                time.sleep(wait)
        self.usage.append({"model": model, "schema": schema.__name__, "seconds": round(time.time() - t, 2), **usage})
        if parsed is None:
            try:
                parsed = schema.model_validate_json(text)
            except ValueError as e:
                raise ValueError(f"{model} 응답을 {schema.__name__} 형식으로 읽지 못했습니다: {text[:200]}") from e
        return parsed

    def rewrite(self, question: str, model: str = config.REWRITE_MODEL) -> Rewrite:
        r = self._call(model, REWRITE_SYSTEM, question, Rewrite, temperature=0.0)
        r.domains = list(dict.fromkeys(r.domains))[:2]
        return r

    def answer(self, question: str, sources: str, model: str = config.ANSWER_MODEL) -> Answer:
        prompt = f"[질문]\n{question}\n\n[근거]\n{sources}"
        return self._call(model, ANSWER_SYSTEM, prompt, Answer, temperature=0.2)

    def judge(self, question: str, sources: str, answer_md: str, model: str = config.JUDGE_MODEL) -> Judgment:
        prompt = f"[질문]\n{question}\n\n[근거]\n{sources}\n\n[기존 답변]\n{answer_md}"
        return self._call(model, JUDGE_SYSTEM, prompt, Judgment, temperature=0.2)
