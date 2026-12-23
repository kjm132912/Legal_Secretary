"""답변 순수 로직 테스트 (LLM·색인 없이)."""
from __future__ import annotations

from answer import (allowed_citations, assemble, build_sources, clean_section, find_bad_citations,
                    split_sentences, substitute_tags)

PRECS = [
    {"case_no": "2010다95062", "court": "대법원", "date": "2011.03.10", "case_name": "임차보증금등반환",
     "chunks": [{"section": "summary", "text": "임대차 종료 후 보증금 반환 의무가 있다."}]},
    {"case_no": "2016다244224, 244231", "court": "대법원", "date": "2017.03.22", "case_name": "임대보증금반환",
     "chunks": [{"section": "holding", "text": "동시이행 관계"}]},
]
LAWS = [
    {"citation": "주택임대차보호법 제4조", "title": "임대차기간 등",
     "chunks": [{"section": "article", "text": "제4조(임대차기간 등) ① ..."}]},
    {"citation": "상가건물 임대차보호법 제10조", "title": "계약갱신 요구 등",
     "chunks": [{"section": "article", "text": "제10조 ..."}]},
]


def test_build_sources_numbers_each_doc() -> None:
    text = build_sources(PRECS, LAWS)
    assert "[판례1] 대법원 2011.03.10 2010다95062 임차보증금등반환" in text
    assert "[판례2]" in text and "[조문1] 주택임대차보호법 제4조(임대차기간 등)" in text
    assert "임대차 종료 후 보증금 반환 의무가 있다." in text


def test_substitute_tags() -> None:
    out, bad = substitute_tags("보증금을 돌려받을 수 있습니다[판례1][조문1]. 근거 없음[판례9].", PRECS, LAWS)
    assert "(대법원 2010다95062)" in out and "(주택임대차보호법 제4조)" in out
    assert bad == ["[판례9]"]
    assert "[판례9]" in out          # 범위 밖 태그는 남겨서 문장 제거 단계에서 걸리게 한다


def test_split_sentences() -> None:
    assert split_sentences("첫 문장입니다. 둘째예요! 셋째") == ["첫 문장입니다.", "둘째예요!", "셋째"]


def test_find_bad_citations() -> None:
    allowed = allowed_citations(PRECS, LAWS)
    ok = "대법원 2010다95062 판결과 주택임대차보호법 제4조, 상가건물 임대차보호법 제10조를 보면"
    assert find_bad_citations(ok, allowed) == []
    assert find_bad_citations("2016다244224 판결", allowed) == []            # 병합 사건번호의 첫 번호
    assert find_bad_citations("대법원 2099다12345 판결", allowed) == ["2099다12345"]
    assert find_bad_citations("민법 제750조에 따라", allowed) == ["민법 제750조"]
    # '임대차보호법 제4조'만 쓰면 '주택임대차보호법 제4조'와 구분이 안 되지만, 허용 목록 중 하나와 정확히 맞아야 통과
    assert find_bad_citations("주택임대차보호법 제10조", allowed) == ["주택임대차보호법 제10조"]
    assert find_bad_citations("[판례9] 참고", allowed) == ["[판례9]"]


def test_clean_section_removes_bad_sentences() -> None:
    allowed = allowed_citations(PRECS, LAWS)
    text = "보증금 반환을 요구할 수 있습니다 (대법원 2010다95062). 민법 제999조도 적용됩니다.\n- 내용증명을 보내세요."
    out, removed = clean_section(text, allowed)
    assert out == "보증금 반환을 요구할 수 있습니다 (대법원 2010다95062).\n- 내용증명을 보내세요."
    assert removed == ["민법 제999조도 적용됩니다."]


def test_assemble_adds_headers_and_disclaimer() -> None:
    md = assemble({"situation": "가", "laws": "나", "precedents": "다", "considerations": "라"}, "고지문")
    assert md.index("## 상황 정리") < md.index("## 관련 조문") < md.index("## 비슷한 판례") < md.index("## 고려할 점")
    assert md.rstrip().endswith("고지문")


def test_run_pipeline_with_fakes() -> None:
    from answer import run
    from llm import Answer, Rewrite

    class FakeLLM:
        def rewrite(self, q):
            return Rewrite(query="임대차보증금 반환", domains=["임대차"], terms=["임대차보증금 반환"])

        def answer(self, q, sources, model):
            assert "[판례1]" in sources
            return Answer(situation="보증금 문제입니다.",
                          laws="임대차는 기간이 끝나도 보증금을 돌려받을 때까지 유지됩니다[조문1]. 민법 제999조도 있습니다.",
                          precedents="보증금 반환 의무가 인정됐습니다[판례1].",
                          considerations="계약서를 준비하세요.")

    class FakeSearcher:
        def search_many(self, queries, law_terms=()):
            assert queries == [("질문", None), ("임대차보증금 반환", ["임대차"])]
            assert law_terms == ["임대차보증금 반환"]
            return {"precedents": PRECS, "laws": LAWS}

    out = run("질문", FakeSearcher(), FakeLLM())
    assert "(주택임대차보호법 제4조)" in out["markdown"] and "(대법원 2010다95062)" in out["markdown"]
    assert "제999조" not in out["markdown"]
    assert out["removed"] == ["민법 제999조도 있습니다."]
    assert "법률 자문이 아닙니다" in out["markdown"]


def test_run_calls_on_sources_before_answer() -> None:
    from answer import run
    from llm import Answer, Rewrite
    events = []

    class FakeLLM:
        def rewrite(self, q):
            return Rewrite(query="재작성", domains=["임대차"], terms=[])

        def answer(self, q, sources, model):
            events.append("answer")
            return Answer(situation="s", laws="l", precedents="p", considerations="c")

    class FakeSearcher:
        def search_many(self, queries, law_terms=()):
            return {"precedents": PRECS, "laws": LAWS}

    run("질문", FakeSearcher(), FakeLLM(),
        on_sources=lambda rw, precs, laws: events.append(("sources", rw.query, len(precs), len(laws))))
    assert events == [("sources", "재작성", len(PRECS), len(LAWS)), "answer"]


def test_split_keeps_trailing_citation_with_sentence() -> None:
    line = "보증금으로 봅니다. (주택임대차보호법 제4조) 상가도 같습니다. (대법원 2010다95062) (주택임대차보호법 제4조) 끝"
    assert split_sentences(line) == ["보증금으로 봅니다. (주택임대차보호법 제4조)",
                                     "상가도 같습니다. (대법원 2010다95062) (주택임대차보호법 제4조)", "끝"]
    assert split_sentences("2011. 3. 10. 선고된 판결입니다.") == ["2011. 3. 10. 선고된 판결입니다."]


def test_clean_section_removes_sentence_owning_bad_tag_and_breaks_lines() -> None:
    allowed = allowed_citations(PRECS, LAWS)
    out, removed = clean_section("첫 문장입니다. [판례9] 둘째 문장입니다. (대법원 2010다95062)", allowed)
    assert removed == ["첫 문장입니다. [판례9]"]
    assert out == "둘째 문장입니다. (대법원 2010다95062)"
    out, _ = clean_section("가입니다. (주택임대차보호법 제4조) 나입니다.", allowed)
    assert out == "가입니다. (주택임대차보호법 제4조)  \n나입니다."      # 문장마다 줄바꿈 (마크다운 강제 줄바꿈)


def test_find_bad_citations_ignores_spacing_in_law_name() -> None:
    allowed = {"cases": set(), "laws": {"경범죄 처벌법 제3조", "상가건물 임대차보호법 제10조"}}
    assert find_bad_citations("경범죄처벌법 제3조 제19호는", allowed) == []
    assert find_bad_citations("경범죄 처벌법제3조", allowed) == []
    assert find_bad_citations("상가건물임대차보호법 제10조", allowed) == []
    assert find_bad_citations("주택임대차보호법 제10조", allowed) == ["주택임대차보호법 제10조"]   # 다른 법은 여전히 걸림


def test_allowed_citations_include_precedent_ref_articles() -> None:
    precs = [{**PRECS[0], "ref_articles": "[1] 상가건물 임대차보호법 제11조 / [2] 민법 제618조"}]
    allowed = allowed_citations(precs, LAWS)
    assert find_bad_citations("상가건물 임대차보호법 제11조가 적용되지 않는다 (대법원 2010다95062)", allowed) == []
    assert find_bad_citations("민법 제618조", allowed) == []
    assert find_bad_citations("민법 제750조", allowed) == ["민법 제750조"]   # 참조조문에 없는 조문은 여전히 걸러진다


def test_procedure_docs_filters_by_domain() -> None:
    from answer import procedure_docs
    rows = [{"citation": "형사소송법 제230조", "title": "고소기간", "text": "고소는 ...", "domains": ["폭행·시비"]},
            {"citation": "민사조정법 제2조", "title": "조정사건", "text": "민사에 관한 ...", "domains": ["임대차", "폭행·시비"]}]
    docs = procedure_docs(rows, ["임대차"])
    assert [d["citation"] for d in docs] == ["민사조정법 제2조"]
    assert docs[0]["chunks"] == [{"section": "article", "text": "민사에 관한 ..."}]


def test_judge_cites_procedure_and_removes_unsupported() -> None:
    from answer import judge
    from llm import Judgment
    proc = [{"citation": "민사조정법 제2조", "title": "조정사건", "chunks": [{"section": "article", "text": "조정 신청"}]}]
    seen = {}

    class FakeLLM:
        def judge(self, q, sources, answer_md, model):
            seen.update(sources=sources, answer_md=answer_md, model=model)
            return Judgment(favorable="보증금 반환 의무가 있습니다[판례1].",
                            unfavorable="상대가 다툴 수 있습니다. 민법 제999조에 따라 불리합니다.",
                            issues="계약 종료 여부입니다[조문1].",
                            evidence="계약서와 이체 내역을 모아 두세요.",
                            next_steps="법원에 조정을 신청할 수 있습니다[조문3].")

    out = judge("질문", PRECS, LAWS, "## 상황 정리\n기존 답변", FakeLLM(), model="claude:claude-opus-5-5", procedure=proc)
    assert f"[조문{len(LAWS) + 1}] 민사조정법 제2조(조정사건)" in seen["sources"]   # 절차 조문은 번호를 이어 붙인다
    assert seen["answer_md"].startswith("## 상황 정리") and seen["model"] == "claude:claude-opus-5-5"
    assert "(대법원 2010다95062)" in out["markdown"] and "(민사조정법 제2조)" in out["markdown"]
    assert out["removed"] == ["민법 제999조에 따라 불리합니다."]          # 근거에 없는 조문 문장은 지운다
    assert "#### 유리한 점" in out["markdown"] and "#### 다음 행동" in out["markdown"]
    assert "맹신하지 말고" in out["markdown"]                              # 판단 고지문
