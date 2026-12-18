"""판례·조문 → 검색용 청크(조각). 파일 I/O 없는 순수 로직.

청크 1개 = 임베딩·BM25 검색의 단위. KR-SBERT가 약 300자까지만 읽으므로 그 안으로 자른다.
  - 판례: 판결요지를 [1], [2] 항목 단위로 → 판시사항 → (요지가 없으면) 전문을 문단 단위로
  - 조문: 조문 1개 = 1청크, 길면 항(줄) 단위로 나누고 각 조각 앞에 '법령명 제N조(제목)'를 붙인다
"""
from __future__ import annotations

import re
from typing import Iterator

_NUMBERED = re.compile(r"(?=\[\d+\])")                      # 요지의 [1], [2] 항목 시작
# 문장 경계: '~다.' 뒤, 또는 숫자가 아닌 글자 + '.' 뒤에 한글·괄호가 올 때 ('2008. 3. 21. 법률'은 안 자름), 줄바꿈
_SENT_END = re.compile(r"(?<=[다요음함됨임]\.)\s+|(?<=\D\.)\s+(?=[가-힣\[(【])|\n+")


def split_numbered(text: str) -> list[str]:
    """'[1] 가. [2] 나.' → ['[1] 가.', '[2] 나.']. 번호가 없으면 통째로 1개."""
    return [p.strip() for p in _NUMBERED.split(text) if p.strip()]


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_END.split(text) if s and s.strip()]


def hard_split(text: str, max_chars: int, overlap: int) -> list[str]:
    """문장 하나가 max_chars보다 길 때 자른다. 가능하면 띄어쓰기 위치에서 자르고, overlap만큼 겹치게."""
    out: list[str] = []
    i = 0
    while i < len(text):
        end = min(i + max_chars, len(text))
        if end < len(text):
            sp = text.rfind(" ", i + max_chars // 2, end)   # 너무 짧아지지 않는 범위에서 마지막 공백
            if sp > i:
                end = sp
        out.append(text[i:end].strip())
        if end >= len(text):
            break
        nxt = max(end - overlap, i + 1)
        if overlap:                                          # 겹치는 부분도 단어 시작에서
            sp = text.find(" ", nxt, end)
            nxt = sp + 1 if sp != -1 else nxt
        i = nxt
    return [o for o in out if o]


def pack(text: str, max_chars: int, overlap: int = 0) -> list[str]:
    """문장을 이어 붙여 max_chars 이하 조각으로 만든다. overlap>0이면 직전 조각의 끝부분을 이어 붙인다."""
    pieces: list[str] = []
    for sent in split_sentences(text):
        pieces.extend(hard_split(sent, max_chars, overlap) if len(sent) > max_chars else [sent])
    chunks: list[str] = []
    cur = ""
    for p in pieces:
        if cur and len(cur) + 1 + len(p) > max_chars:
            chunks.append(cur)
            tail = cur[-overlap:] if overlap else ""
            cur = f"{tail} {p}".strip() if tail and len(tail) + 1 + len(p) <= max_chars else p
        else:
            cur = f"{cur} {p}".strip()
    if cur:
        chunks.append(cur)
    return chunks


# ── 판례 ─────────────────────────────────────────────
_PREC_META = ("case_no", "case_name", "court", "date", "case_type", "domains")


def precedent_chunks(p: dict, max_chars: int, overlap: int, fulltext_max: int) -> Iterator[dict]:
    meta = {k: p.get(k) for k in _PREC_META}
    n = 0

    def make(section: str, text: str) -> dict:
        nonlocal n
        n += 1
        return {"chunk_id": f"prec-{p['id']}-{n}", "doc_type": "prec", "doc_id": p["id"],
                "section": section, "text": text, **meta}

    if p.get("summary"):
        for item in split_numbered(p["summary"]):
            for c in pack(item, max_chars):
                yield make("summary", c)
    if p.get("holding"):
        for item in split_numbered(p["holding"]):
            for c in pack(item, max_chars):
                yield make("holding", c)
    if not p.get("summary") and p.get("full_text"):
        for c in pack(p["full_text"], max_chars, overlap)[:fulltext_max]:
            yield make("full_text", c)


# ── 조문 ─────────────────────────────────────────────
def article_chunks(a: dict, max_chars: int) -> Iterator[dict]:
    meta = {"law_name": a["law_name"], "article": a["article"], "title": a.get("title", ""),
            "citation": a["citation"], "domains": a.get("domains", [])}
    head = f"{a['citation']}({a['title']})" if a.get("title") else a["citation"]
    if len(a["text"]) <= max_chars:
        parts = [a["text"]]
    else:
        # 첫 줄(조문 제목·본문 시작)은 머리말과 겹치므로 그대로 두고, 이후 줄(항·호)을 묶는다
        body = pack(a["text"], max_chars - len(head) - 1)
        parts = [body[0]] + [f"{head} {b}" for b in body[1:]]
    for i, t in enumerate(parts, 1):
        yield {"chunk_id": f"law-{a['id']}-{i}", "doc_type": "law", "doc_id": a["id"],
               "section": "article", "text": t, **meta}
