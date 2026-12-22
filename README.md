# 판례비서 — 생활 법률 판례·법령 검색

국가법령정보 공동활용 Open API(open.law.go.kr)에서 **생활 분쟁 분야별 법령 조문과 판례**를 내려받아
JSONL로 정리하고, 일상 문장으로 비슷한 판례와 관련 조문을 찾는 하이브리드 검색(임베딩 + BM25)을 제공합니다.

> 수집 데이터와 검색 색인(`data/`, 약 1.7GB)은 저장소에 포함하지 않습니다.
> 아래 1 → 2 → 3 순서대로 직접 만들어야 합니다 (수집 1~2시간 + 색인 GPU 기준 약 35분).

기본 분야: 임대차 · 폭행·시비 · 명예훼손·온라인 · 지인 간 돈거래 · 중고거래·사기 · 임금·근로 · 이웃·생활 · 교통사고

## 1. 인증값(OC) 발급 (최초 1회)

1. https://open.law.go.kr 회원가입
2. 상단 **OPEN API → OPEN API 신청**에서 활용 신청
   - **서버 IP/도메인**: 스크립트를 실행할 PC의 공인 IP를 적습니다(네이버에 "내 IP" 검색).
     집·학교·카페처럼 네트워크가 바뀌면 IP도 바뀌므로, 인증 오류가 나면 IP 등록부터 확인하세요.
   - 사용할 API는 **법령**과 **판례**를 체크
3. 승인 후 **OC = 신청 시 직접 지정한 API인증키**입니다 (OPEN API 신청정보 -> API인증키(OC))

## 2. 실행

```bash
pip install -r requirements.txt

# 키 설정: .env.example을 .env로 복사한 뒤 LAW_OC(와 답변 생성용 GEMINI_API_KEY 등)를 채운다
Copy-Item .env.example .env        # macOS / Linux: cp .env.example .env

python collect.py check            # 인증 확인 (✅가 나오면 OK)
python collect.py domains          # 분야 목록
python collect.py all -d 임대차     # 한 분야만 먼저 받아보기 (추천)
python collect.py all              # 전체 분야 (판례 수천~1만여 건, 1~2시간)
python collect.py stats            # 분야별·법원별 수집 현황
python collect.py laws --refresh   # 법 개정 반영해 법령 다시 받기
python collect.py build            # API 호출 없이 data/raw/ 원본만으로 processed 다시 만들기 (파서 수정 후)
```

`-d`는 여러 번 쓸 수 있습니다: `python collect.py precs -d "지인 간 돈거래" -d 폭행·시비`

중간에 끊겨도 **다시 실행하면 받은 것은 건너뛰고 이어서** 받습니다. 분야를 나눠 여러 번 받아도 결과 파일에 누적됩니다.

## 3. 검색 색인 만들기와 검색

색인 생성과 검색에는 PyTorch가 필요합니다. GPU(CUDA)를 쓰려면 `requirements.txt` 주석대로 CUDA 빌드를 먼저 설치하세요.
GPU가 없으면 `config.py`의 `EMBED_DEVICE`를 `"cpu"`로 바꿉니다 (판례 임베딩이 훨씬 오래 걸립니다).

```bash
python index.py --only law     # 조문 색인만 (1분 이내, 동작 확인용)
python index.py                # 조문·판례 모두 (판례 임베딩은 GTX 1060 기준 약 35분, 끊겨도 이어서 계산)

python search.py "전세 계약이 끝났는데 집주인이 보증금을 안 돌려줘요"
python search.py "층간소음 때문에 윗집에 항의하다 다퉜어요" -d 이웃·생활 -d 폭행·시비
```

조문 검색은 질문 문장 외에 두 가지를 더 씁니다: 상위 판례가 인용한 참조조문(`REF_BOOST_WEIGHT`배로 반영),
재작성 단계가 뽑은 법률 용어(예: 폭행죄, 정당방위).

### 답변 생성 · 화면 · 평가

`.env`에 쓰는 모델의 키를 넣습니다: 질문 재작성 `ANTHROPIC_API_KEY`(Haiku), 답변 `GEMINI_API_KEY` / `GROQ_API_KEY` /
`ANTHROPIC_API_KEY`(모델 이름 접두사: 없음 = Gemini, `groq:`, `claude:`). 모델은 `config.py`의 `REWRITE_MODEL`, `ANSWER_MODEL`.

```bash
python answer.py "알바했는데 사장이 마지막 달 월급을 안 줘요"   # 재작성 → 검색 → 답변 → 인용 검증
streamlit run app.py                                            # 화면
python evaluate.py eval/results -a groq:qwen/qwen3.8-27b --sleep 15   # 평가 질문셋 40문항 (이어받기)
python evaluate.py eval/val --questions eval/validation.jsonl   # 검증 질문셋 80문항 (튜닝에 쓰지 않음)
python evaluate.py eval/results --skip-rewrite                  # 재작성(LLM) 없이 ① 검색만
```

> Groq 무료 티어는 모델마다 **하루 요청 수 한도**가 있습니다(qwen3.8-27b는 100회). Groq 모델로 답변을 측정하면
> 하루에 끝나지 않을 수 있으니, 같은 명령을 다음 날 다시 실행해 이어서 측정하세요.

### 다른 사람에게 화면 공유 (터널)

내 PC에서 띄운 화면을 [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) 빠른 터널로 외부에 엽니다.
`.env`에 `PASS_WORD`를 넣으면 화면을 열 때 비밀번호를 묻습니다(없으면 묻지 않음).

```powershell
winget install --id Cloudflare.cloudflared       # 최초 1회
streamlit run app.py                             # 창 1
cloudflared tunnel --url http://localhost:8501   # 창 2: 출력되는 https://….trycloudflare.com 주소를 공유
```

> 질문할 때마다 내 API 키로 요금이 나갑니다(Sonnet 답변 기준 약 $0.02). 주소는 실행할 때마다 바뀌고,
> 창 2를 닫으면 외부 접속이 끊깁니다. `.env`를 고친 뒤에는 `streamlit`을 다시 시작해야 반영됩니다.

## 4. 결과물

```
data/
├─ raw/                         # API 원본 (재가공용, 지우지 말 것)
│  ├─ laws/<법령명>.json
│  ├─ prec_index.jsonl          # 판례 목록
│  └─ prec/<판례일련번호>.json
├─ processed/                   # ← RAG에서 쓰는 파일
│  ├─ law_articles.jsonl        # 조문 1개 = 1줄
│  └─ precedents.jsonl          # 판례 1건 = 1줄
└─ index/{law,prec}/            # 검색 색인 (python index.py 로 생성)
```

**law_articles.jsonl** 한 줄 예시
```json
{"id": "...", "law_name": "주택임대차보호법", "article": "제3조의2", "title": "보증금의 회수",
 "chapter": "제1장 총칙", "text": "제3조의2(보증금의 회수) ...", "effective": "20250101",
 "citation": "주택임대차보호법 제3조의2", "domains": ["임대차"]}
```

**precedents.jsonl** 주요 필드

| 필드 | 내용 | RAG에서의 쓰임 |
|---|---|---|
| `case_no`, `court`, `date` | 사건번호·법원·선고일 | 답변의 출처 표기, 인용 검증 |
| `holding` | 판시사항 | 검색 대상 |
| `summary` | 판결요지 | **검색의 핵심** (짧고 요점 정리됨) |
| `ref_articles` | 참조조문 | 판례 ↔ 조문 연결 |
| `full_text` | 판례 전문 | 필요 시 청크로 나눠 검색 |
| `domains` | 수집된 분야 (여러 개 가능) | 질문 분류 후 해당 분야만 검색 |
| `matched` | 어떤 키워드·참조법령으로 수집됐는지 | 데이터 품질 점검 |

> 하급심 판례는 판시사항·판결요지가 비어 있는 경우가 많습니다. 이 경우 `full_text`를 청크로 잘라 씁니다.

## 5. 수집 범위 바꾸기

`config.py`의 `DOMAINS`에 분야를 추가하거나 고치면 됩니다.

```python
"반려동물": {
    "laws": ["동물보호법"],              # 수집할 법령 (law.go.kr 표기 그대로)
    "ref_laws": ["동물보호법"],          # 이 법을 참조조문으로 인용한 판례
    "keywords": ["개물림", "맹견"],      # 본문에 이 키워드가 들어간 판례
    "supreme_only": False,              # True = 대법원 판례만
},
```

- **형법·민법은 `ref_laws`에 넣지 마세요.** 이 법을 인용한 판례가 수만 건이라 분야와 무관한 판례가 섞입니다. 대신 `keywords`로 좁히세요.
- 결과가 너무 많은 키워드(형사 사건 등)는 `supreme_only: True`로 대법원 판례만 받으면 용량과 품질이 같이 좋아집니다.
- `MAX_PREC_PER_QUERY`: 검색 조건 하나당 최대 건수 (기본 5000)
- `LAW_ARTICLE_ONLY`: 일부 조문만 쓸 법령 (예: 특정범죄가중처벌법은 교통 조문 3개만). 바꾼 뒤 `python collect.py build` → `python index.py --only law --rebuild`

## 6. 문제 해결

| 증상 | 원인·조치 |
|---|---|
| `JSON이 아닌 응답: 사용자 정보 검증에 실패...` | OC 오타, 미승인, 또는 **등록 IP와 현재 IP 불일치** |
| `'○○' 법령을 찾지 못함` | config.py의 법령명이 정식 명칭과 다름 (띄어쓰기는 무시됨) |
| `본문을 받지 못한 판례 N건` | 국세청 등 일부 출처는 HTML로만 제공 → 자동 제외 |
| 수집 도중 연결 끊김 | 다시 실행하면 이어받음. 반복되면 `REQUEST_INTERVAL`을 늘리세요 |

## 출처 표기

법령·판례 데이터 출처: 법제처 국가법령정보센터 (공공저작물). 서비스 화면에 출처를 표기하세요.
