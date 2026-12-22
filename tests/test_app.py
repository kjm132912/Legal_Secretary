from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).parent.parent / "app.py")


def _run(monkeypatch, password: str) -> AppTest:
    monkeypatch.setenv("PASS_WORD", password)      # .env보다 이미 설정된 환경변수가 우선한다
    return AppTest.from_file(APP, default_timeout=30).run()


def test_password_gate_blocks_until_correct(monkeypatch) -> None:
    at = _run(monkeypatch, "secret")
    assert len(at.text_area) == 0                   # 질문 입력창이 아직 없다
    at.text_input[0].input("secret").run()
    assert len(at.text_area) == 0                   # 입력만 하고 확인을 누르지 않으면 열리지 않는다
    at.text_input[0].input("wrong")
    at.button[0].click().run()
    assert at.error and "맞지 않습니다" in at.error[0].value
    assert len(at.text_area) == 0
    at.text_input[0].input("secret")
    at.button[0].click().run()
    assert len(at.text_area) == 1                   # 맞히고 확인을 누르면 화면이 열린다


def test_no_password_opens_directly(monkeypatch) -> None:
    at = _run(monkeypatch, "")
    assert len(at.text_input) == 0
    assert len(at.text_area) == 1
    captions = [c.value for c in at.main.caption]
    assert captions[0] == "법령·판례 데이터 출처: 법제처 국가법령정보센터"      # 소개 문장 바로 밑
    assert captions.count(captions[0]) == 1


def test_example_pill_fills_question(monkeypatch) -> None:
    at = _run(monkeypatch, "")
    at.pills[0].set_value("층간소음").run()
    assert at.text_area[0].value == "윗집 층간소음 때문에 너무 힘들어요. 손해배상 받을 수 있나요"


def test_shows_sources_and_answer_with_fakes(monkeypatch) -> None:
    import llm
    import search
    from llm import Answer, Rewrite
    from tests.test_answer import LAWS, PRECS

    class FakeLLM:
        usage: list = []

        def rewrite(self, q):
            return Rewrite(query="재작성", domains=["임대차"], terms=["보증금"])

        def answer(self, q, sources, model):
            return Answer(situation="상황 설명", laws="조문 설명[조문1].", precedents="판례 설명[판례1].",
                          considerations="고려 사항")

    class FakeSearcher:
        def search_many(self, queries, law_terms=()):
            return {"precedents": PRECS, "laws": LAWS}

    monkeypatch.setattr(search, "Searcher", FakeSearcher)
    monkeypatch.setattr(llm, "LLM", FakeLLM)
    at = _run(monkeypatch, "")
    at.text_area[0].input("보증금을 못 받았어요").run()
    at.button[0].click().run()
    md = [m.value for m in at.markdown]
    assert any("상황 설명" in m for m in md)                          # 답변 자리가 채워졌다
    assert f"## 근거 판례 {len(PRECS)}건" in md and f"## 관련 조문 {len(LAWS)}개" in md
    assert any("대조했습니다" in m for m in md)                       # 인용 검증 표시 (지운 문장 0)
    labels = [e.label for e in at.expander]
    assert any("검색 과정" in l for l in labels)
    assert any(f"{PRECS[0]['court']} {PRECS[0]['case_no']}" in l and "선고" in l for l in labels)   # 판례마다 토글
    assert any(LAWS[0]["citation"] in l for l in labels)                                          # 조문마다 토글
