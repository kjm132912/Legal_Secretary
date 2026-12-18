"""데모 질문 검색 결과를 저장한다 (검색 개선 전후 비교용 기준점).

사용법:
    python demo_search.py docs/baseline/before
    → docs/baseline/before.json, docs/baseline/before.md 생성
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from search import Searcher

QUERIES = [
    "전세 계약이 끝났는데 집주인이 보증금을 안 돌려줘요",
    "친구한테 500만원 빌려줬는데 차용증 없이 계좌이체만 했어요. 받을 수 있나요",
    "술집에서 시비가 붙어서 상대가 먼저 때려서 저도 밀쳤는데 쌍방폭행이래요",
    "단톡방에서 저에 대한 거짓 소문을 퍼뜨린 사람을 고소하고 싶어요",
    "윗집 층간소음 때문에 너무 힘들어요. 손해배상 받을 수 있나요",
    "알바했는데 사장이 마지막 달 월급을 안 줘요",
]


def summarize(res: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """비교에 필요한 필드만 남긴다."""
    precs = [{"case_no": d["case_no"], "court": d["court"], "case_type": d["case_type"],
              "case_name": d["case_name"], "score": round(d["score"], 4),
              "chunks": [{"section": c["section"], "text": c["text"][:120]} for c in d["chunks"]]}
             for d in res["precedents"]]
    laws = [{"citation": d["citation"], "title": d.get("title", ""), "score": round(d["score"], 4)}
            for d in res["laws"]]
    return {"precedents": precs, "laws": laws}


def to_markdown(rows: list[dict]) -> str:
    lines = []
    for r in rows:
        lines.append(f"## {r['query']}\n\n검색 시간 {r['seconds']}초\n\n**판례**\n")
        for i, p in enumerate(r["precedents"], 1):
            sections = ", ".join(c["section"] for c in p["chunks"])
            lines.append(f"{i}. {p['case_no']} {p['court']} [{p['case_type']}] {p['case_name'][:40]}"
                         f" — 점수 {p['score']}, 청크: {sections}")
        lines.append("\n**조문**\n")
        for i, l in enumerate(r["laws"], 1):
            lines.append(f"{i}. {l['citation']} {l['title']} — 점수 {l['score']}")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="데모 질문 검색 결과 저장")
    ap.add_argument("out", help="확장자 없는 출력 경로 (예: docs/baseline/before)")
    args = ap.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    s = Searcher()
    rows = []
    for q in QUERIES:
        t = time.time()
        res = s.search(q)
        rows.append({"query": q, "seconds": round(time.time() - t, 2), **summarize(res)})
        print(f"✅ {q[:30]}... ({rows[-1]['seconds']}초)")

    out.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    out.with_suffix(".md").write_text(to_markdown(rows), encoding="utf-8")
    print(f"💾 저장: {out.with_suffix('.json')}, {out.with_suffix('.md')}")


if __name__ == "__main__":
    main()
