"""국가법령정보 공동활용 Open API(law.go.kr/DRF) 클라이언트와 응답 파서."""
from __future__ import annotations

import html
import re
import time
from typing import Any, Iterator

import requests

SEARCH_URL = "http://www.law.go.kr/DRF/lawSearch.do"
SERVICE_URL = "http://www.law.go.kr/DRF/lawService.do"


class LawAPIError(RuntimeError):
    pass


# ── 공통 유틸 ─────────────────────────────────────────────────
def as_list(x: Any) -> list:
    """API가 결과 1건이면 dict, 여러 건이면 list로 주는 경우가 있어 통일."""
    if x is None or x == "":
        return []
    return x if isinstance(x, list) else [x]


_TAG = re.compile(r"<[^>]+>")


def clean(text: Any) -> str:
    """<br/> 등 HTML 태그 제거, 엔티티 복원, 공백 정리."""
    if text is None:
        return ""
    if isinstance(text, list):  # 조문내용이 줄 단위 배열로 오는 경우
        text = "\n".join(clean(t) for t in text)
    s = str(text)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = _TAG.sub("", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t　]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    s = s.strip()
    return "" if s.lower() == "null" else s  # API가 빈 값을 문자열 "null"로 주는 경우


def normalize_date(s: Any) -> str:
    """'2026.09.10'·'20260910' → '20260910'. 단기(檀紀) 연도는 서기로, 알 수 없는 날짜('0001')는 ''."""
    digits = re.sub(r"\D", "", str(s or ""))
    if len(digits) != 8:
        return ""
    year = int(digits[:4])
    if year >= 4000:          # 단기 4289년 = 서기 1956년
        year -= 2333
    if year < 1900:
        return ""
    return f"{year:04d}{digits[4:]}"


_COURT_ABBR = {"고": "고등법원", "지": "지방법원", "행": "행정법원", "가": "가정법원"}


def normalize_court(name: Any) -> str:
    """법원명 표기 통일: '서울고법'→'서울고등법원', '광주지방법원순천지원'→'광주지방법원 순천지원',
    '광주고등법원제주부'·'부산고등법원창원재판부'→'광주고등법원(제주)'·'부산고등법원(창원)'."""
    s = clean(name)
    s = re.sub(r"(고|지|행|가)법(?!원)", lambda m: _COURT_ABBR[m.group(1)], s)
    s = re.sub(r"(지방법원|가정법원)(?=[^\s(])", r"\1 ", s)          # 지원 이름 앞 띄어쓰기
    s = re.sub(r"고등법원(\S+?)(?:재판)?부$", r"고등법원(\1)", s)       # 원외재판부
    return s


# ── HTTP 클라이언트 ───────────────────────────────────────────
class LawAPI:
    def __init__(self, oc: str, interval: float = 0.3, retries: int = 3, timeout: int = 20):
        if not oc:
            raise LawAPIError("OC(API 인증값)가 비어 있습니다. 환경변수 LAW_OC를 설정하세요.")
        self.oc = oc
        self.interval = interval
        self.retries = retries
        self.timeout = timeout
        self.session = requests.Session()
        self._last = 0.0

    def _get(self, url: str, params: dict) -> dict:
        params = {"OC": self.oc, "type": "JSON", **params}
        last_err: Exception | None = None
        for attempt in range(1, self.retries + 1):
            wait = self.interval - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
                self._last = time.time()
                r.raise_for_status()
                try:
                    data = r.json()
                except ValueError:
                    # 인증 실패 등은 JSON이 아니라 안내 문구(HTML/텍스트)로 오기도 함
                    snippet = clean(r.text)[:200]
                    raise LawAPIError(f"JSON이 아닌 응답: {snippet}")
                check_api_error(data)
                return data
            except LawAPIError:
                raise
            except Exception as e:  # 네트워크 오류는 재시도
                last_err = e
                time.sleep(2 * attempt)
        raise LawAPIError(f"요청 실패({self.retries}회): {last_err}")

    # 판례 ─────────────────────────────────────────────
    def search_precedents(self, *, query: str | None = None, search: int = 1,
                          ref_law: str | None = None, supreme_only: bool = False,
                          display: int = 100, page: int = 1) -> tuple[int, list[dict]]:
        p: dict[str, Any] = {"target": "prec", "display": display, "page": page}
        if supreme_only:
            p["org"] = "400201"  # 대법원
        if query:
            p["query"] = query
            p["search"] = search
        if ref_law:
            p["JO"] = ref_law
        data = self._get(SEARCH_URL, p)
        return parse_prec_search(data)

    def iter_precedents(self, *, limit: int, **kw) -> Iterator[dict]:
        page, got = 1, 0
        while got < limit:
            total, items = self.search_precedents(page=page, **kw)
            if not items:
                return
            for it in items:
                yield it
                got += 1
                if got >= limit:
                    return
            if page * 100 >= total:
                return
            page += 1

    # 미사용: collect.py는 원본 저장을 위해 _get을 직접 호출
    # def get_precedent(self, prec_id: str) -> dict:
    #     data = self._get(SERVICE_URL, {"target": "prec", "ID": prec_id})
    #     return parse_prec_detail(data)

    # 법령 ─────────────────────────────────────────────
    def search_laws(self, name: str) -> list[dict]:
        data = self._get(SEARCH_URL, {"target": "law", "query": name, "display": 100})
        return parse_law_search(data)

    def get_law_raw(self, mst: str) -> dict:
        return self._get(SERVICE_URL, {"target": "law", "MST": mst})


# ── 파서 (네트워크와 분리해 테스트 가능) ──────────────────────────
def check_api_error(data: Any) -> None:
    """인증 실패 등 오류 안내가 JSON({"result": ..., "msg": ...})으로 오면 예외로 바꾼다.

    이 응답에는 검색 결과 키가 없어서, 그냥 파싱하면 조용히 0건이 되어 버린다.
    """
    if isinstance(data, dict) and "result" in data and "msg" in data:
        raise LawAPIError(f"{clean(data['result'])} {clean(data['msg'])}".strip())


def _unwrap(data: dict, *keys: str) -> dict:
    for k in keys:
        if isinstance(data, dict) and k in data:
            return data[k]
    return data


def parse_prec_search(data: dict) -> tuple[int, list[dict]]:
    body = _unwrap(data, "PrecSearch")
    try:
        total = int(body.get("totalCnt", 0) or 0)
    except (TypeError, ValueError):
        total = 0
    items = []
    for p in as_list(body.get("prec")):
        items.append({
            "id": str(p.get("판례일련번호", "")).strip(),
            "case_name": clean(p.get("사건명")),
            "case_no": clean(p.get("사건번호")),
            "date": normalize_date(p.get("선고일자")),
            "court": normalize_court(p.get("법원명")),
            "source": clean(p.get("데이터출처명")),
        })
    return total, [i for i in items if i["id"]]


def parse_prec_detail(data: dict) -> dict:
    d = _unwrap(data, "PrecService")
    if not isinstance(d, dict) or not d.get("판례정보일련번호"):
        raise LawAPIError("판례 본문이 비어 있음(국세청 등 HTML 전용 출처일 수 있음)")
    return {
        "id": str(d.get("판례정보일련번호")),
        "case_name": clean(d.get("사건명")),
        "case_no": clean(d.get("사건번호")),
        "date": normalize_date(d.get("선고일자")),
        "court": normalize_court(d.get("법원명")),
        "case_type": clean(d.get("사건종류명")),
        "judgment_type": clean(d.get("판결유형")),
        "holding": clean(d.get("판시사항")),        # 판시사항: 무엇을 판단했는지
        "summary": clean(d.get("판결요지")),        # 판결요지: 결론 요약 (검색 핵심)
        "ref_articles": clean(d.get("참조조문")),
        "ref_precedents": clean(d.get("참조판례")),
        "full_text": clean(d.get("판례내용")),
    }


def parse_law_search(data: dict) -> list[dict]:
    body = _unwrap(data, "LawSearch")
    out = []
    for l in as_list(body.get("law")):
        out.append({
            "mst": str(l.get("법령일련번호", "")).strip(),
            "law_id": str(l.get("법령ID", "")).strip(),
            "name": clean(l.get("법령명한글")),
            "status": clean(l.get("현행연혁코드")),
            "effective": str(l.get("시행일자", "")),
            "kind": clean(l.get("법령구분명")),
        })
    return out


def _article_label(no: str, branch: str) -> str:
    return f"제{no}조" + (f"의{branch}" if branch and branch not in ("0", "") else "")


# '제54조 삭제', '제54조 삭제 <2019.4.23>', '제2조의2'(다른 조로 이동한 자리)처럼 본문이 없는 조문
_EMPTY_ARTICLE = re.compile(r"^제\d+조(의\d+)?(\([^)]*\))?\s*(삭제\s*(<[^>]*>)?)?$")


def is_empty_article(text: str) -> bool:
    return bool(_EMPTY_ARTICLE.match(text.strip()))


def parse_law_articles(data: dict) -> tuple[dict, list[dict]]:
    """법령 본문 JSON → (기본정보, 조문 리스트). 조문 1개 = 검색 단위 1개."""
    law = _unwrap(data, "법령")
    info = law.get("기본정보", {}) or {}
    meta = {
        "law_id": str(info.get("법령ID", "")),
        "name": clean(info.get("법령명_한글") or info.get("법령명한글")),
        "effective": str(info.get("시행일자", "")),
        "promulgated": str(info.get("공포일자", "")),
    }
    units = as_list((law.get("조문") or {}).get("조문단위"))
    articles = []
    chapter = ""
    for u in units:
        if u.get("조문여부") == "전문":   # 장/절 제목 줄
            chapter = clean(u.get("조문내용"))
            continue
        no = str(u.get("조문번호", "")).strip()
        branch = str(u.get("조문가지번호", "") or "").strip()
        lines = [clean(u.get("조문내용"))]
        for hang in as_list(u.get("항")):
            if hang.get("항내용"):
                lines.append(clean(hang.get("항내용")))
            for ho in as_list(hang.get("호")):
                lines.append(clean(ho.get("호내용")))
                for mok in as_list(ho.get("목")):
                    lines.append(clean(mok.get("목내용")))
        text = "\n".join(l for l in lines if l)
        if is_empty_article(text):
            continue
        label = _article_label(no, branch)
        articles.append({
            "id": f"{meta['law_id']}-{no}-{branch or 0}",
            "law_name": meta["name"],
            "article": label,
            "title": clean(u.get("조문제목")),
            "chapter": chapter,
            "text": text,
            "effective": meta["effective"],
            "citation": f"{meta['name']} {label}",
        })
    return meta, articles
