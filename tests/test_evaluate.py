"""평가 판정 로직 테스트."""
from __future__ import annotations

from evaluate import law_hits, prec_hit, summarize

Q = {"required_laws": ["근로기준법 제27조"], "allowed_laws": ["근로기준법 제26조"], "prec_keywords": ["해고"]}


def test_law_hits_strict_and_loose() -> None:
    assert law_hits(["근로기준법 제27조", "민법 제750조"], Q) == {"law_strict": True, "law_loose": True}
    assert law_hits(["근로기준법 제26조"], Q) == {"law_strict": False, "law_loose": True}
    assert law_hits(["민법 제1조", "민법 제2조", "민법 제3조", "근로기준법 제27조"], Q)["law_strict"] is False  # 상위 3개만


def test_prec_hit() -> None:
    assert prec_hit(["부당해고구제재심판정취소", "임금"], Q)
    assert not prec_hit(["임금", "퇴직금"], Q)


def test_summarize() -> None:
    rows = [{"ok": True, "n": 2}, {"ok": False, "n": 4}, {"ok": True, "n": None}]
    assert summarize(rows, ["ok", "n", "missing"]) == {"ok": 66.7, "n": 3.0}
