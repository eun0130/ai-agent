# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 개요

agent-lab — LLM(OpenAI Responses API)에 도구를 주고 일을 맡기는 로컬 웹앱. 화면은 세 탭(도구 · MCP · 에이전트)이며, 모든 UI 문구·지시문·주석은 한국어다.

**파이썬 표준 라이브러리만 쓴다.** 외부 패키지(`requests`, `openai` 등)를 추가하지 않는다. HTTP는 `urllib`, 서버는 `http.server`다.

## 실행

```powershell
.\run.bat            # .env 확인 후 python app.py (PYTHONUTF8=1 설정)
python app.py        # 직접 실행. http://127.0.0.1:8770/
$env:AGENT_LAB_NO_BROWSER = "1"; python app.py   # 브라우저 자동 열기 끄기
```

- `.env`에 `OPENAI_API_KEY`가 필요하다. **`.env`의 실제 값은 읽거나 출력하지 않는다.** 키 값은 화면·로그·오류 메시지 어디에도 내보내지 않는 것이 `lab/config.py`의 원칙이다.
- 테스트·린트·빌드 설정은 없다. 동작 확인은 앱을 띄워 화면/`/api/*`로 한다.
- 포트: 앱 8770, 자료조사 연구원 8771, 실험수행 연구원 8772. 연구원은 `python agents/research_agent.py`처럼 단독으로도 뜬다.

## 아키텍처

### 요청 처리 (`app.py`)
- `ThreadingHTTPServer` 하나. POST 처리기는 `@route(path)`로 `ROUTES`에 등록되고, **모든 POST는 전역 `LOCK` 하나로 직렬화**된다.
- `/api/research`는 연구가 끝날 때까지(수 분) 락을 쥔다. 그래서 진행 중에도 받아야 하는 경로는 락 밖에 둔다: GET `/api/research/progress`, `/api/context`, `/api/agents`, POST `@route(..., lock=False)`인 `/api/research/stop`. 새 엔드포인트가 장기 작업 중에 응답해야 한다면 같은 방식으로 락을 피해야 한다.

### 도구 흐름 (도구 탭)
`lab/registry.py`가 내장 도구(`lab/tools.py`의 메모 도구 4개: 검색·저장·삭제·수정 + `lab/weather.py`의 `get_weather`: Open-Meteo 날씨 조회)와 MCP 도구(`lab/mcp_client.py`)를 같은 형태의 항목 `{name, description, parameters, source, call}`으로 합친다 → `lab/runner.py`의 루프가 `lab/llm.py`로 모델을 부르고, **모델은 호출할 도구만 결정하고 실행은 runner가 한다.** 이름이 겹치면 먼저 등록된 쪽(내장)이 남는다.
도구 탭 대화(`app.handle_chat`)는 요청마다 오늘 날짜(`weather.date_context_item()`, 상대 날짜 해석용)와 현재 메모 전체(`tools.context_item()`)를 `developer` 입력 메시지로 사용자 메시지 앞에 넣는다(`app.per_request_context()` → `runner.run(context=...)`). 계기판에서는 Context로 잡힌다. 연구원 쪽 실행에는 넣지 않는다.
도구 탭 대화는 `app.CHAT`에 턴 간 기록(메모 현황 항목은 제외)을 메모리로만 유지한다. "취소"는 전용 도구 없이 이 기록 속 도구 결과(`memo_tool_4`의 '이전 내용', `memo_tool_3`의 '지운 메모')를 보고 기존 도구로 되돌리며, 그 규칙은 시스템 프롬프트에 있다. `/api/chat/reset`·메모 초기화·앱 재시작 시 기록이 비워진다.

### 화면에서 고치는 값 (`state/`, gitignore됨)
도구 설명문 덮어쓰기(`tool_overrides.json`), 시스템 프롬프트(`system_prompt.txt`), 메모 데이터 경로(`data_path.txt`)는 코드 기본값 위에 런타임에 덮인다. 코드의 기본값을 바꿔도 `state/`에 덮어쓴 값이 있으면 화면에는 그 값이 보인다.

### 멀티 에이전트 (에이전트 탭)
- 연구책임자 = 앱 프로세스 자신(`lab/orchestrator.py`). 연구원 둘은 `agents/_serve.py`를 공유하는 별도 자식 프로세스이며 `POST /task`, `GET /info`만 제공한다.
- **위임은 function call**이다: 연구책임자의 도구는 `delegate_research` / `delegate_experiment`뿐이고, 호출 시 지시문과 반환값(연구원 내부 `trace` 포함)이 `_PROGRESS["log"]`에 쌓여 화면이 그대로 그린다.
- 도구 경계는 코드(`lab/roles.py`의 `tools_for`)로 강제한다: 자료조사 = MCP 도구 + 내장 웹 검색, 실험수행 = `run_python`(`lab/sandbox.py`) + `read_data_file`(`lab/datafile.py`, `data/research/`만 읽기). 메모 도구는 어느 연구원에게도 주지 않는다. 역할 경계는 지시문(`roles.py`의 프롬프트)으로 나눈다.
- 후속 질의는 `_SESSION`에 남긴 앞선 대화를 이어받는다. 중지는 진행 중 호출을 끊지 않고 다음 단계를 시작하지 않는 방식(`should_stop`)이다.
- 자식 프로세스 정리가 중요하다: `atexit`/`stop_all`과 기동 시 `cleanup_stale()`(`/info`의 role이 일치할 때만 종료). `_serve.py`가 stdout에 찍는 `READY ...` 줄 형식은 바꾸지 않는다.

### MCP (`lab/mcp_client.py`)
stdio와 Streamable HTTP를 모두 지원. `mcp_catalog.json`(고를 수 있는 서버)과 `mcp_config.json`(현재 연결된 서버)에는 키를 `${VAR}` 자리표시자로만 적고, 연결 순간 `.env`에서 메모리로만 채운다. MCP 도구 스키마는 `clean_schema`로 허용 키만 남겨 정리한다.

### Context Window 계기판 (`lab/context_window.py`, `/api/context`)
추가 API 호출 없이 텍스트 길이 기반으로 Instructions/Tools/Context 비중을 추정하고, 응답 뒤에는 마지막 호출의 입력+출력 토큰으로 보정한다. **모델을 바꾸면 `lab/config.py`의 `GEN_MODEL`과 `CONTEXT_WINDOW_TOKENS`를 함께 수정한다.**

## 설정 값 (`lab/config.py`)
모델(`gpt-5.6-luna`, `reasoning.effort=none`, temperature 0, `store: false`), 도구 루프 최대 횟수(`MAX_TOOL_STEPS` / `ORCH_MAX_STEPS` / `AGENT_MAX_STEPS`), `run_python` 통제(20초 제한, 출력 4000자, 재시도 2회, 허용 모듈 `PY_ALLOWED_IMPORTS`)가 모두 여기 있다. 값 옆 주석에 그렇게 정한 실측 근거가 적혀 있으니 바꿀 때 참고한다.

## 데이터
- `data/notes.json`은 실행 중 바뀌는 메모(gitignore). 화면의 초기화가 `data/seed/notes.json`으로 되돌린다.
- `data/research/`는 실험 담당이 읽는 자료. 기본 `line_transition.csv`만 저장소에 포함되고, 화면 업로드·삭제는 이 폴더 안에서만 동작한다.
- 프런트엔드는 빌드 없는 `static/index.html` · `app.js` · `style.css`.
