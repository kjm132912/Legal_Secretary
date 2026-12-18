"""검색 색인 만들기: data/processed → data/index/{law,prec}/

    python index.py               # 조문·판례 모두 (판례 임베딩은 GPU 기준 약 35분)
    python index.py --only law    # 조문만 (1분 이내, 동작 확인용)
    python index.py --rebuild     # 이어받기 무시하고 처음부터

만들어지는 파일 (종류별 폴더마다)
    chunks.jsonl   청크 텍스트 + 메타데이터 (n번째 줄 = FAISS·BM25의 n번 문서)
    tokens.jsonl   BM25용 형태소 토큰
    emb.faiss      임베딩 벡터 (코사인 유사도용 내적 색인)
    parts/         임베딩 중간 저장 (중간에 끊겨도 다시 실행하면 이어서 계산)
    manifest.json  모델·청크 설정 기록 (설정이 바뀌면 자동으로 처음부터 다시 계산)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

import config
from chunker import article_chunks, precedent_chunks
from collect import read_jsonl, write_jsonl
from search import INDEX_DIR, get_kiwi, get_model, tokens_from_morphs

PROCESSED = Path(__file__).parent / "data" / "processed"
PART_SIZE = 20_000   # 임베딩 중간 저장 단위 (청크 수)


def build_chunks(kind: str) -> list[dict]:
    if kind == "law":
        rows = read_jsonl(PROCESSED / "law_articles.jsonl")
        return [c for a in rows for c in article_chunks(a, config.CHUNK_MAX_CHARS)]
    rows = read_jsonl(PROCESSED / "precedents.jsonl")
    return [c for p in rows for c in precedent_chunks(
        p, config.CHUNK_MAX_CHARS, config.CHUNK_OVERLAP, config.FULLTEXT_MAX_CHUNKS)]


def manifest_for(chunks: list[dict]) -> dict:
    """청크 내용과 모델이 같으면 같은 값 → 중간 저장분을 재사용해도 되는지 판단."""
    h = hashlib.sha1()
    for c in chunks:
        h.update(c["chunk_id"].encode())
        h.update(c["text"].encode())
    return {"model": config.EMBED_MODEL, "n_chunks": len(chunks), "chunks_sha1": h.hexdigest()}


def tokenize_all(chunks: list[dict]) -> list[list[str]]:
    texts = [c["text"] for c in chunks]
    out = []
    for n, (text, toks) in enumerate(zip(texts, get_kiwi().tokenize(texts)), 1):
        out.append(tokens_from_morphs(((t.form, t.tag) for t in toks), text))
        if n % 10_000 == 0 or n == len(texts):
            sys.stdout.write(f"\r  형태소 분석 {n:,}/{len(texts):,}")
            sys.stdout.flush()
    print()
    return out


def embed_all(chunks: list[dict], parts_dir: Path):
    import numpy as np
    parts_dir.mkdir(parents=True, exist_ok=True)
    model = get_model()
    n_parts = (len(chunks) + PART_SIZE - 1) // PART_SIZE
    for p in range(n_parts):
        path = parts_dir / f"{p:04d}.npy"
        if path.exists():
            print(f"  ⏭️  임베딩 {p + 1}/{n_parts}: 이미 계산됨")
            continue
        texts = [c["text"] for c in chunks[p * PART_SIZE:(p + 1) * PART_SIZE]]
        print(f"  🧮 임베딩 {p + 1}/{n_parts} ({len(texts):,}개)")
        vec = model.encode(texts, batch_size=config.EMBED_BATCH, normalize_embeddings=True,
                           show_progress_bar=True, convert_to_numpy=True)
        np.save(path, vec.astype("float32"))
    return np.concatenate([np.load(parts_dir / f"{p:04d}.npy") for p in range(n_parts)])


def build_index(kind: str, rebuild: bool) -> None:
    import faiss
    out = INDEX_DIR / kind
    print(f"\n■ {'조문' if kind == 'law' else '판례'} 색인")
    chunks = build_chunks(kind)
    print(f"  ✂️  청크 {len(chunks):,}개")
    manifest = manifest_for(chunks)
    old = json.loads((out / "manifest.json").read_text(encoding="utf-8")) if (out / "manifest.json").exists() else None
    if (rebuild or old != manifest) and (out / "parts").exists():
        print("  🔄 청크·모델이 바뀌어 임베딩을 처음부터 다시 계산합니다")
        shutil.rmtree(out / "parts")          # data/index 아래의 생성물만 지움 (data/raw는 건드리지 않음)
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    write_jsonl(out / "chunks.jsonl", chunks)
    tokens = tokenize_all(chunks)
    with (out / "tokens.jsonl").open("w", encoding="utf-8") as f:
        for t in tokens:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")

    vec = embed_all(chunks, out / "parts")
    idx = faiss.IndexFlatIP(vec.shape[1])     # 정규화된 벡터의 내적 = 코사인 유사도
    idx.add(vec)
    faiss.write_index(idx, str(out / "emb.faiss"))
    print(f"  ✅ {out} (벡터 {idx.ntotal:,}개)")


def main() -> None:
    ap = argparse.ArgumentParser(description="검색 색인 만들기")
    ap.add_argument("--only", choices=["law", "prec"], help="한 종류만 만들기")
    ap.add_argument("--rebuild", action="store_true", help="중간 저장분을 무시하고 처음부터")
    args = ap.parse_args()
    for kind in ([args.only] if args.only else ["law", "prec"]):
        build_index(kind, args.rebuild)


if __name__ == "__main__":
    main()
