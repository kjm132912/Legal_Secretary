# 판례비서 (Legal_Secretary)

일상 법률 분쟁(전월세, 시비·폭행, 지인 간 돈거래 등)을 겪는 일반인이 상황을 문장으로 적으면,
비슷한 판례와 관련 법 조문을 찾아 근거(사건번호·조문)가 달린 설명을 돌려주는 RAG 서비스.
AI 미니 프로젝트로 진행 중.

## 현재 진행 상황
- [x] 주제·기획서 작성
- [x] 법령·판례 수집 스크립트 작성 (가짜 응답으로만 테스트함)
- [x] OC 인증값 발급 후 실제 API로 수집 (법령 23개·조문 2,795개, 판례 12,147건. 특가법은 교통 조문 3개만)
- [x] 실제 응답 구조 확인 후 파서 보정 (날짜·법원명 통일, 중복·빈 조문 제거, `collect.py build`)
- [x] 검색 (임베딩 + BM25 하이브리드) + 튜닝 (데모 질문 기준점 `docs/baseline/` 대비)
- [x] 답변 생성 + 질문 재작성(Claude Haiku 5.5, 12-22 qwen에서 변경) + 인용 검증 — 답변 기본 모델 Claude Sonnet 5.5 (12-22 확정)
- [x] Streamlit 화면 (`app.py`, 사이드바에서 답변 모델 선택)
- [x] 평가 질문셋 40문항으로 1차 측정 (`eval/results.md`)
- [x] Claude API 비교 → 답변 모델 확정, 판례 보강(17,842건), 검증 질문셋 80문항(`eval/validation.*`, 튜닝에 쓰지 않음)
- [x] 1차 기획서 (`docs/기획서.md`·`.pdf`)
- [x] 시스템 완성 후 추가: 근거 전체 글, 비밀번호 팝업, 상담 기관 안내, AI 판단(참고용, 절차법 15개 조문) — 개발기록 18~28
- [ ] 성능 개선: 조문 검색 순위(참조조문 보강 방식), 응답 시간, 인용 검증 오탐 ← **다음 작업**

## 핵심 결정 사항 (바꾸기 전에 먼저 물어볼 것)
- **LLM은 Claude API로.** (2026-12-15 로컬 LLM → 클라우드 API, 12-18 Gemini, 12-22 Claude로 확정)
  - 재작성 `claude:claude-haiku-5-5`, 답변 기본 `claude:claude-sonnet-5-5` (화면에서 Gemini·Groq도 선택 가능).
  - `anthropic` SDK 구조화 출력 + pydantic 스키마. 키는 환경변수(`ANTHROPIC_API_KEY` 등)로만 다룬다.
  - 가상 질문만 쓴다. **유료 API 대량 호출(평가셋 전체 등)은 비용을 알리고 먼저 묻는다.**
- **검색:** 한국어 문장 임베딩(KR-SBERT `snunlp/KR-SBERT-V40K-klueNLI-augSTS`) + FAISS + BM25(kiwipiepy 형태소)를 RRF로 섞은 하이브리드.
- **답변은 검색된 근거만 사용.** 답변에 나온 사건번호·조문이 검색 결과에 실제로 있는지 코드로 검증하고, 없으면 해당 문장을 제거한다. 이게 이 프로젝트의 핵심 차별점.
- **법률 자문이 아닌 정보 제공.** 답변에 고지문을 넣고, 기본 답변에서는 개별 판단을 하지 않는다.
  - AI 판단(유리·불리한 점, 쟁점, 증거, 다음 행동)은 사용자가 답변 뒤 버튼을 눌렀을 때만, 경고와 함께 별도 칸에 보여 준다 (2026-12-23).
    승소 확률·가능성 등급·금액·처벌 수위는 쓰지 않고, 인용 검증을 똑같이 적용한다. 절차법(`procedure_articles.jsonl`)은 판단 근거에만 쓴다.
- **판례 검색은 판결요지 중심.** 하급심처럼 요지가 없는 판례는 전문을 문단 단위로 잘라 쓴다.

## 데이터
- 출처: 국가법령정보 공동활용 Open API (open.law.go.kr). 인증값은 `LAW_OC`.
- 등록 IP와 실행 PC의 IP가 다르면 인증이 실패한다.
- 대상 분야 8개 (`config.py`의 `DOMAINS`): 임대차, 폭행·시비, 명예훼손·온라인, 지인 간 돈거래,
  중고거래·사기, 임금·근로, 이웃·생활, 교통사고
- 형법·민법은 인용 판례가 너무 많아 `ref_laws`에 넣지 않고 `keywords`로만 좁혀서 수집한다.

### 파일 구조
```
config.py        # 분야별 수집 대상 + 청크·검색 설정
lawapi.py        # API 클라이언트 + 응답 파서 (네트워크와 파싱 분리)
collect.py       # 수집 CLI: check / domains / laws / precs / all / build / stats, -d 분야, --refresh
chunker.py       # 판례·조문 → 검색용 청크 (순수 로직)
index.py         # 색인 생성: data/processed → data/index/{law,prec}/ (FAISS + BM25 토큰)
search.py        # 하이브리드 검색 (임베딩 + BM25 → RRF, 전문 가중치·중복 제거·참조조문 보강)
demo_search.py   # 데모 질문 6개 검색 결과 저장 (개선 전후 비교용)
llm.py           # LLM 호출: "groq:" 접두사 = Groq, 없으면 Gemini. JSON 스키마, 재시도, 토큰 기록
answer.py        # 재작성 → 검색 → 답변 → [판례N]/[조문N] 치환 + 인용 검증 (CLI)
app.py           # Streamlit 화면
evaluate.py      # 평가 질문셋 측정 (① 검색 ② 재작성+검색 ③ 답변, 이어받기)
archive/         # 끝난 일회용 스크립트 (compare_rewrite.py, compare_answer.py: 모델 비교)
eval/            # 평가 질문셋(questions.jsonl/md, 정답 기준 포함)과 결과(results.*)
tests/           # pytest (API는 mock)
docs/개발기록.md  # 처음 작성한 코드를 고친 내역 (기획서·발표용)
docs/baseline/   # 데모 질문 검색 결과 기준점 (before / after)
data/raw/        # API 원본 캐시 — 수정·삭제 금지 (재수집에 시간이 오래 걸림)
data/processed/  # RAG 입력: law_articles.jsonl, precedents.jsonl
data/index/      # 검색 색인 (판례 청크 166,931, 조문 청크 4,592). 판례 임베딩 GPU 약 35분
```

### 주요 스키마
- `law_articles.jsonl`: id, law_name, article, title, chapter, text, effective, citation, domains
- `precedents.jsonl`: id, case_name, case_no, date, court, case_type, judgment_type,
  holding(판시사항), summary(판결요지), ref_articles, ref_precedents, full_text, domains, matched

## 개발 환경
- Windows + PowerShell, VS Code
- conda 환경: `bucheon` (`conda activate bucheon`)
  - Claude Code 셸에서는 `conda`가 잡히지 않으므로 `C:\Users\Woori\anaconda3\envs\bucheon\python.exe`를 직접 실행한다.
    패키지 설치도 `python.exe -m pip`로 한다.
- PyTorch: `torch 2.14.1+cu126` (GTX 1060 3GB)
- 비밀값(`LAW_OC`, `GEMINI_API_KEY`, `GROQ_API_KEY`)은 프로젝트 루트 `.env`에 둔다 (`config.py`가 `python-dotenv`로 읽음).
  배포용 예시는 `.env.example`. 이미 설정된 환경변수가 있으면 그 값이 우선한다.
- 명령어 예시는 PowerShell 기준으로 쓸 것

---

# 작업 지침

## 소통
- 한국어로 답한다. 코드 주석과 사용자에게 보이는 메시지도 한국어로 쓴다.
- 코드를 고치기 전에 무엇을 왜 바꾸는지 한두 줄로 먼저 말한다.
- 요구사항이 모호하면 추측해서 크게 만들지 말고 먼저 묻는다.
- 여러 파일에 걸친 큰 변경은 계획부터 보여주고 승인받은 뒤 진행한다.

## 코드 작성
- Python 3.10 이상, 타입 힌트를 사용한다.
- 함수는 작게 쓰고, 네트워크·파일 I/O와 순수 로직(파싱, 변환)을 분리해서 테스트하기 쉽게 만든다.
- 요청받은 범위만 수정한다. 관련 없는 리팩터링, 이름 변경, 포맷 정리를 끼워 넣지 않는다.
- 하드코딩 대신 설정은 `config.py`에, 비밀값은 환경변수에 둔다.
- 새 라이브러리를 추가하기 전에 먼저 묻고, 추가하면 `requirements.txt`에 반영한다.
- 기존 코드 스타일(이모지 진행 메시지, 이어받기 지원, 재시도 처리)을 유지한다.

## 테스트와 검증
- 코드를 바꾼 뒤에는 실제로 실행해서 확인하고, 실행 결과를 보고한다. "아마 될 것"이라고 하지 않는다.
- 파서를 바꿀 때는 `data/raw/`의 실제 응답 샘플로 확인한다.
- 외부 API를 테스트할 때는 소량(`display=1`, 한 분야)으로 먼저 돌린다. 대량 호출은 하기 전에 묻는다.
- 테스트는 `tests/`에 두고 pytest로 돌린다. API는 가짜 응답(mock)으로 대체한다.

## 하지 말 것
- `data/raw/` 삭제·덮어쓰기
- `LAW_OC` 값이나 `.env`를 코드, 로그, 커밋에 넣기
- 사용자 확인 없이 `git push`, `git reset --hard`, 파일·폴더 삭제
- 판례번호·조문을 기억으로 지어내기. 예시가 필요하면 수집된 데이터에서 가져온다.
- LLM API 키를 코드, 로그, 커밋에 넣기
- 사용자 확인 없이 유료 LLM API를 대량 호출하기 (평가셋 전체 실행 등은 먼저 비용을 알리고 묻는다)

## 개발기록
- 처음 작성한 코드를 이후 고치면 `docs/개발기록.md`에 1건 = 1항목으로 추가한다 (지시 없어도).
  형식: 맥락/문제 · 대안 · 선택과 근거 · 효과(가능하면 수치, 전후 비교). 설계 결정만 바뀐 것은 제외.
- 검색을 바꾸면 `python demo_search.py docs/baseline/<이름>`으로 기준점과 비교한다.

## Git
- 커밋은 기능 단위로 작게 나누고, 메시지는 한국어로 `[분류] 내용` 형식으로 쓴다.
  예: `[수집] 판례 본문 재시도 로직 추가`, `[검색] BM25 하이브리드 적용`
- `.gitignore`에 `data/`, `.env`, `__pycache__/`, `*.faiss`, 모델 가중치 파일을 넣는다.
