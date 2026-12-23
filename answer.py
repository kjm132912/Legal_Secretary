"""질문 → 재작성 → 검색 → 답변 생성 → 인용 검증.

사용법:
    python answer.py "전세 계약이 끝났는데 집주인이 보증금을 안 돌려줘요"

LLM은 근거를 [판례N]/[조문N] 태그로만 인용한다. 코드가 태그를 실제 사건번호·조문으로 바꾸고,
본문에 검색 결과에 없는 사건번호·조문이 남아 있으면 그 문장을 지운다.
"""
from __future__ import annotations

import argparse
import re
from typing import Any, Callable

import config
from search import parse_ref_articles

_TAG = re.compile(r"\[(판례|조문)(\d+)\]")
# 사건번호: 숫자 + 사건 종류(한글 1~3자) + 숫자. 날짜·금액·조문(년·월·일·만·원·조·항·호 등)은 제외
_CASE_NO = re.compile(r"\d{2,4}[가-힣]{1,3}\d+")
_NOT_CASE = re.compile(r"[년월일만원조항호세명회개건차시분]")
_LAW_CIT = re.compile(r"([가-힣]*(?:법률|법|령|규칙))\s*(제\d+조(?:의\d+)?)")
# 문장 = 마침표 등(날짜 "2011. 3." 제외)까지 + 뒤에 붙은 인용 괄호·태그들. Gemini는 "…봅니다. (조문)"처럼 마침표 뒤에 인용을 붙인다
_SENT = re.compile(r"\S.*?(?<!\d)[.!?](?:\s*(?:\([^()]*\)|\[(?:판례|조문)\d+\]))*(?=\s|$)|\S.*$")

SECTIONS = (("situation", "상황 정리"), ("laws", "관련 조문"),
            ("precedents", "비슷한 판례"), ("considerations", "고려할 점"))
JUDGE_SECTIONS = (("favorable", "유리한 점"), ("unfavorable", "불리한 점"), ("issues", "핵심 쟁점"),
                  ("evidence", "모아야 할 증거"), ("next_steps", "다음 행동"))


# ── 순수 로직 ─────────────────────────────────────────
def build_sources(precs: list[dict], laws: list[dict]) -> str:
    """검색 결과 → LLM에 줄 [근거] 목록."""
    lines = []
    for i, p in enumerate(precs, 1):
        lines.append(f"[판례{i}] {p['court']} {p['date']} {p['case_no']} {p['case_name']}")
        lines += [f"  - {c['text']}" for c in p["chunks"]]
    for i, l in enumerate(laws, 1):
        title = f"({l['title']})" if l.get("title") else ""
        lines.append(f"[조문{i}] {l['citation']}{title}")
        lines += [f"  - {c['text']}" for c in l["chunks"]]
    return "\n".join(lines)


def substitute_tags(text: str, precs: list[dict], laws: list[dict]) -> tuple[str, list[str]]:
    """[판례N]/[조문N] → '(법원 사건번호)'/'(조문)'. 범위 밖 태그는 그대로 두고 목록으로 돌려준다."""
    bad: list[str] = []

    def rep(m: re.Match) -> str:
        kind, n = m.group(1), int(m.group(2))
        docs = precs if kind == "판례" else laws
        if not 1 <= n <= len(docs):
            bad.append(m.group(0))
            return m.group(0)
        d = docs[n - 1]
        return f" ({d['court']} {d['case_no']})" if kind == "판례" else f" ({d['citation']})"

    out = _TAG.sub(rep, text)
    return re.sub(r" +", " ", out).replace(" .", "."), bad


def allowed_citations(precs: list[dict], laws: list[dict]) -> dict[str, set[str]]:
    """인용 허용 목록: 검색된 판례 사건번호, 검색된 조문 + 검색된 판례의 참조조문(판결 내용에 나오는 조문)."""
    cases = {c for p in precs for c in _CASE_NO.findall(p["case_no"])}
    refs = {c for p in precs for c in parse_ref_articles(p.get("ref_articles"))}
    return {"cases": cases, "laws": {l["citation"] for l in laws} | refs}


def _nospace(s: str) -> str:
    return re.sub(r"\s+", "", s)


def find_bad_citations(text: str, allowed: dict[str, set[str]]) -> list[str]:
    """검색 결과에 없는 사건번호·조문, 남은 태그를 찾는다."""
    bad = [m.group(0) for m in _TAG.finditer(text)]
    bad += [c for c in _CASE_NO.findall(text)
            if not _NOT_CASE.search(re.sub(r"\d", "", c)) and c not in allowed["cases"]]
    for m in _LAW_CIT.finditer(text):
        cit = f"{m.group(1)} {m.group(2)}"
        # 띄어쓰기 차이('경범죄처벌법' vs '경범죄 처벌법')는 무시한다.
        # '임대차보호법 제10조'처럼 법령명 앞부분이 빠진 경우: 허용 목록에서 ' 임대차보호법 제10조'로 끝나는 것만 인정
        if not any(_nospace(a) == _nospace(cit) or a.endswith(" " + cit) for a in allowed["laws"]):
            bad.append(cit)
    return bad


def split_sentences(line: str) -> list[str]:
    return _SENT.findall(line.strip())


def clean_section(text: str, allowed: dict[str, set[str]]) -> tuple[str, list[str]]:
    """검증에 걸린 문장을 지운다. 줄 구조(목록 기호 등)는 유지한다."""
    out_lines, removed = [], []
    for line in text.splitlines():
        if not line.strip():
            out_lines.append(line)
            continue
        kept = []
        for s in split_sentences(line):
            (removed if find_bad_citations(s, allowed) else kept).append(s)
        if kept:
            out_lines.append("  \n".join(kept))     # 문장마다 줄바꿈 (마크다운 강제 줄바꿈: 공백 2칸 + 개행)
    return "\n".join(out_lines).strip(), removed


def assemble(sections: dict[str, str], disclaimer: str, defs: tuple = SECTIONS, heading: str = "##") -> str:
    parts = [f"{heading} {title}\n\n{sections[key]}" for key, title in defs]
    return "\n\n".join(parts) + f"\n\n---\n{disclaimer}\n"


def verify(obj: Any, defs: tuple, precs: list[dict], laws: list[dict]) -> tuple[dict[str, str], list[str]]:
    """LLM 출력의 항목마다 태그를 치환하고, 검색된 근거에 없는 인용이 있는 문장을 지운다."""
    allowed = allowed_citations(precs, laws)
    sections, removed = {}, []
    for key, _ in defs:
        text, _ = substitute_tags(getattr(obj, key), precs, laws)
        sections[key], r = clean_section(text, allowed)
        removed += r
    return sections, removed


def procedure_docs(rows: list[dict], domains: list[str]) -> list[dict]:
    """절차법 조문(procedure_articles.jsonl) → 검색 조문과 같은 형태. 질문 분야에 해당하는 것만."""
    return [{"citation": r["citation"], "title": r.get("title", ""),
             "chunks": [{"section": "article", "text": r["text"]}]}
            for r in rows if set(r.get("domains") or []) & set(domains)]


# ── 파이프라인 ────────────────────────────────────────
def run(question: str, searcher: Any, llm: Any, answer_model: str = config.ANSWER_MODEL,
        on_sources: Callable[[Any, list[dict], list[dict]], None] | None = None) -> dict:
    """on_sources: 검색이 끝나면 (재작성, 판례, 조문)으로 호출 — 화면이 답변을 기다리는 동안 근거를 먼저 보여 주는 데 쓴다."""
    rw = llm.rewrite(question)
    res = searcher.search_many([(question, None), (rw.query, rw.domains)], law_terms=rw.terms)
    precs, laws = res["precedents"], res["laws"]
    if on_sources:
        on_sources(rw, precs, laws)
    ans = llm.answer(question, build_sources(precs, laws), model=answer_model)
    sections, removed = verify(ans, SECTIONS, precs, laws)
    if removed:
        print(f"🧹 검증에 걸려 지운 문장 {len(removed)}개")
        for s in removed:
            print(f"   - {s}")
    return {"markdown": assemble(sections, config.DISCLAIMER), "rewrite": rw,
            "precedents": precs, "laws": laws, "removed": removed}


def judge(question: str, precs: list[dict], laws: list[dict], answer_md: str, llm: Any,
          model: str = config.JUDGE_MODEL, procedure: list[dict] = ()) -> dict:
    """AI 판단(참고용): 검색 근거 + 절차 조문 + 기존 답변 → 유리·불리한 점, 쟁점, 증거, 다음 행동.
    절차 조문은 검색 조문 뒤에 [조문N] 번호를 이어서 붙이고, 인용 검증은 답변과 똑같이 한다."""
    laws = list(laws) + list(procedure)
    ans = llm.judge(question, build_sources(precs, laws), answer_md, model=model)
    sections, removed = verify(ans, JUDGE_SECTIONS, precs, laws)
    return {"markdown": assemble(sections, config.JUDGE_DISCLAIMER, JUDGE_SECTIONS, heading="####"),
            "removed": removed, "model": model}


def main() -> None:
    ap = argparse.ArgumentParser(description="판례·조문 근거 답변 생성")
    ap.add_argument("question")
    args = ap.parse_args()

    from llm import LLM
    from search import Searcher
    llm = LLM()
    out = run(args.question, Searcher(), llm)
    print(f"\n🔎 재작성: {out['rewrite'].query}  (분야: {', '.join(out['rewrite'].domains)}, "
          f"법률 용어: {', '.join(out['rewrite'].terms)})")
    print("📚 판례: " + ", ".join(p["case_no"] for p in out["precedents"]))
    print("📘 조문: " + ", ".join(l["citation"] for l in out["laws"]))
    print("\n" + out["markdown"])
    for u in llm.usage:
        print(f"📊 {u['schema']}: 입력 {u['prompt_tokens']} / 출력 {u['output_tokens']} / "
              f"생각 {u['thoughts_tokens']} 토큰, {u['seconds']}초 ({u['model']})")


if __name__ == "__main__":
    main()
