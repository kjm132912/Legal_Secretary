from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).parent.parent / "app.py")


def _run(monkeypatch, password: str) -> AppTest:
    monkeypatch.setenv("PASS_WORD", password)      # .env보다 이미 설정된 환경변수가 우선한다
    return AppTest.from_file(APP, default_timeout=30).run()


def test_password_gate_blocks_until_correct(monkeypatch) -> None:
    at = _run(monkeypatch, "secret")
    assert len(at.text_area) == 0                   # 질문 입력창이 아직 없다
    at.text_input[0].input("wrong").run()
    assert at.error and "맞지 않습니다" in at.error[0].value
    assert len(at.text_area) == 0
    at.text_input[0].input("secret").run()
    assert len(at.text_area) == 1                   # 맞히면 화면이 열린다


def test_no_password_opens_directly(monkeypatch) -> None:
    at = _run(monkeypatch, "")
    assert len(at.text_input) == 0
    assert len(at.text_area) == 1
