"""법령·판례 수집기.

사용법:
    export LAW_OC=발급받은_인증값        # Windows PowerShell: $env:LAW_OC="..."
    python collect.py check              # 인증값이 동작하는지 확인
    python collect.py laws               # 법령 본문 → data/processed/law_articles.jsonl
    python collect.py precs              # 판례 목록+본문 → data/processed/precedents.jsonl
    python collect.py all                # 위 두 개 모두 (전체 분야)
    python collect.py all -d 임대차       # 특정 분야만 (-d 여러 번 가능)
    python collect.py build              # 네트워크 없이 data/raw → data/processed 재생성 (파서 수정 후)
    python collect.py domains            # 분야 목록
    python collect.py stats              # 수집 현황 (분야별)
    python collect.py procedure          # 절차법 → data/processed/procedure_articles.jsonl (AI 판단 전용, 검색 색인에는 안 들어감)

중간에 끊겨도 다시 실행하면 이미 받은 판례는 건너뜁니다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import config
from lawapi import SERVICE_URL, LawAPI, LawAPIError, parse_law_articles, parse_prec_detail

ROOT = Path(__file__).parent / "data"
RAW = ROOT / "raw"
OUT = ROOT / "processed"


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def progress(i: int, n: int, label: str) -> None:
    sys.stdout.write(f"\r  {label} {i}/{n}")
    sys.stdout.flush()
    if i == n:
        sys.stdout.write("\n")


# ── check ─────────────────────────────────────────────
def cmd_check(api: LawAPI) -> None:
    total, items = api.search_precedents(query="임대차", display=1)
    print(f"✅ 인증 성공 — '임대차' 판례 검색 결과 {total:,}건")
    if items:
        print(f"   예시: {items[0]['case_no']} {items[0]['case_name']}")


# ── laws ──────────────────────────────────────────────
def pick_law(cands: list[dict], name: str) -> dict | None:
    exact = [c for c in cands if c["name"].replace(" ", "") == name.replace(" ", "")]
    current = [c for c in exact if "현행" in c["status"]] or exact
    return current[0] if current else None


def law_domains() -> dict[str, list[str]]:
    """법령명 → 그 법령을 쓰는 분야 목록 (전체 설정 기준)."""
    m: dict[str, list[str]] = {}
    for dom, cfg in config.DOMAINS.items():
        for law in cfg["laws"]:
            m.setdefault(law, []).append(dom)
    return m


def cmd_laws(api: LawAPI, domains: list[str], refresh: bool) -> None:
    wanted = {law for d in domains for law in config.DOMAINS[d]["laws"]}
    download_laws(api, sorted(wanted), RAW / "laws", refresh)
    build_law_articles()


def download_laws(api: LawAPI, names: list[str], folder: Path, refresh: bool) -> None:
    """법령 본문 원본을 folder/<법령명>.json으로 받는다. 이미 받은 법령은 건너뛴다."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        path = folder / f"{name}.json"
        if path.exists() and not refresh:
            print(f"⏭️  {name}: 이미 받음 (새로 받으려면 --refresh)")
            continue
        try:
            hit = pick_law(api.search_laws(name), name)
            if not hit:
                print(f"⚠️  '{name}' 법령을 찾지 못함 — config.py의 법령명을 확인하세요")
                continue
            raw = api.get_law_raw(hit["mst"])
            meta, arts = parse_law_articles(raw)
            path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            print(f"📘 {meta['name']} (시행 {meta['effective']}) — 조문 {len(arts)}개")
        except LawAPIError as e:
            print(f"❌ {name}: {e}")


def keep_articles(arts: list[dict], only: tuple[str, ...] | None) -> list[dict]:
    """only가 있으면 그 조문(예: '제5조의11')만 남긴다. 없으면 전부."""
    return [a for a in arts if a["article"] in only] if only else arts


def build_law_articles() -> None:
    """받아 둔 모든 법령 원본 → law_articles.jsonl (분야 태그 포함)."""
    tags = law_domains()
    rows: list[dict] = []
    for f in sorted((RAW / "laws").glob("*.json")):
        _, arts = parse_law_articles(json.loads(f.read_text(encoding="utf-8")))
        arts = keep_articles(arts, config.LAW_ARTICLE_ONLY.get(f.stem))
        for a in arts:
            a["domains"] = tags.get(f.stem, [])
        rows.extend(arts)
    write_jsonl(OUT / "law_articles.jsonl", rows)
    print(f"→ {OUT / 'law_articles.jsonl'} ({len(rows)}개 조문)")


# ── precs ─────────────────────────────────────────────
def procedure_rows(law: str, arts: list[dict]) -> list[dict]:
    """절차법 조문 중 config.PROCEDURE_ARTICLES에 고른 것만 남기고 붙일 분야를 태그한다."""
    domains = config.PROCEDURE_DOMAINS.get(law, list(config.DOMAINS))
    return [{**a, "domains": domains} for a in keep_articles(arts, config.PROCEDURE_ARTICLES.get(law, ()))]


def build_procedure_articles() -> None:
    """받아 둔 절차법 원본 → procedure_articles.jsonl (AI 판단 전용, 검색 색인에는 넣지 않는다)."""
    rows: list[dict] = []
    for f in sorted((RAW / "procedure_laws").glob("*.json")):
        _, arts = parse_law_articles(json.loads(f.read_text(encoding="utf-8")))
        rows.extend(procedure_rows(f.stem, arts))
    write_jsonl(OUT / "procedure_articles.jsonl", rows)
    print(f"→ {OUT / 'procedure_articles.jsonl'} ({len(rows)}개 조문)")


def search_jobs(cfg: dict) -> list[tuple[str, dict]]:
    """분야 설정 → 판례 목록 검색 작업 [(종류, search_precedents 인자)]."""
    sup = cfg.get("supreme_only", False)
    jobs = [("참조법령", {"ref_law": law}) for law in cfg["ref_laws"]]
    jobs += [("본문키워드", {"query": kw, "search": 2, "supreme_only": sup})
             for kw in cfg["keywords"]]
    jobs += [("본문키워드(대법원)", {"query": kw, "search": 2, "supreme_only": True})
             for kw in cfg.get("keywords_supreme", [])]
    return jobs


def collect_index(api: LawAPI, domains: list[str]) -> dict[str, dict]:
    index: dict[str, dict] = {r["id"]: r for r in read_jsonl(RAW / "prec_index.jsonl")}
    for dom in domains:
        jobs = search_jobs(config.DOMAINS[dom])
        for kind, kw in jobs:
            label = kw.get("ref_law") or kw.get("query")
            before = len(index)
            try:
                for it in api.iter_precedents(limit=config.MAX_PREC_PER_QUERY, **kw):
                    row = index.setdefault(it["id"], {**it, "domains": [], "matched": []})
                    row.setdefault("domains", [])
                    row.setdefault("matched", [])
                    if dom not in row["domains"]:
                        row["domains"].append(dom)
                    if label not in row["matched"]:
                        row["matched"].append(label)
            except LawAPIError as e:
                print(f"❌ [{dom}/{kind}] {label}: {e}")
            print(f"🔎 [{dom}/{kind}] {label}: 신규 {len(index) - before}건 (누적 {len(index)})")
        write_jsonl(RAW / "prec_index.jsonl", list(index.values()))  # 분야마다 저장
    return index


def cmd_precs(api: LawAPI, domains: list[str]) -> None:
    index = collect_index(api, domains)
    cache = RAW / "prec"
    cache.mkdir(parents=True, exist_ok=True)
    todo = [i for i, r in index.items()
            if set(r.get("domains", [])) & set(domains) and not (cache / f"{i}.json").exists()]
    print(f"📥 판례 본문 다운로드: {len(todo)}건")
    failed = 0
    for n, pid in enumerate(todo, 1):
        try:
            raw = api._get(SERVICE_URL, {"target": "prec", "ID": pid})
            parse_prec_detail(raw)  # 본문 유효성 확인
            (cache / f"{pid}.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        except LawAPIError:
            failed += 1
        progress(n, len(todo), "본문")
    build_precedents()
    if failed:
        print(f"⚠️  본문을 받지 못한 판례 {failed}건 (HTML 전용 출처 등) — 제외됨")


def build_precedents() -> None:
    index = {r["id"]: r for r in read_jsonl(RAW / "prec_index.jsonl")}
    rows = []
    for f in sorted((RAW / "prec").glob("*.json")):
        try:
            row = parse_prec_detail(json.loads(f.read_text(encoding="utf-8")))
        except (LawAPIError, json.JSONDecodeError):
            continue
        meta = index.get(row["id"], {})
        row["domains"] = meta.get("domains", [])
        row["matched"] = meta.get("matched", [])  # 어떤 키워드/참조법령으로 수집됐는지
        rows.append(row)
    deduped = dedupe_precedents(rows)
    deduped.sort(key=lambda r: r["date"], reverse=True)
    write_jsonl(OUT / "precedents.jsonl", deduped)
    print(f"→ {OUT / 'precedents.jsonl'} ({len(deduped)}건, 중복 {len(rows) - len(deduped)}건 제거)")


def dedupe_precedents(rows: list[dict]) -> list[dict]:
    """같은 사건이 다른 일련번호로 중복 등록된 경우(사건번호+법원 동일) 하나만 남긴다.

    요지·전문이 더 긴 쪽을 남기고, 분야·수집조건(domains, matched)은 합친다.
    """
    best: dict[tuple[str, str], dict] = {}
    for r in rows:
        key = (r["case_no"], r["court"])
        cur = best.get(key)
        if cur is None:
            best[key] = r
            continue
        keep, drop = (r, cur) if _richness(r) > _richness(cur) else (cur, r)
        for f in ("domains", "matched"):
            keep[f] = keep.get(f, []) + [x for x in drop.get(f, []) if x not in keep.get(f, [])]
        best[key] = keep
    return list(best.values())


def _richness(r: dict) -> tuple[int, int]:
    return len(r.get("summary", "")), len(r.get("full_text", ""))


# ── stats ─────────────────────────────────────────────
def cmd_stats() -> None:
    arts = read_jsonl(OUT / "law_articles.jsonl")
    precs = read_jsonl(OUT / "precedents.jsonl")
    by_law: dict[str, int] = {}
    for a in arts:
        by_law[a["law_name"]] = by_law.get(a["law_name"], 0) + 1
    print(f"법령 조문 {len(arts)}개")
    for k, v in by_law.items():
        print(f"  - {k}: {v}")
    by_court: dict[str, int] = {}
    for p in precs:
        by_court[p["court"] or "(미상)"] = by_court.get(p["court"] or "(미상)", 0) + 1
    print(f"판례 {len(precs)}건 (요지 있음 {sum(1 for p in precs if p['summary'])}건)")
    by_dom: dict[str, int] = {}
    for p in precs:
        for d in p.get("domains", []):
            by_dom[d] = by_dom.get(d, 0) + 1
    print("  [분야별]")
    for k, v in by_dom.items():
        print(f"  - {k}: {v}")
    print("  [법원별]")
    for k, v in sorted(by_court.items(), key=lambda x: -x[1])[:8]:
        print(f"  - {k}: {v}")


def main() -> None:
    ap = argparse.ArgumentParser(description="국가법령정보 법령·판례 수집기")
    ap.add_argument("cmd", choices=["check", "domains", "laws", "precs", "all", "build", "stats", "procedure"])
    ap.add_argument("-d", "--domain", action="append",
                    help="수집할 분야 (여러 번 지정 가능, 생략 시 전체). 예: -d 임대차 -d '지인 간 돈거래'")
    ap.add_argument("--refresh", action="store_true", help="이미 받은 법령도 다시 받기 (법 개정 반영)")
    args = ap.parse_args()
    if args.cmd == "stats":
        return cmd_stats()
    if args.cmd == "build":   # 네트워크 없이 data/raw → data/processed 재생성 (파서 수정 후)
        build_law_articles()
        build_precedents()
        if (RAW / "procedure_laws").exists():
            build_procedure_articles()
        return
    if args.cmd == "domains":
        for d, c in config.DOMAINS.items():
            print(f"- {d}: 법령 {len(c['laws'])}개, 참조법령 {len(c['ref_laws'])}개, 키워드 {len(c['keywords'])}개")
        return
    domains = args.domain or list(config.DOMAINS)
    unknown = [d for d in domains if d not in config.DOMAINS]
    if unknown:
        sys.exit(f"❌ 없는 분야: {unknown} — python collect.py domains 로 목록 확인")
    api = LawAPI(os.environ.get("LAW_OC", ""), interval=config.REQUEST_INTERVAL)
    try:
        if args.cmd == "check":
            cmd_check(api)
        if args.cmd in ("laws", "all"):
            cmd_laws(api, domains, args.refresh)
        if args.cmd in ("precs", "all"):
            cmd_precs(api, domains)
        if args.cmd == "procedure":
            download_laws(api, config.PROCEDURE_LAWS, RAW / "procedure_laws", args.refresh)
            build_procedure_articles()
    except LawAPIError as e:
        print(f"❌ {e}")
        print("   인증값(OC)과 open.law.go.kr에 등록한 IP/도메인을 확인하세요.")
        sys.exit(1)


if __name__ == "__main__":
    main()
