"""파서·정규화 함수 테스트. 입력값은 수집된 data/raw의 실제 사례(2026-12 점검)에서 가져왔다."""
from __future__ import annotations

import pytest

from collect import dedupe_precedents
from lawapi import clean, is_empty_article, normalize_court, normalize_date, parse_law_articles


# ── 날짜 ─────────────────────────────────────────────
@pytest.mark.parametrize("raw, expected", [
    ("2026.09.10", "20260910"),   # 판례 목록 형식
    ("20081113", "20081113"),     # 판례 본문 형식
    ("42891210", "19561210"),     # 단기 4289년 → 서기 1956년 (4289행53)
    ("00010101", ""),             # 날짜 미상
    ("0001.01.01", ""),
    ("", ""),
    (None, ""),
])
def test_normalize_date(raw, expected) -> None:
    assert normalize_date(raw) == expected


# ── 법원명 ───────────────────────────────────────────
@pytest.mark.parametrize("raw, expected", [
    ("서울고법", "서울고등법원"),
    ("서울중앙지법", "서울중앙지방법원"),
    ("서울행법", "서울행정법원"),
    ("부산가법", "부산가정법원"),
    ("대구지법 경주지원", "대구지방법원 경주지원"),
    ("부산지법동부지원", "부산지방법원 동부지원"),
    ("광주지방법원순천지원", "광주지방법원 순천지원"),
    ("대전지법 공주지원 청양군법원", "대전지방법원 공주지원 청양군법원"),
    ("광주고법(제주)", "광주고등법원(제주)"),
    ("광주고등법원제주부", "광주고등법원(제주)"),
    ("부산고등법원창원재판부", "부산고등법원(창원)"),
    # 이미 정식 명칭이면 그대로
    ("대법원", "대법원"),
    ("서울고등법원", "서울고등법원"),
    ("특허법원", "특허법원"),
    ("서울회생법원", "서울회생법원"),
    ("고등군사법원", "고등군사법원"),
    ("대구지방법원 가정지원", "대구지방법원 가정지원"),
    ("서울가정법원", "서울가정법원"),
])
def test_normalize_court(raw, expected) -> None:
    assert normalize_court(raw) == expected


def test_clean_null_string() -> None:
    assert clean("null") == ""
    assert clean("판결") == "판결"


# ── 빈 조문 ──────────────────────────────────────────
@pytest.mark.parametrize("text, expected", [
    ("제54조 삭제", True),
    ("제54조 삭제 <2019.4.23>", True),
    ("제2조의2", True),                       # 다른 조로 이동한 자리
    ("제4조(성년) 사람은 19세로 성년에 이르게 된다.", False),
    ("제89조(미수범) 전2조의 미수범은 처벌한다.", False),
])
def test_is_empty_article(text, expected) -> None:
    assert is_empty_article(text) is expected


def test_parse_law_articles_skips_empty() -> None:
    data = {"법령": {
        "기본정보": {"법령ID": "1", "법령명_한글": "테스트법", "시행일자": "20260101"},
        "조문": {"조문단위": [
            {"조문여부": "전문", "조문내용": "제1장 총칙"},
            {"조문여부": "조문", "조문번호": "1", "조문내용": "제1조(목적) 이 법은 목적이 있다."},
            {"조문여부": "조문", "조문번호": "2", "조문가지번호": "2", "조문내용": "제2조의2"},
            {"조문여부": "조문", "조문번호": "3", "조문내용": "제3조 삭제 <2020.1.1>"},
        ]},
    }}
    _, arts = parse_law_articles(data)
    assert [a["article"] for a in arts] == ["제1조"]
    assert arts[0]["chapter"] == "제1장 총칙"


# ── 중복 판례 ────────────────────────────────────────
def _prec(pid: str, summary: str, domains: list[str], matched: list[str], case_no: str = "2024두67238") -> dict:
    return {"id": pid, "case_no": case_no, "court": "대법원", "summary": summary,
            "full_text": "전문", "domains": domains, "matched": matched}


def test_dedupe_keeps_richer_and_merges_tags() -> None:
    rows = [
        _prec("612679", "짧은 요지", ["임대차"], ["임대차보증금"]),
        _prec("612881", "훨씬 더 긴 판결요지 내용", ["지인 간 돈거래"], ["변제기", "임대차보증금"]),
        _prec("1", "다른 사건", ["임대차"], ["전세보증금"], case_no="2020다1"),
    ]
    out = {r["id"]: r for r in dedupe_precedents(rows)}
    assert set(out) == {"612881", "1"}
    assert out["612881"]["domains"] == ["지인 간 돈거래", "임대차"]
    assert out["612881"]["matched"] == ["변제기", "임대차보증금"]


def test_dedupe_different_court_is_not_duplicate() -> None:
    a = _prec("1", "요지", ["임대차"], [])
    b = {**_prec("2", "요지", ["임대차"], []), "court": "서울고등법원"}
    assert len(dedupe_precedents([a, b])) == 2
