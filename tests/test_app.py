from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).parent.parent / "app.py")


def _run(monkeypatch, password: str) -> AppTest:
    monkeypatch.setenv("PASS_WORD", password)      # .env보다 이미 설정된 환경변수가 우선한다
    return AppTest.from_file(APP, default_timeout=30).run()


def _has_question_box(at: AppTest) -> bool:
    return any(t.key == "question" for t in at.text_area)     # 배경의 흐린 입력칸(question_preview)은 제외


def test_password_gate_blocks_until_correct(monkeypatch) -> None:
    at = _run(monkeypatch, "secret")
    assert not _has_question_box(at)                # 질문 입력창이 아직 없다
    assert at.text_area[0].disabled                 # 팝업 뒤 배경은 쓸 수 없는 모양뿐
    at.text_input[0].input("secret").run()
    assert not _has_question_box(at)                # 입력만 하고 확인을 누르지 않으면 열리지 않는다
    at.text_input[0].input("wrong")
    at.button[0].click().run()
    assert at.error and "맞지 않습니다" in at.error[0].value
    assert not _has_question_box(at)
    at.text_input[0].input("secret")
    at.button[0].click().run()
    assert _has_question_box(at)                    # 맞히고 확인을 누르면 화면이 열린다
    assert len(at.text_input) == 0                  # 팝업이 닫혔다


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
    assert at.pills[0].value is None                # 채운 뒤 선택 표시는 풀린다
    at.pills[0].set_value("쌍방폭행").run()           # 다른 예시를 다시 눌러도 바뀐다
    assert at.text_area[0].value.startswith("술집에서 시비가")


def _fake_app(monkeypatch) -> AppTest:
    import llm
    import search
    from llm import Answer, Rewrite
    from tests.test_answer import LAWS, PRECS

    class FakeLLM:
        def __init__(self):
            self.usage: list = []

        def rewrite(self, q):
            return Rewrite(query="재작성", domains=["임대차"], terms=["보증금"])

        def answer(self, q, sources, model):
            return Answer(situation="상황 설명", laws="조문 설명[조문1].", precedents="판례 설명[판례1].",
                          considerations="고려 사항")

        def judge(self, q, sources, answer_md, model):
            from llm import Judgment
            self.usage.append({"schema": "Judgment", "model": model, "seconds": 1, "prompt_tokens": 1,
                               "output_tokens": 1, "thoughts_tokens": None})
            return Judgment(favorable="유리한 사정[판례1].", unfavorable="불리한 사정.", issues="쟁점.",
                            evidence="이체 내역.", next_steps="상담 신청.")

    precs = [{**p, "doc_id": f"p{i}"} for i, p in enumerate(PRECS)]
    laws = [{**l, "doc_id": f"l{i}"} for i, l in enumerate(LAWS)]
    full = {"p0": {"holding": "판시사항 전체", "summary": "판결요지 전체"}, "l0": {"article": "조문 전체"}}

    class FakeSearcher:
        def search_many(self, queries, law_terms=()):
            return {"precedents": precs, "laws": laws}

        def full_doc(self, doc_type, doc_id):
            return full.get(doc_id, {})

    monkeypatch.setattr(search, "Searcher", FakeSearcher)
    monkeypatch.setattr(llm, "LLM", FakeLLM)
    return _run(monkeypatch, "")


def _ask(at: AppTest, q: str) -> AppTest:
    at.text_area[0].input(q)
    return at.button[0].click().run()


def test_shows_sources_and_answer_with_fakes(monkeypatch) -> None:
    from tests.test_answer import LAWS, PRECS
    at = _ask(_fake_app(monkeypatch), "보증금을 못 받았어요")
    md = [m.value for m in at.markdown]
    assert any("상황 설명" in m for m in md)                          # 답변 자리가 채워졌다
    assert f"## 근거 판례 {len(PRECS)}건" in md and f"## 관련 조문 {len(LAWS)}개" in md
    assert any("대조했습니다" in m for m in md)                       # 인용 검증 표시 (지운 문장 0)
    labels = [e.label for e in at.expander]
    assert any("검색 과정" in l for l in labels)
    assert any(f"{PRECS[0]['court']} {PRECS[0]['case_no']}" in l and "선고" in l for l in labels)   # 판례마다 토글
    assert any(LAWS[0]["citation"] in l for l in labels)                                          # 조문마다 토글


def test_source_cards_show_full_text(monkeypatch) -> None:
    from tests.test_answer import PRECS
    at = _ask(_fake_app(monkeypatch), "보증금을 못 받았어요")
    md = [m.value for m in at.markdown]
    assert "**판시사항** 판시사항 전체" in md and "**판결요지** 판결요지 전체" in md    # 잘리지 않은 전체 글
    assert md.index("**판시사항** 판시사항 전체") < md.index("**판결요지** 판결요지 전체")
    assert f"**판시사항** {PRECS[1]['chunks'][0]['text']}" in md      # 전체 글이 없으면 검색된 부분
    assert "조문 전체" in md


def test_empty_submit_shows_notice(monkeypatch) -> None:
    at = _fake_app(monkeypatch)
    at.button[0].click().run()                      # 버튼은 늘 켜져 있다
    assert at.warning and "상황을 적어 주세요" in at.warning[0].value
    assert not any("상황 설명" in m.value for m in at.markdown)


def test_answer_stays_after_other_interaction(monkeypatch) -> None:
    at = _ask(_fake_app(monkeypatch), "보증금을 못 받았어요")
    at.text_area[0].input("").run()                 # 입력칸을 지워 화면이 다시 실행돼도
    assert any("상황 설명" in m.value for m in at.markdown)              # 직전 답변과 근거가 남는다
    assert any(m.value.startswith("## 근거 판례") for m in at.markdown)
    at.pills[0].set_value("층간소음").run()
    assert any("상황 설명" in m.value for m in at.markdown)


def test_progress_notice_cleared_after_answer(monkeypatch) -> None:
    at = _ask(_fake_app(monkeypatch), "보증금을 못 받았어요")
    at = _ask(at, "돈을 빌려줬는데 안 갚아요")          # 이어서 새로 검색해도
    assert not at.info                                  # 진행 안내는 답변이 나오면 사라진다
    assert sum("상황 설명" in m.value for m in at.markdown) == 1     # 답변은 하나만


def test_help_orgs_for_question_domains(monkeypatch) -> None:
    at = _ask(_fake_app(monkeypatch), "보증금을 못 받았어요")          # 가짜 재작성 분야: 임대차
    md = "\n".join(m.value for m in at.markdown)
    assert "도움받을 곳" in md
    assert "대한법률구조공단" in md and "주택임대차분쟁조정위원회" in md     # 공통 + 분야 기관
    assert "고용노동부" not in md                                          # 다른 분야 기관은 없음
    at.text_area[0].input("").run()
    assert any("주택임대차분쟁조정위원회" in m.value for m in at.markdown)   # 결과를 다시 그려도 남는다


def test_judgment_button_only_after_answer(monkeypatch) -> None:
    at = _fake_app(monkeypatch)
    assert not any(b.key == "judge" for b in at.button)                   # 답변 전에는 버튼이 없다
    at = _ask(at, "보증금을 못 받았어요")
    assert any(b.key == "judge" for b in at.button)
    at.button(key="judge").click().run()
    md = "\n".join(m.value for m in at.markdown)
    assert "AI 판단 (참고용)" in md and "#### 유리한 점" in md and "유리한 사정" in md
    assert at.warning and "맹신하지 말고" in at.warning[0].value
    assert not any(b.key == "judge" for b in at.button)                   # 판단을 만든 뒤에는 버튼을 숨긴다
    at.text_area[0].input("").run()
    assert any("유리한 사정" in m.value for m in at.markdown)              # 결과와 함께 유지된다
