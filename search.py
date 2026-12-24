"""하이브리드 검색 (KR-SBERT 임베딩 + BM25 → RRF로 합산).

사용법:
    python search.py "전세 계약이 끝났는데 집주인이 보증금을 안 돌려줘요"
    python search.py "층간소음 때문에 윗집에 항의하다 다퉜어요" -d 이웃·생활 -d 폭행·시비

색인은 먼저 만들어야 합니다: python index.py
"""
from __future__ import annotations

import argparse
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

import config

INDEX_DIR = Path(__file__).parent / "data" / "index"
PRECEDENTS = Path(__file__).parent / "data" / "processed" / "precedents.jsonl"

# BM25에 쓰는 품사: 일반·고유명사, 수사, 외국어·한자·숫자, 어근, 동사·형용사 어간
_KEEP_TAGS = {"NNG", "NNP", "NR", "SL", "SH", "SN", "XR", "VV", "VA"}
_CASE_NO = re.compile(r"\d{2,4}[가-힣]{1,3}\d+")   # 사건번호 (예: 2008다43976) — 형태소 분석기가 쪼개므로 따로 추출


# ── 순수 로직 ─────────────────────────────────────────
def tokens_from_morphs(morphs: Iterable[tuple[str, str]], text: str) -> list[str]:
    """형태소 (형태, 품사) 목록 → BM25 토큰. 사건번호는 통째로 한 토큰 추가."""
    toks = [form for form, tag in morphs if tag in _KEEP_TAGS]
    return toks + _CASE_NO.findall(text)


def rrf_fuse(rankings: list[list[int]], k: int = config.RRF_K) -> list[tuple[int, float]]:
    """여러 순위 목록(청크 번호, 1등부터)을 RRF로 합친다. 점수 = Σ 1/(k + 순위)."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking, 1):
            scores[idx] = scores.get(idx, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda x: -x[1])


def weight_sections(fused: list[tuple[int, float]], chunks: list[dict],
                    weights: dict[str, float]) -> list[tuple[int, float]]:
    """청크 종류(section)별 배율을 곱하고 다시 정렬한다. 배율이 없는 종류는 1."""
    out = [(i, s * weights.get(chunks[i]["section"], 1.0)) for i, s in fused]
    return sorted(out, key=lambda x: -x[1])


def dedupe_text(fused: list[tuple[int, float]], chunks: list[dict]) -> list[tuple[int, float]]:
    """본문이 같은 청크(1·2심이 같은 전문을 가진 경우 등)는 점수가 가장 높은 하나만 남긴다."""
    seen: set[str] = set()
    out = []
    for i, s in fused:
        if chunks[i]["text"] not in seen:
            seen.add(chunks[i]["text"])
            out.append((i, s))
    return out


_REF_LAW = re.compile(r"^(?:(.+?)\s+)?(제\d+조(?:의\d+)?)")


def parse_ref_articles(text: str | None) -> list[str]:
    """참조조문 문자열 → '법령명 제N조' 목록 (순서 유지, 중복 제거).

    '[1] 민법 제750조, 제751조 제1항 / [2] ...' 처럼 법령명이 생략되면 앞 법령명을 이어 쓴다.
    """
    out: list[str] = []
    law = ""
    for part in re.split(r"\s*/\s*", text or ""):
        for tok in re.sub(r"\[\d+\]", "", part).split(","):
            m = _REF_LAW.match(tok.strip())
            if not m:
                continue                    # '제2항 제1호'처럼 조 없이 항·호만 있는 조각
            law = m.group(1) or law
            cit = f"{law} {m.group(2)}"
            if law and cit not in out:
                out.append(cit)
    return out


def ref_ranking(prec_ids: list[str], refs: dict[str, str | None],
                first_chunk: dict[str, int]) -> list[int]:
    """상위 판례들이 인용한 조문 → 조문 청크 순위. 인용한 판례 수가 많은 순, 같으면 먼저 나온 순."""
    count: dict[str, int] = {}
    for pid in prec_ids:
        for cit in parse_ref_articles(refs.get(pid)):
            if cit in first_chunk:
                count[cit] = count.get(cit, 0) + 1
    ranked = sorted(count, key=lambda c: -count[c])     # sorted는 안정 정렬 → 동점은 등장 순서 유지
    return [first_chunk[c] for c in ranked]


def passes_filter(chunk: dict, domains: list[str] | None, exclude_case_types: Iterable[str]) -> bool:
    if domains and not set(chunk.get("domains") or []) & set(domains):
        return False
    return chunk.get("case_type") not in set(exclude_case_types)


def group_by_doc(fused: list[tuple[int, float]], chunks: list[dict], top_k: int,
                 max_chunks: int = 2) -> list[dict]:
    """청크 순위 → 문서(판례·조문) 순위. 문서 점수 = 가장 높은 청크 점수. 문서마다 상위 청크 max_chunks개 첨부."""
    docs: dict[str, dict] = {}
    for idx, score in fused:
        c = chunks[idx]
        d = docs.get(c["doc_id"])
        if d is None:
            if len(docs) >= top_k:
                continue
            meta = {k: v for k, v in c.items() if k not in ("chunk_id", "text", "section")}
            d = docs[c["doc_id"]] = {**meta, "score": score, "chunks": []}
        if len(d["chunks"]) < max_chunks:
            d["chunks"].append({"section": c["section"], "text": c["text"], "score": score})
    return list(docs.values())


_ITEM_START = re.compile(r"^\[\d+\]")


def join_doc(chunks: list[dict]) -> dict[str, str]:
    """같은 문서의 청크(색인 순서) → 종류별 전체 글. 화면에서 잘리지 않은 원문을 보여 주기 위해 쓴다.

    요지의 [1], [2] 항목은 새 문단으로 시작한다. 조문의 두 번째 조각부터 붙은 머리말(chunker.article_chunks)은 뗀다.
    """
    out: dict[str, str] = {}
    for n, c in enumerate(chunks):
        text = c["text"]
        if c["section"] == "article" and n > 0:
            head = f"{c['citation']}({c['title']}) " if c.get("title") else f"{c['citation']} "
            text = text.removeprefix(head)
        prev = out.get(c["section"])
        if prev is None:
            out[c["section"]] = text
        else:
            out[c["section"]] = f"{prev}\n\n{text}" if _ITEM_START.match(text) else f"{prev} {text}"
    return out


# ── 모델·색인 로딩 ─────────────────────────────────────
@lru_cache(maxsize=1)
def get_kiwi() -> Any:
    from kiwipiepy import Kiwi
    return Kiwi()


def tokenize(text: str) -> list[str]:
    return tokens_from_morphs(((t.form, t.tag) for t in get_kiwi().tokenize(text)), text)


@lru_cache(maxsize=1)
def get_model() -> Any:
    import torch
    from sentence_transformers import SentenceTransformer
    # GPU가 없는 서버(배포용)에서는 CPU로 돌린다
    device = config.EMBED_DEVICE if torch.cuda.is_available() else "cpu"
    return SentenceTransformer(config.EMBED_MODEL, device=device)


def load_prec_refs(path: Path) -> dict[str, str | None]:
    """판례 id → 참조조문 문자열. 전문은 버리고 이 필드만 남긴다."""
    with path.open(encoding="utf-8") as f:
        return {p["id"]: p.get("ref_articles") for p in map(json.loads, f)}


class SparseBM25:
    """rank_bm25.BM25Okapi와 같은 점수를 희소행렬 곱 한 번으로 계산한다.

    BM25Okapi.get_scores는 질문 단어마다 모든 문서를 파이썬으로 돌아 판례 21만 청크에서 1회 약 0.6초가 걸렸다.
    문서×단어 가중치 idf·tf(k1+1)/(tf+k1(1-b+b·dl/avgdl))를 미리 계산해 두면 점수 = 가중치 행렬 × 질문 단어 수.
    """

    def __init__(self, corpus: list[list[str]], k1: float = 1.5, b: float = 0.75, epsilon: float = 0.25):
        import math
        import numpy as np
        from scipy.sparse import csr_matrix
        self.vocab: dict[str, int] = {}
        rows, cols, tfs, doc_len = [], [], [], []
        for d, doc in enumerate(corpus):
            doc_len.append(len(doc))
            freqs: dict[int, int] = {}
            for w in doc:
                j = self.vocab.setdefault(w, len(self.vocab))
                freqs[j] = freqs.get(j, 0) + 1
            rows += [d] * len(freqs)
            cols += freqs.keys()
            tfs += freqs.values()
        n = len(corpus)
        rows, cols, tf = np.array(rows), np.array(cols), np.array(tfs, dtype=float)
        df = np.bincount(cols, minlength=len(self.vocab))
        # idf: 음수(절반 넘는 문서에 나오는 단어)는 epsilon × 평균 idf로 (BM25Okapi와 같음)
        idf = np.array([math.log(n - f + 0.5) - math.log(f + 0.5) for f in df])
        idf[idf < 0] = epsilon * idf.mean()
        dl = np.array(doc_len, dtype=float)
        norm = k1 * (1 - b + b * dl / dl.mean())
        w = idf[cols] * tf * (k1 + 1) / (tf + norm[rows])
        self.weights = csr_matrix((w, (rows, cols)), shape=(n, len(self.vocab))).tocsc()

    def get_scores(self, query: list[str]):
        import numpy as np
        ids = [self.vocab[q] for q in query if q in self.vocab]   # 같은 단어가 여러 번 나오면 그만큼 더한다
        if not ids:
            return np.zeros(self.weights.shape[0])
        uniq, cnt = np.unique(ids, return_counts=True)
        return self.weights[:, uniq] @ cnt.astype(float)


class SubIndex:
    """판례 또는 조문 한 종류의 색인 (청크 메타 + FAISS + BM25)."""

    def __init__(self, path: Path):
        import faiss
        if not (path / "emb.faiss").exists():
            raise FileNotFoundError(f"색인이 없습니다: {path} — 먼저 python index.py 를 실행하세요")
        with (path / "chunks.jsonl").open(encoding="utf-8") as f:
            self.chunks = [json.loads(l) for l in f]
        self.faiss = faiss.read_index(str(path / "emb.faiss"))
        with (path / "tokens.jsonl").open(encoding="utf-8") as f:
            self.bm25 = SparseBM25([json.loads(l) for l in f])
        self.doc_chunks: dict[str, list[int]] = {}      # 문서 → 청크 번호 (화면에 전체 글을 보여 줄 때)
        for i, c in enumerate(self.chunks):
            self.doc_chunks.setdefault(c["doc_id"], []).append(i)

    def rank(self, qvec, qtoks: list[str], n: int) -> list[list[int]]:
        import numpy as np
        _, ids = self.faiss.search(qvec, n)
        dense = [int(i) for i in ids[0] if i >= 0]
        scores = self.bm25.get_scores(qtoks)
        top = np.argsort(-scores)[:n]
        sparse = [int(i) for i in top if scores[i] > 0]
        return [dense, sparse]


class Searcher:
    def __init__(self, index_dir: Path = INDEX_DIR):
        print("⏳ 색인 불러오는 중...")
        self.prec = SubIndex(index_dir / "prec")
        self.law = SubIndex(index_dir / "law")
        self.law_first_chunk: dict[str, int] = {}
        for i, c in enumerate(self.law.chunks):
            self.law_first_chunk.setdefault(c["citation"], i)
        self.prec_refs = load_prec_refs(PRECEDENTS)

    def full_doc(self, doc_type: str, doc_id: str) -> dict[str, str]:
        """판례('prec')·조문('law') 한 건의 종류별 전체 글 (검색 결과에는 상위 청크 2개만 붙어 있다)."""
        sub = self.prec if doc_type == "prec" else self.law
        return join_doc([sub.chunks[i] for i in sub.doc_chunks.get(doc_id, [])])

    @staticmethod
    def _rank_docs(sub: SubIndex, rankings: list[list[int]], domains: list[str] | None, k: int) -> list[dict]:
        fused = rrf_fuse(rankings)
        fused = [(i, s) for i, s in fused
                 if passes_filter(sub.chunks[i], domains, config.EXCLUDE_CASE_TYPES)]
        fused = dedupe_text(weight_sections(fused, sub.chunks, config.SECTION_WEIGHT), sub.chunks)
        return group_by_doc(fused, sub.chunks, k)

    def search(self, query: str, domains: list[str] | None = None,
               k_prec: int = config.TOP_K_PREC, k_law: int = config.TOP_K_LAW) -> dict[str, list[dict]]:
        return self.search_many([(query, domains)], k_prec, k_law, domains=domains)

    @staticmethod
    def _rankings(sub: SubIndex, queries: list[tuple[Any, list[str], list[str] | None]]) -> list[list[int]]:
        """질문마다 임베딩·BM25 순위를 구한다. 분야가 지정된 질문은 그 분야 청크만 남긴다."""
        out = []
        for qvec, qtoks, domains in queries:
            for r in sub.rank(qvec, qtoks, config.SEARCH_CANDIDATES):
                out.append([i for i in r if passes_filter(sub.chunks[i], domains, ())] if domains else r)
        return out

    def search_many(self, queries: list[tuple[str, list[str] | None]],
                    k_prec: int = config.TOP_K_PREC, k_law: int = config.TOP_K_LAW,
                    domains: list[str] | None = None, law_terms: Iterable[str] = ()) -> dict[str, list[dict]]:
        """여러 질문(예: 원문 × 전체 분야, 재작성 × 분류 분야)의 순위를 RRF로 합친다.
        domains: 합친 뒤 결과 전체에 거는 분야 필터 (질문별 분야와 별개)
        law_terms: 죄명·제도명(예: 폭행죄, 정당방위). 한 질문으로 묶어 조문 검색에만, 분야 필터 없이 더한다"""
        law_q = ", ".join(law_terms)
        texts = [q for q, _ in queries] + ([law_q] if law_q else [])
        vecs = get_model().encode(texts, normalize_embeddings=True).astype("float32")
        qs = [(vecs[i:i + 1], tokenize(q), d) for i, (q, d) in enumerate(queries)]
        law_qs = qs + ([(vecs[-1:], tokenize(law_q), None)] if law_q else [])
        precs = self._rank_docs(self.prec, self._rankings(self.prec, qs), domains, k_prec)
        for d in precs:                     # 인용 검증에서 판례의 참조조문도 허용하기 위해 붙인다
            d["ref_articles"] = self.prec_refs.get(d["doc_id"])
        # 상위 판례가 인용한 조문을 조문 검색의 순위 목록으로 하나 더한다
        top_ids = [d["doc_id"] for d in precs[:config.REF_BOOST_TOP_PREC]]
        law_rankings = self._rankings(self.law, law_qs)
        law_rankings += [ref_ranking(top_ids, self.prec_refs, self.law_first_chunk)] * config.REF_BOOST_WEIGHT
        laws = self._rank_docs(self.law, law_rankings, domains, k_law)
        return {"precedents": precs, "laws": laws}


# ── CLI ───────────────────────────────────────────────
def print_results(res: dict[str, list[dict]]) -> None:
    print("\n📚 판례")
    for i, d in enumerate(res["precedents"], 1):
        print(f" {i}. {d['case_no']} {d['court']} {d['date']} [{d['case_type']}] {d['case_name'][:40]}"
              f"  (점수 {d['score']:.4f}, 분야 {', '.join(d['domains'])})")
        for c in d["chunks"]:
            print(f"    - [{c['section']}] {c['text'][:150]}")
    print("\n📘 조문")
    for i, d in enumerate(res["laws"], 1):
        print(f" {i}. {d['citation']} {d.get('title', '')}  (점수 {d['score']:.4f})")
        print(f"    - {d['chunks'][0]['text'][:150]}")


def main() -> None:
    ap = argparse.ArgumentParser(description="판례·조문 하이브리드 검색")
    ap.add_argument("query")
    ap.add_argument("-d", "--domain", action="append", help="분야로 좁히기 (여러 번 가능)")
    args = ap.parse_args()
    print_results(Searcher().search(args.query, domains=args.domain))


if __name__ == "__main__":
    main()
