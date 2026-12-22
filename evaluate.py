"""평가 질문셋(eval/questions.jsonl)으로 검색·답변 성능을 측정한다.

    python evaluate.py eval/results                        # ① 검색만 + ② 재작성+검색
    python evaluate.py eval/results -a groq:qwen/qwen3.8-27b -a gemini-4-hydrogen   # + ③ 답변

결과: <out>.jsonl (문항별, 이어받기 지원), <out>.md (요약표)
정답 기준은 eval/questions.md 참고.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import config

QUESTIONS = Path(__file__).parent / "eval" / "questions.jsonl"


# ── 판정 (순수 로직) ───────────────────────────────────
def law_hits(laws: list[str], q: dict) -> dict[str, bool]:
    """상위 조문 목록 → 엄격(필수만)·완화(필수+허용) 적중."""
    got = set(laws[:config.TOP_K_LAW])
    return {"law_strict": bool(got & set(q["required_laws"])),
            "law_loose": bool(got & set(q["required_laws"] + q["allowed_laws"]))}


def prec_hit(case_names: list[str], q: dict) -> bool:
    return any(k in name for name in case_names[:config.TOP_K_PREC] for k in q["prec_keywords"])


_NOT_FOUND = re.compile(r"확인되지 않|찾을 수 없|확인할 수 없")


def summarize(rows: list[dict], keys: list[str]) -> dict[str, float]:
    """참/거짓 지표는 비율(%), 숫자 지표는 평균."""
    out = {}
    for k in keys:
        vals = [r[k] for r in rows if r.get(k) is not None]
        if vals:
            out[k] = round(100 * sum(vals) / len(vals), 1) if isinstance(vals[0], bool) else round(sum(vals) / len(vals), 2)
    return out


# ── 실행 ──────────────────────────────────────────────
def load_done(path: Path) -> dict[tuple, dict]:
    if not path.exists():
        return {}
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    return {(r["stage"], r["model"], r["id"]): r for r in rows}


def search_row(res: dict, q: dict) -> dict:
    laws = [l["citation"] for l in res["laws"]]
    names = [p["case_name"] for p in res["precedents"]]
    return {"laws": laws, "precedents": [f"{p['case_no']} {p['case_name'][:30]}" for p in res["precedents"]],
            **law_hits(laws, q), "prec_hit": prec_hit(names, q)}


def main() -> None:
    ap = argparse.ArgumentParser(description="평가 질문셋 측정")
    ap.add_argument("out", help="확장자 없는 출력 경로 (예: eval/results)")
    ap.add_argument("-a", "--answer-model", action="append", default=[], help="③ 답변 모델 (여러 번 가능)")
    ap.add_argument("--sleep", type=float, default=3.0, help="LLM 호출 사이 대기(초). Groq 무료 한도 대비")
    ap.add_argument("--skip-rewrite", action="store_true",
                    help="② 재작성을 새로 호출하지 않음 (Groq 한도 소진 시). ①은 전부, ③은 ②가 저장된 문항만")
    ap.add_argument("--questions", default=str(QUESTIONS),
                    help="질문셋 jsonl (기본: eval/questions.jsonl, 검증셋: eval/validation.jsonl)")
    args = ap.parse_args()

    from answer import SECTIONS, allowed_citations, build_sources, clean_section, substitute_tags
    from llm import LLM
    from search import Searcher

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    jsonl = out.with_suffix(".jsonl")
    done = load_done(jsonl)
    qs = [json.loads(l) for l in Path(args.questions).read_text(encoding="utf-8").splitlines() if l.strip()]
    s, llm = Searcher(), LLM()

    def save(row: dict) -> None:
        done[(row["stage"], row["model"], row["id"])] = row
        with jsonl.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    for q in qs:
        base = {"id": q["id"], "domain": q["domain"]}
        # ① 재작성 없이 원문으로만 검색
        if ("search", "-", q["id"]) not in done:
            save({"stage": "search", "model": "-", **base, **search_row(s.search(q["question"]), q)})
        # ② 재작성 + 검색
        key = ("rewrite", config.REWRITE_MODEL, q["id"])
        if key not in done and args.skip_rewrite:
            continue
        if key not in done:
            try:
                rw = llm.rewrite(q["question"])
                res = s.search_many([(q["question"], None), (rw.query, rw.domains)], law_terms=rw.terms)
                save({"stage": "rewrite", "model": config.REWRITE_MODEL, **base, "rewrite": rw.query,
                      "domains": rw.domains, "terms": rw.terms, "domain_ok": q["domain"] in rw.domains, **llm.usage[-1],
                      **search_row(res, q)})
            except Exception as e:
                print(f"❌ ② {q['id']} {type(e).__name__}: {str(e)[:150]}")
                continue
            time.sleep(args.sleep)
        rw_row = done[key]
        print(f"✅ {q['id']} ①② 완료")
        # ③ 답변 (②의 재작성 결과로 같은 근거를 다시 만든 뒤 모델별 답변)
        todo = [m for m in args.answer_model if ("answer", m, q["id"]) not in done]
        if not todo:
            continue
        res = s.search_many([(q["question"], None), (rw_row["rewrite"], rw_row["domains"])],
                            law_terms=rw_row.get("terms", []))
        precs, laws = res["precedents"], res["laws"]
        sources, allowed = build_sources(precs, laws), allowed_citations(precs, laws)
        for m in todo:
            try:
                ans = llm.answer(q["question"], sources, model=m)
            except Exception as e:
                print(f"❌ ③ {m} {q['id']} {type(e).__name__}: {str(e)[:150]}")
                continue
            removed, bad_tags, texts = [], [], []
            for k, _ in SECTIONS:
                text, bad = substitute_tags(getattr(ans, k), precs, laws)
                cleaned, r = clean_section(text, allowed)
                removed += r
                bad_tags += bad
                texts.append(cleaned)
            body = "\n".join(texts)
            save({"stage": "answer", "model": m, **base, **llm.usage[-1], "removed": len(removed),
                  "removed_sentences": removed, "bad_tags": len(bad_tags),
                  "tags": sum(getattr(ans, k).count("[판례") + getattr(ans, k).count("[조문") for k, _ in SECTIONS),
                  "not_found": len(_NOT_FOUND.findall(body)), "chars": len(body), "body": body})
            print(f"   ③ {m} {q['id']} ({llm.usage[-1]['seconds']}초, 지운 문장 {len(removed)})")
            time.sleep(args.sleep)

    write_report(out.with_suffix(".md"), list(done.values()), qs)
    print(f"💾 저장: {jsonl}, {out.with_suffix('.md')}")


def write_report(path: Path, rows: list[dict], qs: list[dict]) -> None:
    domains = list(dict.fromkeys(q["domain"] for q in qs))
    lines = ["# 평가 결과", "", f"문항 {len(qs)}개. 정답 기준: eval/questions.md", "",
             "## ①② 검색 (적중률 %)", "",
             "| 범위 | ① 조문 엄격 | ① 조문 완화 | ① 판례 | ② 조문 엄격 | ② 조문 완화 | ② 판례 | ② 분야 분류 |",
             "|---|---|---|---|---|---|---|---|"]
    keys = ["law_strict", "law_loose", "prec_hit"]
    for scope in ["전체"] + domains:
        sel = [r for r in rows if scope == "전체" or r["domain"] == scope]
        a = summarize([r for r in sel if r["stage"] == "search"], keys)
        b = summarize([r for r in sel if r["stage"] == "rewrite"], keys + ["domain_ok"])
        lines.append(f"| {scope} | " + " | ".join(str(a.get(k, "-")) for k in keys) + " | "
                     + " | ".join(str(b.get(k, "-")) for k in keys + ["domain_ok"]) + " |")
    lines += ["", "## ③ 답변 (문항당 평균)", "",
              "| 모델 | 문항 | 지운 문장 | 범위 밖 태그 | 태그 | '확인되지 않음' 문장 | 글자 수 | 시간(초) | 입력 토큰 | 출력 토큰 | 생각 토큰 |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    akeys = ["removed", "bad_tags", "tags", "not_found", "chars", "seconds", "prompt_tokens", "output_tokens", "thoughts_tokens"]
    for m in dict.fromkeys(r["model"] for r in rows if r["stage"] == "answer"):
        sel = [r for r in rows if r["stage"] == "answer" and r["model"] == m]
        a = summarize(sel, akeys)
        lines.append(f"| {m} | {len(sel)} | " + " | ".join(str(a.get(k, "-")) for k in akeys) + " |")
    lines += ["", "## 문항별 (① → ② 조문 엄격 / 판례)", "", "| ID | 분야 | ① 조문 | ② 조문 | ① 판례 | ② 판례 | ② 상위 조문 |", "|---|---|---|---|---|---|---|"]
    by = {(r["stage"], r["id"]): r for r in rows if r["stage"] in ("search", "rewrite")}
    mark = lambda v: "O" if v else "X"
    for q in qs:
        a, b = by.get(("search", q["id"])), by.get(("rewrite", q["id"]))
        if a and b:
            lines.append(f"| {q['id']} | {q['domain']} | {mark(a['law_strict'])} | {mark(b['law_strict'])} | "
                         f"{mark(a['prec_hit'])} | {mark(b['prec_hit'])} | {', '.join(b['laws'])} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
