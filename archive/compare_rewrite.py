"""재작성 모델 비교: 데모 질문마다 모델별 재작성 결과, 그 결과로 검색한 판례·조문, 토큰·지연을 저장한다.

사용법 (일회용, 보관용 — 루트 모듈을 쓰므로 프로젝트 루트에서 PYTHONPATH를 지정):
    $env:PYTHONPATH="."; python archive/compare_rewrite.py docs/baseline/rewrite gemini-3.5-flash-lite groq:openai/gpt-oss-120b
    → docs/baseline/rewrite.json, docs/baseline/rewrite.md

호출 수 = 질문 6개 × 모델 수 (재작성만, 답변 생성은 하지 않음)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from demo_search import QUERIES
from llm import LLM
from search import Searcher


def main() -> None:
    ap = argparse.ArgumentParser(description="재작성 모델 비교")
    ap.add_argument("out", help="확장자 없는 출력 경로")
    ap.add_argument("models", nargs="+", help="모델 이름 (groq: 접두사 = Groq)")
    args = ap.parse_args()
    out = Path(args.out)

    s, llm = Searcher(), LLM()
    rows = []
    for model in args.models:
        for q in QUERIES:
            row = {"model": model, "query": q}
            try:
                rw = llm.rewrite(q, model=model)
                res = s.search_many([(q, None), (rw.query, rw.domains)])
                row |= {"rewrite": rw.query, "domains": rw.domains, **llm.usage[-1],
                        "precedents": [f"{p['case_no']} {p['case_name'][:25]}" for p in res["precedents"]],
                        "laws": [l["citation"] for l in res["laws"]]}
                print(f"✅ {model} | {q[:20]}... → {rw.query[:40]} ({row['seconds']}초)")
            except Exception as e:      # 한 모델이 실패해도 나머지 비교는 계속
                row["error"] = f"{type(e).__name__}: {str(e)[:200]}"
                print(f"❌ {model} | {q[:20]}... {row['error']}")
            rows.append(row)

    out.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = []
    for q in QUERIES:
        lines.append(f"## {q}\n")
        for r in (r for r in rows if r["query"] == q):
            if "error" in r:
                lines.append(f"- **{r['model']}**: 실패 — {r['error']}\n")
                continue
            lines.append(f"- **{r['model']}** ({r['seconds']}초, 입력 {r['prompt_tokens']} / 출력 {r['output_tokens']}"
                         f" / 생각 {r['thoughts_tokens']} 토큰)\n  - 재작성: {r['rewrite']}  [{', '.join(r['domains'])}]"
                         f"\n  - 조문: {', '.join(r['laws'])}\n  - 판례: {' / '.join(r['precedents'])}\n")
    out.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    print(f"💾 저장: {out.with_suffix('.json')}, {out.with_suffix('.md')}")


if __name__ == "__main__":
    main()
