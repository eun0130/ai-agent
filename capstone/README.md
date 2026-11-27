# MM-RAG Studio — 로컬 멀티모달 RAG

PDF·이미지를 넣으면 **Text DB**(청크·문장)와 **Image DB**(그림·캡션) 두 개의 로컬 벡터 DB에 적재하고,
텍스트 질의 하나로 문장과 그림을 함께 찾아 보여 줍니다. 검색 결과는 AI 답변, 보고서, PowerPoint 로 확장할 수 있습니다.

- 임베딩: EmbeddingGemma 2 (`C:\models\embeddinggemma-2`, CPU · float32 · 오디오 인코더 제외)
- 벡터 DB: ChromaDB 두 개 (`chroma_db/text`, `chroma_db/image`)
- 생성(선택): `.env` 의 `OPENAI_API_KEY` 가 있으면 답변·보고서를 AI 가 작성. 없으면 검색과 추출형 보고서만

## 실행

```powershell
.\run.bat                       # 서버 실행 + 브라우저 열기 → http://127.0.0.1:8790/
```

처음 실행하면 프로젝트 폴더의 샘플 PDF 2개가 자동으로 적재됩니다(왼쪽 아래 진행 막대).

## 사용 방법

### 1. 자료 넣기
1. 왼쪽 **자료 추가** 상자에 PDF 나 이미지(png·jpg·webp)를 끌어다 놓거나, 클릭해서 고릅니다. 여러 개를 한 번에 넣어도 됩니다.
2. 단독 이미지를 넣을 때는 아래 **이미지 설명** 칸에 설명을 적으면 캡션으로 쓰여 검색이 잘 됩니다.
3. 진행 막대가 `파싱 → 텍스트 임베딩 → 이미지 임베딩 → DB 적재` 순서로 움직입니다.
   CPU 에서는 그림 1장에 약 15~20초가 걸립니다(같은 그림을 다시 넣으면 캐시를 써서 바로 끝남).
4. 끝나면 **라이브러리**에 문서가 나타나고, 위쪽 Text DB / Image DB 숫자가 늘어납니다.

### 2. 검색하기
1. 가운데 검색창에 질문을 씁니다. 한국어로 물어도 영어 문서를 찾습니다.
   예) `솔더 보이드가 보이는 초음파 검사 이미지`, `다이 기울기는 어떻게 측정했나?`
2. 검색창 아래 옵션
   - **텍스트 DB / 이미지 DB**: 어느 DB 를 검색할지
   - **AI 답변**: 근거를 바탕으로 답변 생성(키가 있을 때)
   - **텍스트 / 이미지 개수**: 결과 수
   - 라이브러리의 체크박스로 **검색할 문서 범위**를 좁힐 수 있습니다.

### 3. 결과 보기
- **AI 답변**: 문장 끝 `T1` `I2` 칩을 누르면 해당 근거 카드로 이동합니다(T = 텍스트, I = 그림).
- **시각 근거(그림 카드)**: 그림을 누르면 원본 크기 그림과 **원본 페이지에서 그림 위치를 표시한 화면**이 함께 열립니다.
- **텍스트 근거**: 질문과 가장 가까운 문장이 노랗게 표시됩니다. **페이지 보기**를 누르면 원본 PDF 페이지에서
  핵심 문장(노랑)과 청크 범위(청록)를 칠해서 보여 줍니다.
- 카드의 색 막대와 **왜 이 결과인가?** 표는 어떤 검색 신호가 순위에 얼마나 기여했는지 보여 줍니다.

### 4. 보고서 · PowerPoint
1. 결과 맨 아래 **보고서로 확장**에서 **PowerPoint로도 만들기**를 켜거나 끄고 **보고서 생성**을 누릅니다.
2. 화면에 요약 · 소제목 · 그림 · 결론 · 출처를 갖춘 보고서가 나타납니다.
3. PPT 를 켰다면 **PowerPoint 내려받기**, 껐다면 나중에 **이 보고서를 PowerPoint로 만들기**를 누르면 됩니다
   (보고서를 다시 생성하지 않고 그대로 변환). 파일은 `data/reports/` 에도 저장됩니다.
   PPT 구성: 표지 → 핵심 요약 → 절별 슬라이드(본문 + 그림) → 그림 근거 → 결론 → 출처 표.

## 검색 방식 (EmbeddingGemma 2 활용)

| DB | 신호 | 설명 |
|---|---|---|
| Text DB | 청크 벡터 | 질의(`SearchQuery` 프롬프트) ↔ 청크(`Document` 프롬프트) |
| | 문장 벡터 | 문장 단위 인덱스. 긴 청크 속 한 문장도 놓치지 않고, 핵심 문장 하이라이트에 사용 |
| | BM25 | 모델명·약어·수치처럼 정확히 일치해야 하는 키워드 |
| Image DB | 시각(interleaved) | 캡션·페이지 제목 + 이미지를 **한 입력으로** 임베딩한 벡터 |
| | 캡션 벡터 | 질의 ↔ 그림 캡션 텍스트 |
| | 페이지 연결 | 상위 텍스트 근거와 같은 페이지에 있는 그림 |

- 텍스트↔텍스트와 텍스트↔이미지 점수는 분포가 달라 원점수를 더하지 않고 **가중 RRF**(순위 융합)로 합칩니다.
- 그림은 **MMR**로 골라 같은 그림의 패널이 결과를 독점하지 않게 합니다.
- PDF 의 반복 머리글·꼬리글은 청크와 그림 문맥에서 제외합니다.
- 가중치·후보 수 등은 `mmrag/config.py` 에서 바꿉니다.

이미지 벡터 방식 비교(`eval_images.py`, 질의 14개):

| 방식 | Hit@1 | Hit@3 | MRR |
|---|---|---|---|
| 이미지만 (visual) | 0.21 | 0.43 | 0.367 |
| 캡션 + 이미지 (interleaved) | 0.93 | 1.00 | 0.952 |
| interleaved + 캡션 융합 (채택) | 0.93 | 1.00 | 0.964 |

평가 질의는 캡션을 보고 작성했으므로 캡션 신호에 유리하게 치우쳐 있습니다. 캡션이 없는 그림에서는 차이가 더 작을 수 있습니다.

## 명령줄 도구

```powershell
.venv\Scripts\python.exe ingest.py              # 루트의 PDF 전부 적재 (--dry-run: 파싱 결과만)
.venv\Scripts\python.exe search.py "die tilt"   # 터미널에서 검색, 신호별 순위 표시
.venv\Scripts\python.exe eval_images.py         # 이미지 검색 방식 비교
.venv\Scripts\python.exe test_embed.py          # 모델 로드·dtype·device 확인
```

## 구조

```
server.py            웹 서버 (표준 라이브러리 http.server, 포트 8790)
static/              화면 (index.html · style.css · app.js, 빌드 없음)
mmrag/
  config.py          설정값 (경로·가중치·모델)
  embedder.py        EmbeddingGemma 2 로드·임베딩, 이미지 벡터 캐시
  parsing.py         PDF 텍스트 블록·이미지·캡션 추출, 단독 이미지
  chunking.py        페이지 단위 청킹, 문장 분할
  pipeline.py        적재 파이프라인 (파싱 → 임베딩 → 두 DB)
  store.py           Text DB / Image DB (ChromaDB)
  retrieval.py       하이브리드 검색 (RRF · BM25 · MMR)
  answer.py          근거 기반 답변
  report.py          보고서 생성 · PowerPoint 변환
  preview.py         근거 위치를 칠한 페이지 이미지
  llm.py             OpenAI Responses API (urllib)
data/                uploads · images · reports · cache (생성물)
chroma_db/           text · image (생성물)
```

## 설치 (처음 한 번)

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe torch --index-url https://download.pytorch.org/whl/cpu
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

## 외부 전송

검색은 모두 로컬에서 합니다. **AI 답변·보고서 생성을 켰을 때만** 검색된 청크 원문과 상위 그림(최대 3장, 축소본)이
OpenAI API 로 전송됩니다. 끄면 외부로 나가는 데이터가 없습니다.
