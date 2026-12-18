"""lawapi 오류 응답 처리 테스트 (실제 API 호출 없이 가짜 응답 사용)."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from lawapi import LawAPI, LawAPIError, check_api_error

# 실제 인증 실패 시 받은 응답 (2026-12-10 확인)
AUTH_FAIL = {
    "result": "사용자 정보 검증에 실패하였습니다.",
    "msg": "OPEN API 호출 시 사용자 검증을 위하여 정확한 서버장비의 IP주소 및 도메인주소를 등록해 주세요.",
}


def fake_api(payload: dict) -> LawAPI:
    """session.get이 payload를 JSON으로 돌려주는 LawAPI."""
    api = LawAPI("dummy", interval=0)
    resp = MagicMock()
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    api.session.get = MagicMock(return_value=resp)
    return api


def test_check_api_error_raises_on_auth_fail() -> None:
    with pytest.raises(LawAPIError, match="사용자 정보 검증에 실패"):
        check_api_error(AUTH_FAIL)


@pytest.mark.parametrize("data", [
    {"PrecSearch": {"totalCnt": "0", "prec": []}},
    {"LawSearch": {"law": []}},
    [],
])
def test_check_api_error_passes_normal_response(data) -> None:
    check_api_error(data)  # 예외가 없어야 함


def test_search_precedents_raises_instead_of_zero_results() -> None:
    api = fake_api(AUTH_FAIL)
    with pytest.raises(LawAPIError, match="IP주소"):
        api.search_precedents(query="임대차", display=1)
    assert api.session.get.call_count == 1  # 인증 실패는 재시도하지 않음


def test_search_laws_raises_on_auth_fail() -> None:
    with pytest.raises(LawAPIError):
        fake_api(AUTH_FAIL).search_laws("주택임대차보호법")


def test_search_precedents_normal_response() -> None:
    payload = {"PrecSearch": {"totalCnt": "1", "prec": {
        "판례일련번호": "123", "사건명": "보증금반환", "사건번호": "2020다0000",
        "선고일자": "20200101", "법원명": "대법원", "데이터출처명": "대법원",
    }}}
    total, items = fake_api(payload).search_precedents(query="임대차", display=1)
    assert total == 1
    assert items[0]["id"] == "123"
