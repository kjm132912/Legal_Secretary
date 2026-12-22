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

st.set_page_config(page_title="판례비서", page_icon="⚖️")


@st.cache_resource(show_spinner="⏳ 검색 색인 불러오는 중...")
def get_searcher() -> Searcher:
    return Searcher()


def check_password() -> bool:
    """.env에 PASS_WORD가 있으면 비밀번호를 맞혀야 화면을 연다 (외부 공유용). 없으면 그대로 연다."""
    expected = os.environ.get("PASS_WORD", "")
    if not expected or st.session_state.get("authed"):
        return True
    pw = st.text_input("비밀번호", type="password")
    if pw:
        if hmac.compare_digest(pw.encode(), expected.encode()):
            st.session_state["authed"] = True
            st.rerun()
        st.error("비밀번호가 맞지 않습니다.")
    return False


def show_sources(precs: list[dict], laws: list[dict]) -> None:
    for i, p in enumerate(precs, 1):
        st.markdown(f"**[판례{i}] {p['court']} {p['date']} {p['case_no']}** {p['case_name']}")
        for c in p["chunks"]:
            st.caption(f"[{c['section']}] {c['text']}")
    for i, l in enumerate(laws, 1):
        st.markdown(f"**[조문{i}] {l['citation']}** {l.get('title', '')}")
        for c in l["chunks"]:
            st.caption(c["text"])


def main() -> None:
    st.title("⚖️ 판례비서")
    if not check_password():
        return
    st.write("겪고 있는 생활 법률 문제를 문장으로 적으면, 비슷한 판례와 관련 조문을 찾아 근거와 함께 설명합니다.")
    st.warning(config.PRIVACY_NOTICE, icon="🔒")

    with st.sidebar:
        model = st.selectbox("답변 모델", config.ANSWER_MODEL_CHOICES,
                             index=config.ANSWER_MODEL_CHOICES.index(config.ANSWER_MODEL))
        st.caption(f"질문 재작성: {config.REWRITE_MODEL}")

    question = st.text_area("상황을 적어 주세요", height=120,
                            placeholder="예: 전세 계약이 끝났는데 집주인이 보증금을 안 돌려줘요")
    if not st.button("찾아보기", type="primary", disabled=not question.strip()):
        st.caption("법령·판례 데이터 출처: 법제처 국가법령정보센터")
        return

    searcher = get_searcher()
    llm = LLM()
    try:
        with st.spinner("판례·조문을 찾고 답변을 만드는 중..."):
            out = run(question.strip(), searcher, llm, answer_model=model)
    except Exception as e:      # API 오류(503·429 등)를 화면에 그대로 알린다
        st.error(f"답변을 만들지 못했습니다: {type(e).__name__}: {str(e)[:300]}")
        return

    st.markdown(out["markdown"])

    rw = out["rewrite"]
    with st.expander("🔎 검색에 쓴 질문"):
        st.write(f"재작성: {rw.query}")
        st.write(f"분류 분야: {', '.join(rw.domains)}")
        st.write(f"법률 용어(조문 검색용): {', '.join(rw.terms)}")
    with st.expander(f"📚 근거 자료 (판례 {len(out['precedents'])}건, 조문 {len(out['laws'])}개)"):
        show_sources(out["precedents"], out["laws"])
    with st.expander(f"🧹 인용 검증으로 지운 문장 ({len(out['removed'])}개)"):
        for s in out["removed"]:
            st.write(f"- {s}")
    with st.expander("📊 호출 기록"):
        for u in llm.usage:
            st.write(f"{u['schema']} · {u['model']} · {u['seconds']}초 · 입력 {u['prompt_tokens']} / "
                     f"출력 {u['output_tokens']} / 생각 {u['thoughts_tokens']} 토큰")
    st.caption("법령·판례 데이터 출처: 법제처 국가법령정보센터")


main()
