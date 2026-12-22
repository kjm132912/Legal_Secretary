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
    assert [c.value for c in at.main.caption] == ["법령·판례 데이터 출처: 법제처 국가법령정보센터"]   # 소개 문장 밑에 한 번만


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
    assert any("상황 설명" in m.value for m in at.markdown)          # 답변 자리가 채워졌다
    assert any("근거 자료" in e.label for e in at.expander)
