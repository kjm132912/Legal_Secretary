"""판례비서 화면 (Streamlit).

실행:
    streamlit run app.py
    (Claude Code 셸: C:\\Users\\Woori\\anaconda3\\envs\\bucheon\\python.exe -m streamlit run app.py)
"""
from __future__ import annotations

import hmac
import json
import os
from pathlib import Path

import streamlit as st

import config
from answer import judge, procedure_docs, run
from llm import LLM
from search import Searcher

st.set_page_config(page_title="판례비서", page_icon="⚖️", layout="wide")


@st.cache_resource(show_spinner="⏳ 검색 색인 불러오는 중...")
def get_searcher() -> Searcher:
    return Searcher()


@st.cache_resource
def get_procedure() -> list[dict]:
    """AI 판단에 붙이는 절차법 조문 (collect.py procedure로 만든다. 없으면 빈 목록)."""
    path = Path(__file__).parent / "data" / "processed" / "procedure_articles.jsonl"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(l) for l in f]


SECTION_LABEL = {"summary": "판결요지", "holding": "판시사항", "full_text": "판결문 일부"}

# 예시 질문 (demo_search.py의 데모 질문에서 골랐다)
EXAMPLES = {
    "전세 보증금": "전세 계약이 끝났는데 집주인이 보증금을 안 돌려줘요",
    "빌려준 돈": "친구한테 500만원 빌려줬는데 차용증 없이 계좌이체만 했어요. 받을 수 있나요",
    "쌍방폭행": "술집에서 시비가 붙어서 상대가 먼저 때려서 저도 밀쳤는데 쌍방폭행이래요",
    "층간소음": "윗집 층간소음 때문에 너무 힘들어요. 손해배상 받을 수 있나요",
}


# 본문 폭 제한(PC 넓은 화면에서 한 줄이 너무 길지 않게)·위 여백 축소 + 비밀번호 팝업 뒤 배경 흐림
CSS = ("<style>[data-testid='stMainBlockContainer']{max-width:1400px;padding-top:2rem}"
       "[data-testid='stDialog']{backdrop-filter:blur(6px)}</style>")


def org_line(o: dict[str, str]) -> str:
    """상담 기관 한 줄: 이름(링크) + 전화 + 설명."""
    name = f"[{o['name']}]({o['url']})" if o["url"] else o["name"]
    phone = f" ☎ {o['phone']}" if o["phone"] else ""
    return f"- **{name}**{phone}  \n  :gray[{o['desc']}]"


def show_help(domains: list[str]) -> None:
    """답변 아래 '도움받을 곳': 공통 기관 + 질문 분야 기관 (같은 기관은 한 번만)."""
    orgs, seen = [], set()
    for key in ["공통", *domains]:
        for o in config.HELP_ORGS.get(key, []):
            if o["name"] not in seen:
                seen.add(o["name"])
                orgs.append(o)
    with st.container(border=True):
        st.markdown("#### 도움받을 곳")
        st.markdown("\n".join(org_line(o) for o in orgs))


def guide_panel() -> None:
    """첫 화면 오른쪽 칸: 이용 순서 안내 (입력칸 옆 빈 공간을 채운다)."""
    with st.container(border=True):
        st.markdown("#### 이렇게 도와드려요")
        st.markdown("1. 겪고 있는 상황을 평소 말투로 적습니다.\n"
                    "2. 비슷한 판례와 관련 법 조문을 찾습니다.\n"
                    "3. 찾은 근거만으로 설명하고, 인용한 사건번호·조문이 실제 근거에 있는지 대조합니다.")
        st.markdown("직접 상담이 필요하면\n\n" + "\n".join(org_line(o) for o in config.HELP_ORGS["공통"]))


def intro() -> None:
    st.write("겪고 있는 생활 법률 문제를 문장으로 적으면, 비슷한 판례와 관련 조문을 찾아 근거와 함께 설명합니다.")
    st.caption("법령·판례 데이터 출처: 법제처 국가법령정보센터")


@st.dialog("비밀번호 확인", dismissible=False)
def password_dialog(expected: str) -> None:
    with st.form("login", border=False):
        pw = st.text_input("외부 공유용 비밀번호를 입력해 주세요", type="password")
        submitted = st.form_submit_button("확인", type="primary", width="stretch")
    if submitted:
        if hmac.compare_digest(pw.encode(), expected.encode()):
            st.session_state["authed"] = True
            st.rerun()
        st.error("비밀번호가 맞지 않습니다.")


def check_password() -> bool:
    """.env에 PASS_WORD가 있으면 비밀번호를 맞혀야 화면을 연다 (외부 공유용). 없으면 그대로 연다.

    맞히기 전에는 팝업 뒤에 화면 모양(소개, 빈 입력칸, 예시)만 흐리게 보여 주고 검색 기능은 만들지 않는다.
    """
    expected = os.environ.get("PASS_WORD", "")
    if not expected or st.session_state.get("authed"):
        return True
    intro()
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.pills("예시 질문", list(EXAMPLES), key="example_preview", disabled=True)
        st.text_area("상황을 적어 주세요", height=120, key="question_preview", disabled=True)
    with right:
        guide_panel()
    password_dialog(expected)
    return False


def doc_card(title: str, sub: str, parts: list[tuple[str, str]]) -> None:
    """근거 판례·조문 한 건: 제목만 보이는 토글, 펼치면 전체 글 (여러 건이어도 화면이 길어지지 않게).
    parts: (굵게 붙일 이름, 글) 목록. 이름이 빈 문자열이면 글만."""
    with st.expander(f"**{title}**  \n:gray[:small[{sub}]]" if sub else f"**{title}**"):
        for label, text in parts:
            st.write(f"**{label}** {text}" if label else text)


def fmt_date(d: str) -> str:
    """20061013 → 2006.10.13 (형식이 다르면 그대로)."""
    return f"{d[:4]}.{d[4:6]}.{d[6:]}" if len(d) == 8 and d.isdigit() else d


def prec_parts(searcher: Searcher, p: dict) -> list[tuple[str, str]]:
    """판시사항 → 판결요지 전체. 요지가 없는 하급심은 전문이 너무 길어 검색에 걸린 부분만 보여 준다."""
    full = searcher.full_doc("prec", p["doc_id"])
    parts = [(SECTION_LABEL[s], full[s]) for s in ("holding", "summary") if full.get(s)]
    return parts or [(SECTION_LABEL.get(c["section"], ""), c["text"]) for c in p["chunks"]]


def show_sources(searcher: Searcher, precs: list[dict], laws: list[dict]) -> None:
    st.markdown(f"## 근거 판례 {len(precs)}건")
    for p in precs:
        doc_card(f"{p['court']} {p['case_no']}", f"{fmt_date(p['date'])} 선고 {p['case_name']}",
                 prec_parts(searcher, p))
    st.markdown(f"## 관련 조문 {len(laws)}개")
    for l in laws:
        text = searcher.full_doc("law", l["doc_id"]).get("article") or " ".join(c["text"] for c in l["chunks"])
        doc_card(f"{l['citation']} {l.get('title', '')}".strip(), "", [("", text)])


def verify_badge(removed: list[str]) -> None:
    """인용 검증 결과 — 화면에서 유일하게 인주색을 쓰는 곳."""
    if removed:
        st.badge(f"근거에 없는 문장 {len(removed)}개를 지웠습니다", icon=":material/verified:", color="red")
    else:
        st.badge("모든 인용을 검색된 근거와 대조했습니다", icon=":material/verified:", color="red")


def show_answer(out: dict) -> None:
    verify_badge(out["removed"])
    st.markdown(out["markdown"])


def show_process(res: dict) -> None:
    with st.expander("검색 과정 보기 (재작성한 질문, 지운 문장, 호출 기록)"):
        rw = res["rewrite"]
        st.write(f"재작성: {rw.query}")
        st.write(f"분류 분야: {', '.join(rw.domains)}")
        st.write(f"법률 용어(조문 검색용): {', '.join(rw.terms)}")
        st.write(f"인용 검증으로 지운 문장: {len(res['out']['removed'])}개")
        for s in res["out"]["removed"]:
            st.write(f"- {s}")
        for u in res["usage"]:
            st.write(f"{u['schema']} · {u['model']} · {u['seconds']}초 · 입력 {u['prompt_tokens']} / "
                     f"출력 {u['output_tokens']} / 생각 {u['thoughts_tokens']} 토큰")


def show_judgment(j: dict) -> None:
    with st.container(border=True):
        st.markdown("### AI 판단 (참고용)")
        st.warning("근거 판례·조문만으로 만든 참고 의견입니다. 맹신하지 말고 전문가와 상담하세요.", icon="⚠️")
        st.caption(f"판단 모델: {j['model']} · 인용 검증으로 지운 문장 {len(j['removed'])}개")
        st.markdown(j["markdown"])


def judgment_area(res: dict, judge_model: str) -> None:
    """답변이 나온 뒤에만 보이는 'AI 판단 보기' 버튼. 누르면 한 번 만들어 결과에 저장한다."""
    if "judgment" in res:
        show_judgment(res["judgment"])
        return
    if not st.button("AI 판단 보기 (참고용)", key="judge", icon=":material/balance:",
                     help="찾은 판례·조문을 바탕으로 유리·불리한 점, 쟁점, 모아야 할 증거, 다음 행동을 정리합니다."):
        return
    llm = LLM()
    try:
        with st.spinner("AI가 근거를 검토하는 중..."):
            res["judgment"] = judge(res["question"], res["precs"], res["laws"], res["out"]["markdown"], llm,
                                    model=judge_model,
                                    procedure=procedure_docs(get_procedure(), res["rewrite"].domains))
    except Exception as e:      # API 오류를 화면에 알린다 (버튼은 남아 다시 누를 수 있다)
        st.error(f"AI 판단을 만들지 못했습니다: {type(e).__name__}: {str(e)[:300]}")
        return
    res["usage"] = res["usage"] + llm.usage
    st.rerun()      # 버튼을 숨기고 저장된 판단을 그린다


def show_result(res: dict, judge_model: str) -> None:
    """저장해 둔 직전 결과를 다시 그린다 (입력칸을 고치는 등 화면이 다시 실행돼도 답변이 사라지지 않게)."""
    st.divider()
    left, right = st.columns([3, 2], gap="large")
    with right:
        show_sources(get_searcher(), res["precs"], res["laws"])
    with left:
        show_answer(res["out"])
        show_help(res["rewrite"].domains)
        judgment_area(res, judge_model)
    show_process(res)


def search_and_answer(question: str, model: str, judge_model: str, status) -> None:
    """검색 → 근거 먼저 표시 → 답변. 끝나면 결과를 session_state에 저장한다.
    진행 안내는 결과 위 고정 자리(status)에 띄운다. 답변 칸에 띄우면 직전 답변이 바로 지워지기 때문이다.
    직전 답변·근거는 새 답변·근거가 그려질 때까지 흐리게 남는다."""
    st.session_state.pop("result", None)
    status.info("🔎 비슷한 판례와 관련 조문을 찾는 중입니다.")
    st.divider()
    left, right = st.columns([3, 2], gap="large")     # 휴대폰에서는 답변 → 근거 순으로 쌓인다
    searcher = get_searcher()
    res: dict = {"question": question}

    def on_sources(rw, precs: list[dict], laws: list[dict]) -> None:
        res.update(rewrite=rw, precs=precs, laws=laws)
        status.info("✍️ 찾은 근거로 답변을 작성하는 중입니다. 근거 자료를 먼저 확인해 보세요.")
        with right:
            show_sources(searcher, precs, laws)

    llm = LLM()
    try:
        out = run(question, searcher, llm, answer_model=model, on_sources=on_sources)
    except Exception as e:      # API 오류(503·429 등)를 화면에 그대로 알린다
        status.error(f"답변을 만들지 못했습니다: {type(e).__name__}: {str(e)[:300]}")
        return

    status.empty()
    with left:
        show_answer(out)
        show_help(res["rewrite"].domains)
    res.update(out=out, usage=list(llm.usage))
    st.session_state["result"] = res
    with left:
        judgment_area(res, judge_model)
    show_process(res)


def fill_example() -> None:
    if st.session_state.get("example"):
        st.session_state["question"] = EXAMPLES[st.session_state["example"]]
        st.session_state["example"] = None      # 채운 뒤 선택 표시는 해제한다


def main() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    st.title("판례비서")
    if not check_password():
        return
    intro()

    with st.sidebar:
        model = st.selectbox("답변 모델", config.ANSWER_MODEL_CHOICES,
                             index=config.ANSWER_MODEL_CHOICES.index(config.ANSWER_MODEL))
        st.caption(f"질문 재작성: {config.REWRITE_MODEL}")
        judge_model = st.selectbox("AI 판단 모델", config.JUDGE_MODEL_CHOICES,
                                   help="답변 아래 'AI 판단 보기'를 누를 때만 씁니다. Opus가 더 정교하고 비용은 약 2배입니다.")

    left, right = st.columns([3, 2], gap="large")     # 휴대폰에서는 입력 → 안내 순으로 쌓인다
    with left:
        # 폼 안 위젯에는 콜백을 달 수 없어 예시는 폼 밖(위)에 둔다
        st.pills("예시 질문", list(EXAMPLES), key="example", on_change=fill_example)
        # 입력칸 글자는 포커스가 빠지거나 제출할 때만 서버로 오므로, 버튼은 늘 켜 두고 빈칸은 제출 뒤에 안내한다
        with st.form("ask", border=False):
            question = st.text_area("상황을 적어 주세요", height=120, key="question",
                                    placeholder="예: 전세 계약이 끝났는데 집주인이 보증금을 안 돌려줘요")
            submitted = st.form_submit_button("찾아보기", type="primary", shortcut="Ctrl+Enter")
        st.caption(f"🔒 {config.PRIVACY_NOTICE}")
    with right:
        guide_panel()

    # 진행 안내 자리. 화면이 다시 실행될 때마다 같은 위치에 두어야 아래 결과 칸의 위치가 바뀌지 않는다
    status = st.empty()
    if submitted and question.strip():
        search_and_answer(question.strip(), model, judge_model, status)
        return
    if submitted:
        st.warning("상황을 적어 주세요.")
    if st.session_state.get("result"):
        show_result(st.session_state["result"], judge_model)


main()
