"""검색 순수 로직 테스트 (모델·색인 없이)."""
from __future__ import annotations

from search import group_by_doc, passes_filter, rrf_fuse, tokens_from_morphs


def test_tokens_keep_content_words_and_case_no() -> None:
    morphs = [("임차", "NNG"), ("권", "XSN"), ("을", "JKO"), ("신청", "NNG"), ("하", "XSV"),
              ("2008", "SN"), ("다", "NNG"), ("43976", "SN"), ("돌려주", "VV"), ("어요", "EF")]
    toks = tokens_from_morphs(morphs, "임차권을 신청 2008다43976 돌려줘요")
    assert "을" not in toks and "어요" not in toks
    assert {"임차", "신청", "돌려주"} <= set(toks)
    assert "2008다43976" in toks


def test_rrf_rewards_agreement() -> None:
    fused = dict(rrf_fuse([[1, 2, 3], [3, 1, 4]], k=60))
    assert fused[1] > fused[3] > fused[2]      # 1: 1등+2등, 3: 3등+1등, 2: 2등만
    assert fused[4] < fused[2]
    assert abs(fused[1] - (1 / 61 + 1 / 62)) < 1e-12


def test_passes_filter() -> None:
    c = {"domains": ["임대차"], "case_type": "민사"}
    assert passes_filter(c, None, ["세무"])
    assert passes_filter(c, ["임대차", "교통사고"], ["세무"])
    assert not passes_filter(c, ["교통사고"], ["세무"])
    assert not passes_filter({"domains": ["임대차"], "case_type": "세무"}, None, ["세무"])
    assert passes_filter({"domains": ["임대차"]}, None, ["세무"])        # 조문(case_type 없음)


def test_group_by_doc() -> None:
    chunks = [
        {"chunk_id": "a1", "doc_id": "A", "section": "summary", "text": "a1", "case_no": "1"},
        {"chunk_id": "b1", "doc_id": "B", "section": "summary", "text": "b1", "case_no": "2"},
        {"chunk_id": "a2", "doc_id": "A", "section": "holding", "text": "a2", "case_no": "1"},
        {"chunk_id": "a3", "doc_id": "A", "section": "holding", "text": "a3", "case_no": "1"},
        {"chunk_id": "c1", "doc_id": "C", "section": "summary", "text": "c1", "case_no": "3"},
    ]
    docs = group_by_doc([(0, .9), (1, .8), (2, .7), (3, .6), (4, .5)], chunks, top_k=2)
    assert [d["doc_id"] for d in docs] == ["A", "B"]           # C는 top_k 밖
    assert [c["text"] for c in docs[0]["chunks"]] == ["a1", "a2"]   # 문서당 최대 2청크
    assert docs[0]["score"] == .9 and "text" not in docs[0]


def test_weight_and_dedupe() -> None:
    from search import dedupe_text, weight_sections
    chunks = [
        {"doc_id": "A", "section": "full_text", "text": "같은 전문"},
        {"doc_id": "B", "section": "full_text", "text": "같은 전문"},     # 1·2심 같은 본문
        {"doc_id": "C", "section": "summary", "text": "요지"},
    ]
    fused = weight_sections([(0, 1.0), (1, 0.9), (2, 0.5)], chunks, {"full_text": 0.4})
    assert [i for i, _ in fused] == [2, 0, 1]                 # 요지 0.5 > 전문 0.4, 0.36
    assert abs(dict(fused)[0] - 0.4) < 1e-12
    assert [i for i, _ in dedupe_text(fused, chunks)] == [2, 0]


def test_parse_ref_articles() -> None:
    from search import parse_ref_articles
    text = ("[1] 주택임대차보호법 제6조의3 제1항 제8호, 제5항, 민사소송법 제288조[증명책임] / "
            "[2] 자동차손해배상 보장법 시행령 제3조 제1항 제1호, 제2호, 제2항 제1호, 제7조")
    assert parse_ref_articles(text) == [
        "주택임대차보호법 제6조의3", "민사소송법 제288조",
        "자동차손해배상 보장법 시행령 제3조", "자동차손해배상 보장법 시행령 제7조"]
    assert parse_ref_articles("") == []
    assert parse_ref_articles(None) == []


def test_ref_ranking() -> None:
    from search import ref_ranking
    refs = {"P1": "민법 제750조, 제751조", "P2": "민법 제751조, 형법 제260조", "P3": "형법 제999조"}
    first_chunk = {"민법 제750조": 10, "민법 제751조": 11, "형법 제260조": 12}
    # 751조는 두 판례가 인용 → 1등. 같은 횟수면 먼저 나온 순서. 색인에 없는 조문은 제외
    assert ref_ranking(["P1", "P2", "P3"], refs, first_chunk) == [11, 10, 12]
