"""판례비서 화면 (Streamlit).

실행:
    streamlit run app.py
    (Claude Code 셸: C:\\Users\\Woori\\anaconda3\\envs\\bucheon\\python.exe -m streamlit run app.py)
"""
from __future__ import annotations

import hmac
import os

import streamlit as st

import config
from answer import run
from llm import LLM
from search import Searcher

st.set_page_config(page_title="판례비서", page_icon="⚖️", layout="wide")


@st.cache_resource(show_spinner="⏳ 검색 색인 불러오는 중...")
def get_searcher() -> Searcher:
    return Searcher()


def check_password() -> bool:
    """.env에 PASS_WORD가 있으면 비밀번호를 맞혀야 화면을 연다 (외부 공유용). 없으면 그대로 연다."""
    expected = os.environ.get("PASS_WORD", "")
    if not expected or st.session_state.get("authed"):
        return True
    with st.form("login"):
        pw = st.text_input("비밀번호", type="password")
        submitted = st.form_submit_button("확인")
    if submitted:
        if hmac.compare_digest(pw.encode(), expected.encode()):
            st.session_state["authed"] = True
            st.rerun()
        st.error("비밀번호가 맞지 않습니다.")
    return False


SECTION_LABEL = {"summary": "판결요지", "holding": "판시사항", "full_text": "판결문 일부"}

# 예시 질문 (demo_search.py의 데모 질문에서 골랐다)
EXAMPLES = {
    "전세 보증금": "전세 계약이 끝났는데 집주인이 보증금을 안 돌려줘요",
    "빌려준 돈": "친구한테 500만원 빌려줬는데 차용증 없이 계좌이체만 했어요. 받을 수 있나요",
    "쌍방폭행": "술집에서 시비가 붙어서 상대가 먼저 때려서 저도 밀쳤는데 쌍방폭행이래요",
    "층간소음": "윗집 층간소음 때문에 너무 힘들어요. 손해배상 받을 수 있나요",
}


def doc_card(title: str, sub: str, chunks: list[dict], labeled: bool) -> None:
    """근거 판례·조문 한 건: 첫 부분만 보이고 나머지는 펼쳐 본다."""
    def body(c: dict) -> None:
        st.write(f"**{SECTION_LABEL.get(c['section'], '')}** {c['text']}" if labeled else c["text"])

    with st.container(border=True):
        st.markdown(f"**{title}**")
        if sub:
            st.caption(sub)
        body(chunks[0])
        if len(chunks) > 1:
            with st.expander(f"찾은 부분 {len(chunks) - 1}개 더 보기"):
                for c in chunks[1:]:
                    body(c)


def fmt_date(d: str) -> str:
    """20061013 → 2006.10.13 (형식이 다르면 그대로)."""
    return f"{d[:4]}.{d[4:6]}.{d[6:]}" if len(d) == 8 and d.isdigit() else d


def show_sources(precs: list[dict], laws: list[dict]) -> None:
    st.markdown(f"## 근거 판례 {len(precs)}건")
    for p in precs:
        doc_card(f"{p['court']} {p['case_no']}", f"{fmt_date(p['date'])} 선고 {p['case_name']}", p["chunks"],
                 labeled=True)
    st.markdown(f"## 관련 조문 {len(laws)}개")
    for l in laws:
        doc_card(f"{l['citation']} {l.get('title', '')}".strip(), "", l["chunks"], labeled=False)


def verify_badge(removed: list[str]) -> None:
    """인용 검증 결과 — 화면에서 유일하게 인주색을 쓰는 곳."""
    if removed:
        st.badge(f"근거에 없는 문장 {len(removed)}개를 지웠습니다", icon=":material/verified:", color="red")
    else:
        st.badge("모든 인용을 검색된 근거와 대조했습니다", icon=":material/verified:", color="red")


def fill_example() -> None:
    if st.session_state.get("example"):
        st.session_state["question"] = EXAMPLES[st.session_state["example"]]


def main() -> None:
    # PC 넓은 화면에서 한 줄이 너무 길어지지 않게 본문 폭만 제한한다
    st.markdown("<style>[data-testid='stMainBlockContainer']{max-width:1200px}</style>", unsafe_allow_html=True)
    st.title("판례비서")
    if not check_password():
        return
    st.write("겪고 있는 생활 법률 문제를 문장으로 적으면, 비슷한 판례와 관련 조문을 찾아 근거와 함께 설명합니다.")
    st.caption("법령·판례 데이터 출처: 법제처 국가법령정보센터")

    with st.sidebar:
        model = st.selectbox("답변 모델", config.ANSWER_MODEL_CHOICES,
                             index=config.ANSWER_MODEL_CHOICES.index(config.ANSWER_MODEL))
        st.caption(f"질문 재작성: {config.REWRITE_MODEL}")

    question = st.text_area("상황을 적어 주세요", height=120, key="question",
                            placeholder="예: 전세 계약이 끝났는데 집주인이 보증금을 안 돌려줘요")
    st.pills("예시 질문", list(EXAMPLES), key="example", on_change=fill_example)
    st.caption(f"🔒 {config.PRIVACY_NOTICE}")
    if not st.button("찾아보기", type="primary", disabled=not question.strip()):
        return

    st.divider()
    left, right = st.columns([3, 2], gap="large")     # 휴대폰에서는 답변 → 근거 순으로 쌓인다
    with left:
        answer_box = st.empty()     # 근거를 먼저 보여 주고 답변이 오면 채운다
    answer_box.info("🔎 비슷한 판례와 관련 조문을 찾는 중입니다.")
    log: dict = {}

    def on_sources(rw, precs: list[dict], laws: list[dict]) -> None:
        log["rewrite"] = rw
        answer_box.info("✍️ 찾은 근거로 답변을 작성하는 중입니다. 근거 자료를 먼저 확인해 보세요.")
        with right:
            show_sources(precs, laws)

    searcher = get_searcher()
    llm = LLM()
    try:
        with left, st.spinner("답변을 만드는 중..."):
            out = run(question.strip(), searcher, llm, answer_model=model, on_sources=on_sources)
    except Exception as e:      # API 오류(503·429 등)를 화면에 그대로 알린다
        answer_box.error(f"답변을 만들지 못했습니다: {type(e).__name__}: {str(e)[:300]}")
        return

    with answer_box.container():
        verify_badge(out["removed"])
        st.markdown(out["markdown"])

    with st.expander("검색 과정 보기 (재작성한 질문, 지운 문장, 호출 기록)"):
        rw = log["rewrite"]
        st.write(f"재작성: {rw.query}")
        st.write(f"분류 분야: {', '.join(rw.domains)}")
        st.write(f"법률 용어(조문 검색용): {', '.join(rw.terms)}")
        st.write(f"인용 검증으로 지운 문장: {len(out['removed'])}개")
        for s in out["removed"]:
            st.write(f"- {s}")
        for u in llm.usage:
            st.write(f"{u['schema']} · {u['model']} · {u['seconds']}초 · 입력 {u['prompt_tokens']} / "
                     f"출력 {u['output_tokens']} / 생각 {u['thoughts_tokens']} 토큰")


main()
