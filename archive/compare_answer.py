"""답변 모델 비교: 같은 질문·같은 근거로 모델별 답변, 지운 문장 수, 토큰·지연을 저장한다.

사용법 (일회용, 보관용 — 루트 모듈을 쓰므로 프로젝트 루트에서 PYTHONPATH를 지정):
    $env:PYTHONPATH="."; python archive/compare_answer.py docs/baseline/answer gemini-4-hydrogen groq:qwen/qwen3.8-27b
    → docs/baseline/answer.json, docs/baseline/answer.md

호출 수 = 질문마다 재작성 1회 + 질문 수 × 모델 수
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from answer import SECTIONS, allowed_citations, assemble, build_sources, clean_section, substitute_tags
from llm import LLM
from search import Searcher

QUESTIONS = [
    "전세 계약이 끝났는데 집주인이 보증금을 안 돌려줘요",
    "술집에서 시비가 붙어서 상대가 먼저 때려서 저도 밀쳤는데 쌍방폭행이래요",
]


def main() -> None:
    ap = argparse.ArgumentParser(description="답변 모델 비교")
    ap.add_argument("out", help="확장자 없는 출력 경로")
    ap.add_argument("models", nargs="+", help="모델 이름 (groq: 접두사 = Groq)")
    args = ap.parse_args()
    out = Path(args.out)

    s, llm = Searcher(), LLM()
    rows = []
    for q in QUESTIONS:
        rw = llm.rewrite(q)
        res = s.search_many([(q, None), (rw.query, rw.domains)])
        precs, laws = res["precedents"], res["laws"]
        sources, allowed = build_sources(precs, laws), allowed_citations(precs, laws)
        for model in args.models:
            row = {"model": model, "query": q, "rewrite": rw.query}
            try:
                ans = llm.answer(q, sources, model=model)
                sections, removed, bad_tags = {}, [], []
                for key, _ in SECTIONS:
                    text, bad = substitute_tags(getattr(ans, key), precs, laws)
                    sections[key], r = clean_section(text, allowed)
                    removed += r
                    bad_tags += bad
                row |= {**llm.usage[-1], "removed": removed, "bad_tags": bad_tags,
                        "tags": sum(getattr(ans, k).count("[판례") + getattr(ans, k).count("[조문") for k, _ in SECTIONS),
                        "markdown": assemble(sections, "")}
                print(f"✅ {model} | {q[:20]}... ({row['seconds']}초, 태그 {row['tags']}, 지운 문장 {len(removed)})")
            except Exception as e:      # 한 모델이 실패해도 나머지 비교는 계속
                row["error"] = f"{type(e).__name__}: {str(e)[:200]}"
                print(f"❌ {model} | {q[:20]}... {row['error']}")
            rows.append(row)

    out.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = []
    for r in rows:
        lines.append(f"# {r['model']} — {r['query']}\n")
        if "error" in r:
            lines.append(f"실패: {r['error']}\n")
            continue
        lines.append(f"{r['seconds']}초, 입력 {r['prompt_tokens']} / 출력 {r['output_tokens']} / 생각 {r['thoughts_tokens']} 토큰,"
                     f" 태그 {r['tags']}개, 지운 문장 {len(r['removed'])}개 {r['removed']}\n\n{r['markdown']}\n")
    out.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    print(f"💾 저장: {out.with_suffix('.json')}, {out.with_suffix('.md')}")


if __name__ == "__main__":
    main()
