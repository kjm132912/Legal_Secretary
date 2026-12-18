"""청크 나누기 테스트. 예시 문장은 수집된 판결요지·조문에서 가져왔다."""
from __future__ import annotations

from chunker import article_chunks, hard_split, pack, precedent_chunks, split_numbered, split_sentences


def test_split_numbered() -> None:
    assert split_numbered("[1] 가는 나이다. [2] 다는 라이다.") == ["[1] 가는 나이다.", "[2] 다는 라이다."]
    assert split_numbered("번호 없는 요지이다.") == ["번호 없는 요지이다."]


def test_split_sentences_keeps_dates() -> None:
    # 2024다279324 판결요지 일부: 날짜의 마침표에서 자르지 않아야 함
    text = "체계, 2008. 3. 21. 법률 제8964호로 개정된 최저임금법 제6조 제5항이다. 다음 문장이다."
    assert split_sentences(text) == [
        "체계, 2008. 3. 21. 법률 제8964호로 개정된 최저임금법 제6조 제5항이다.", "다음 문장이다."]


def test_hard_split_respects_limit_and_words() -> None:
    text = " ".join(["보증금반환"] * 100)       # 599자, 공백 있음
    parts = hard_split(text, 100, 20)
    assert all(len(p) <= 100 for p in parts)
    assert all(p.split(" ")[0] == "보증금반환" for p in parts)   # 단어 중간에서 시작하지 않음
    assert "".join(parts).replace(" ", "").count("보증금반환") >= 100


def test_hard_split_without_spaces_terminates() -> None:
    parts = hard_split("가" * 250, 100, 30)
    assert all(len(p) <= 100 for p in parts) and len(parts) >= 3


def test_pack_merges_short_sentences() -> None:
    assert pack("가다. 나다. 다다.", 100) == ["가다. 나다. 다다."]
    chunks = pack(" ".join(f"문장{i}이다." for i in range(50)), 60)
    assert all(len(c) <= 60 for c in chunks) and len(chunks) > 1


def _prec(**kw) -> dict:
    base = {"id": "1", "case_no": "2020다1", "case_name": "손해배상", "court": "대법원", "date": "20200101",
            "case_type": "민사", "domains": ["임대차"], "summary": "", "holding": "", "full_text": ""}
    return {**base, **kw}


def test_precedent_uses_summary_not_full_text() -> None:
    cs = list(precedent_chunks(_prec(summary="[1] 요지1이다. [2] 요지2이다.", holding="판시이다.",
                                     full_text="전문이다."), 300, 50, 40))
    assert [c["section"] for c in cs] == ["summary", "summary", "holding"]
    assert cs[0]["case_no"] == "2020다1" and cs[0]["doc_type"] == "prec"
    assert len({c["chunk_id"] for c in cs}) == 3


def test_precedent_without_summary_uses_full_text_capped() -> None:
    full = " ".join(f"이것은 {i}번째 문단의 문장이다." for i in range(500))
    cs = list(precedent_chunks(_prec(full_text=full), 100, 20, 5))
    assert [c["section"] for c in cs] == ["full_text"] * 5


def test_long_article_split_with_header() -> None:
    a = {"id": "001248-3-2", "law_name": "주택임대차보호법", "article": "제3조의2", "title": "보증금의 회수",
         "citation": "주택임대차보호법 제3조의2", "domains": ["임대차"],
         "text": "제3조의2(보증금의 회수) ① " + "가" * 100 + "다.\n② " + "나" * 100 + "다.\n③ " + "라" * 100 + "다."}
    cs = list(article_chunks(a, 150))
    assert len(cs) >= 2
    assert all(len(c["text"]) <= 150 for c in cs)
    assert all(c["text"].startswith("주택임대차보호법 제3조의2(보증금의 회수)") for c in cs[1:])


def test_short_article_single_chunk() -> None:
    a = {"id": "x-4-0", "law_name": "민법", "article": "제4조", "title": "성년", "citation": "민법 제4조",
         "text": "제4조(성년) 사람은 19세로 성년에 이르게 된다."}
    cs = list(article_chunks(a, 300))
    assert len(cs) == 1 and cs[0]["citation"] == "민법 제4조"
