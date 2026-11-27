# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 개요

rag-lab(`rag-sim/`): PDF 업로드 → 파싱 → 청킹 → 임베딩·적재 → 검색·답변 생성을 단계별로 보여 주는 교육용 RAG 웹 앱. Python 표준 라이브러리 HTTP 서버 + 빌드 없는 HTML/CSS/JS. 상위 저장소(`samsung_ds_btrack`)에는 `agent-sim`, `line-sim`도 있지만 서로 독립된 앱이다.

## 실행

```powershell
python -m pip install -r requirements.txt   # chromadb, pypdf, typesafe-sdk(선택: Jev 리랭커)
python app.py                                # 또는 .\run.bat → http://127.0.0.1:8765/
```

- `app.py`의 `check()`가 chromadb·pypdf 설치와 `OPENAI_API_KEY` 존재를 먼저 확인하고, 없으면 `input()`으로 대기한다.
- 테스트·린트·빌드 설정은 없다. 확인은 앱을 실행해 브라우저에서 한다.
- `static/` 수정은 브라우저 새로고침, Python 수정은 서버 재시작이 필요하다.
- `.env`(API 키), `data/`(업로드 PDF), `chroma_db/`(벡터 DB)는 읽지 않는다(README 지침).

## 아키텍처

호출 흐름: `static/app.js` → `lab/web.py`(라우팅·상태) → 기능 모듈(`parsing` / `chunking` / `llm` / `store` / `answer`).

- **상태 분리**: 파싱·청킹 결과는 `web.py`의 모듈 전역 `STATE` dict(서버 메모리, 단일 문서)에만 있고 재시작하면 사라진다. ChromaDB(`chroma_db/`, 컬렉션 `rag_lab`, cosine)에는 적재된 청크만 남는다. `/api/status`가 두 상태를 합쳐 돌려주며, 프런트는 새로고침 시 이를 읽어 화면을 복원한다.
- **단계 의존**: `/api/chunk`는 `STATE["doc"]`, `/api/embed`는 `STATE["chunks"]`를 요구한다. 새 업로드는 `STATE`를 초기화한다(DB는 유지).
- **라우팅**: `do_GET`/`do_POST`의 if 체인으로 직접 분기한다. 새 API는 여기에 경로를 추가하고 `_api_*` 메서드를 만든다. multipart는 `cgi` 모듈(3.13에서 제거) 대신 `_read_upload`에서 직접 파싱한다.
- **외부 호출은 `lab/llm.py`뿐**: OpenAI SDK 없이 `urllib`로 호출한다. 임베딩은 `/v1/embeddings`(`EMBED_BATCH` 단위 배치), 생성은 Responses API(`/v1/responses`, `reasoning.effort: none`, `store: false`)를 쓴다. 모델이 `temperature`를 거부하면 `_STATE`에 기록해 이후 생략한다. 429/5xx와 네트워크 오류는 지수 백오프로 재시도하고, `_explain`이 오류를 한국어 한 줄 메시지로 바꾼다.
- **벡터 저장**: Chroma 기본 임베딩 함수를 쓰지 않고 앱에서 계산한 벡터를 넣는다. ID는 `"{문서명}#{청크 index}"`이고 `col.add`(upsert 아님)로 적재한다. 메타데이터(`document`, `chunk_index`, `page`, `strategy`, `n_chars`)가 검색 결과의 출처 표시와 문서별 조회·삭제(`where={"document": ...}`)에 쓰인다. 검색 점수는 `1 - cosine distance`다.
- **청킹**(`chunking.py`): `fixed` / `structure`(정규식 `_HEADING`으로 제목 줄 경계) / `paragraph`(빈 줄 경계) / `semantic`. 오버랩은 없다. `semantic`만 API를 호출한다. 문장(`keysent.split_sentences`, 글자 적은 조각은 `_merge_fragments`로 병합)을 임베딩하고, 인접 유사도가 `config.SEMANTIC_CUT_PERCENTILE`(20) 백분위 이하인 경계에서 자른다. 길이 상한도 문장 경계에서 적용한다. 문장 벡터는 `doc["_sentence_vectors"]`에 캐시하므로 크기만 바꿔 다시 자를 때는 API를 다시 부르지 않는다. 차트용 정보는 `chunk_with_info`가 돌려주고, `/api/chunk` 응답의 `semantic` 필드로 전달한다. `_split_long`은 상한 초과 덩어리를 자르고 짧은 꼬리를 앞 조각에 붙이며, `_merge_short`는 목차처럼 잘게 쪼개진 구조 경계 조각을 묶는다. 청크의 `page`는 `parsing.page_of`가 전체 텍스트 오프셋으로 계산한다. 페이지는 `"\n"` 1자로 이어 붙였다고 가정하므로, `parse_pdf`의 join 방식을 바꾸면 `page_of`도 함께 바꿔야 한다.
- **파싱**(`parsing.py`): pypdf 기본 추출만 사용한다(OCR·표 복원 없음). `THIN_PAGE_CHARS`(120자) 미만 페이지를 "글자가 거의 없는 페이지"로 표시한다.
- **핵심 문장**(`keysent.py`): `/api/search`가 검색된 청크의 문장들을 임베딩해, 청크마다 질문과 가장 가까운 문장의 위치(UTF-16 오프셋)를 `key_sentence`로 붙인다. 프런트는 이 문장을 `<mark class="key">`로 표시한다. 실패해도 검색 결과는 `key_error`와 함께 반환한다.
- **HyDE**(`hyde.py`): `/api/search`에 `hyde: true`를 주면 `hyde.hypothetical`이 영문 가상 답변을 생성하고, 그 벡터로 한 번 더 검색해 응답의 `hyde` 필드(`hypothetical`, `hits`, `overlap`, `answer`)에 담는다. 기존 결과는 최상위 필드에 그대로 둔다. 핵심 문장은 양쪽 모두 **질문** 벡터 기준으로 한 번의 임베딩 호출로 계산하고, 두 답변은 `ThreadPoolExecutor`로 동시에 생성한다. 프런트는 `#compare.split` 2열(좌: `#hits`, 우: `#hyde-hits`)로 표시한다.
- **리랭킹**(`rerank.py`): `mode: "rerank"`면 벡터 검색으로 `candidates`개(`config.RERANK_CANDIDATES`)를 꺼내 OpenAI Decisions API(`POST /v1/decisions`, `gpt-6-luna`)에 보낸다. 청크마다 `predicate` 질문 하나를 만들어 한 번에 요청하고, 돌아온 `probability`로 정렬한다(동점이면 벡터 순위 순). `refusal` 답은 0점으로 처리한다. 최상위 `hits`는 벡터 후보 전체(`rerank_rank` 포함)이고, `rerank.hits`는 상위 k개(`rerank_score`, `vector_rank`)다. 핵심 문장과 답변은 리랭킹 상위 k개에만 만든다. 프런트는 `#compare.rerank`(1fr:4fr)로 표시한다. HyDE와 리랭킹은 함께 쓸 수 없다. 리랭커는 `reranker` 파라미터로 고른다. `decisions`는 기본값이고 `urllib`로 호출한다. `jev`는 TypeSafe Jev로, `typesafe-sdk`의 `TypeSafeClient.system_one`에 청크마다 `Noul` 질문을 보내고 `answer.noul` 값으로 정렬한다. 이 앱에서 외부 SDK를 쓰는 유일한 예외이며, import는 지연 로딩한다. 키는 `config.typesafe_key()`가 읽는다. SDK나 키가 없으면 `rerank.jev_status()`가 사용 불가로 보고하고, `/api/status`의 `rerankers`로 프런트에 전달한다. SDK 오류는 `_jev_error`가 `llm.LLMError`로 바꾼다.
- **MCP 서버**(`mcp_server.py`): `lab/retrieve.search`(벡터 검색만, 기본 k=3)를 stdio MCP 도구 `search_semiconductor_documents`로 노출한다. 표준 라이브러리로 JSON-RPC를 줄 단위로 직접 처리하며 `mcp` 패키지는 쓰지 않는다. stdout은 MCP 메시지 전용이라, 로그는 stderr로 보내고 검색 중 출력도 `redirect_stdout(sys.stderr)`로 막는다. `--http`를 주면 같은 처리기(`_dispatch`)로 Streamable HTTP 로컬 서버를 띄운다. 주소는 `127.0.0.1:8780`, 엔드포인트는 `POST /mcp`이고, 헬스 체크는 `GET /health`다. 응답은 JSON만 쓰고 SSE와 세션은 없으며, 로컬이 아닌 Origin은 403으로 거절한다. `run_mcp.bat`이 이 모드로 실행한다. `../agent-sim/mcp_catalog.json`에서 `rag_semiconductor`(stdio, 상대 경로)와 `rag_semiconductor_http`(URL)가 이 서버를 가리키므로, 파일명·위치·포트를 바꾸면 두 항목도 고친다.
- **설정**: 모델명, 포트, 청크 크기 범위, K 상한 등은 `lab/config.py`에 모여 있다. 화면에서 고르는 값(전략·크기·K)은 서버에서 이 범위로 clamp한다. 답변 프롬프트(근거만 사용, 세 문장 이내, `[근거 n]` 표기)는 `lab/answer.py`의 `PROMPT`에 있다.

## 관례

- 코드 주석, docstring, 서버 로그, 사용자 메시지는 모두 한국어로 쓴다.
- 외부 의존성을 늘리지 않는 방향이다(SDK 대신 표준 라이브러리). 패키지를 추가하면 `requirements.txt`와 `app.py`의 `check()`도 함께 갱신한다.
- API 엔드포인트를 추가하거나 바꾸면 README의 API 목록도 갱신한다.
