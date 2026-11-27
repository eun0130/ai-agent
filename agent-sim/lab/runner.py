# -*- coding: utf-8 -*-
"""도구를 쓰는 대화 한 번.

**LLM은 어떤 도구를 어떤 인자로 부를지 결정만 한다. 실제 실행은 이 파일이 한다.**

시스템 프롬프트는 화면에서 고칠 수 있다. 고친 값은 state/system_prompt.txt에 남는다.
"""

import json
import os
import time

from . import config, llm, registry

# 기본 시스템 프롬프트. 특정 도구를 우선하지 않는 중립 지시만 둔다.
DEFAULT_SYSTEM_PROMPT = """너는 사용자의 일을 도구로 처리하는 업무 보조 AI다.

- 요청을 처리할 수 있는 도구가 있으면 되묻지 말고 바로 호출한다.
- 쓸 수 있는 도구 중에 요청을 처리할 수 있는 것이 없으면, 다른 도구로 대신하거나
  지어내지 말고 지금은 할 수 없다고 짧게 답한다.
- 도구가 돌려준 값에 있는 내용만으로 답한다.
- 답변은 한국어로 간결하게 쓴다.
- 메모는 항상 최신 내용으로 유지한다.
  - 이미 있는 메모의 주제에 대한 새 정보는 새 메모로 쌓지 말고 그 메모를 고친다.
  - 고치기 전에 그 메모의 현재 내용을 먼저 찾아 본다. 고치는 도구는 내용 전체를 바꾸므로,
    바뀐 부분만 새 값으로 고치고 여전히 맞는 나머지 내용은 그대로 살려 전체를 넘긴다.
  - 서로 어긋나는 내용이 있으면 사용자가 방금 알려 준 내용을 최신으로 본다.
- 사용자가 "취소"·"되돌려"·"원래대로" 등을 말하면, 되돌리는 도구가 따로 없어도 거절하지 말고
  이 대화 기록에 남은 도구 결과를 보고 기존 도구로 직전 변경을 원래대로 되돌린다.
  - "취소"는 직전 변경을 되돌리라는 뜻이다. 메모 내용 속의 무언가(한도·일정 등)를 없애라는 뜻으로 해석하지 않는다.
  - 수정했던 것 → 고치는 도구의 text에 그 도구 결과의 '이전 내용' 값을 한 글자도 바꾸지 않고 그대로 넣는다.
    새 문장을 지어내거나 고쳐 쓰지 않는다.
  - 삭제했던 것 → 저장 도구로 지운 메모를 "제목\\n내용" (첫 줄 제목, 다음 줄부터 내용)으로 다시 저장한다.
  - 새로 저장했던 것 → 삭제 도구에 그 메모의 제목을 정확히 넣어 그 메모만 지운다.
  - 직전 요청에서 여러 개를 바꿨다면 모두 거꾸로 되돌린다. 무엇을 되돌렸는지 항목별로 보고한다.
  - 이 대화에서 바꾼 기록이 없으면 되돌릴 것이 없다고 짧게 답한다."""


def system_prompt():
    if os.path.exists(config.SYSTEM_PROMPT_PATH):
        try:
            with open(config.SYSTEM_PROMPT_PATH, "r", encoding="utf-8") as f:
                return f.read()
        except OSError:
            pass
    return DEFAULT_SYSTEM_PROMPT


def set_system_prompt(text):
    os.makedirs(config.STATE_DIR, exist_ok=True)
    with open(config.SYSTEM_PROMPT_PATH, "w", encoding="utf-8") as f:
        f.write(text)


def clear_system_prompt():
    if os.path.exists(config.SYSTEM_PROMPT_PATH):
        os.remove(config.SYSTEM_PROMPT_PATH)


def _short(value, limit=2000):
    """로그에 남길 길이. 코드가 잘리면 읽을 수 없으므로 넉넉히 둔다."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + " …"


def run(message, entries, prompt=None, web_search=False, max_steps=None, history=None,
        should_stop=None, trace=False, on_context=None, context=None):
    """한 요청을 끝까지 처리한다.

    history를 주지 않으면 이전 대화를 넘기지 않는다 (기본).
    후속 질의만 history를 넘겨 앞선 대화를 이어받는다.

    context는 사용자 메시지 앞에 넣을 입력 항목 목록이다 (예: 현재 메모 전체).
    Instructions가 아니라 입력 메시지로 들어가므로 계기판에서는 Context로 잡힌다.

    should_stop을 주면 매 단계와 도구 호출 직전에 확인하고, 참이면 거기서 멈춘다.
    **이미 시작된 호출을 중간에 끊지는 못한다.** 파이썬에서 진행 중인 작업을 강제로
    끊을 방법이 없으므로, 다음 차례를 시작하지 않는 방식을 택했다.

    trace를 켜면 OpenAI로 보낸 요청 본문 · 돌아온 응답 전문 · 앱이 실행한 도구를
    일어난 순서대로 "trace"에 담아 돌려준다. 화면의 통신 내역이 이것을 그대로 보여 준다.

    반환 : {"answer", "calls", "tokens", "searches", "elapsed", "steps", "items", "stopped"[, "trace"]}
    """
    started = time.time()
    steps = max_steps or config.MAX_TOOL_STEPS
    prompt = system_prompt() if prompt is None else prompt
    decls = registry.declarations(entries)

    items = list(history or [])
    items.extend(context or [])
    items.append({"role": "user", "content": message})
    calls_log, searches = [], []
    tokens, answer, used = 0, "", 0
    stopped = False
    events = [] if trace else None

    for _ in range(steps):
        if should_stop and should_stop():
            stopped = True
            break

        if on_context:
            on_context(prompt, items, decls, phase="request", step=used + 1)
        wire = [] if trace else None
        out = llm.call(prompt, items, decls, web_search=web_search, trace=wire)
        tokens += out["tokens"]
        used += 1
        if on_context:
            on_context(prompt, items, decls, usage=out.get("usage"),
                       output_items=out["items"], phase="response", step=used)
        if wire:
            events.append({"kind": "request", "step": used, "url": wire[-1]["url"],
                           "payload": wire[-1]["request"]})
            events.append({"kind": "response", "step": used, "elapsed": wire[-1]["elapsed"],
                           "data": wire[-1]["response"]})
        for q in out["searches"]:
            if q not in searches:
                searches.append(q)

        # 응답의 출력 항목을 그대로 이어 붙인다. 모델의 메시지와 도구 호출 요청이 여기 들어 있다.
        items.extend(out["items"])

        if not out["calls"]:
            answer = out["text"]
            break

        halt = False
        for c in out["calls"]:
            name, args = c["name"], c["args"]
            entry = registry.find(entries, name)
            if should_stop and should_stop():
                # 남은 호출은 시작하지 않는다. 그래도 결과 항목은 채워 둔다.
                # function_call 하나에 output 하나가 짝을 이뤄야 다음 턴이 성립한다.
                halt = True
                result = {"오류": "사용자가 중지했습니다."}
            elif entry is None:
                result = {"오류": "그런 이름의 도구는 없습니다."}
            else:
                t0 = time.time()
                try:
                    result = entry["call"](dict(args))
                except Exception as exc:            # noqa: BLE001
                    # 도구가 실패해도 앱은 죽지 않는다. 오류를 그대로 모델에게 돌려주어
                    # 모델이 다시 시도하거나 다른 방법을 찾을 수 있게 한다.
                    result = {"오류": "도구를 실행하지 못했습니다.",
                              "내용": str(exc)[:300]}
            calls_log.append({
                "tool": name,
                "source": entry["source"] if entry else "알 수 없음",
                "args": _short(args, 3000),
                "result": _short(result),
            })
            # 도구 결과는 call_id로 짝을 맞춰 돌려준다.
            output_item = {"type": "function_call_output",
                           "call_id": c["call_id"],
                           "output": json.dumps(result, ensure_ascii=False)}
            items.append(output_item)
            if on_context:
                on_context(prompt, items, decls, phase="tool", step=used)
            if events is not None:
                events.append({"kind": "tool", "step": used, "name": name,
                               "source": entry["source"] if entry else "알 수 없음",
                               "args": args, "result": result,
                               "elapsed": round(time.time() - t0, 3) if entry else 0,
                               "output_item": output_item})
        if halt:
            stopped = True
            break
    else:
        answer = "요청을 끝내지 못했습니다. 조금 더 나누어서 다시 말씀해 주세요."

    if stopped and not answer:
        answer = "중지했습니다. 여기까지 진행한 내용은 아래에 남아 있습니다."
    if not answer:
        answer = "답변을 만들지 못했습니다. 다시 한 번 말씀해 주세요."
    out = {
        "answer": answer,
        "calls": calls_log,
        "tokens": tokens,
        "searches": searches,
        "elapsed": round(time.time() - started, 1),
        "steps": used,
        "items": items,                # 후속 질의에서 이어 쓴다
        "stopped": stopped,
    }
    if events is not None:
        out["trace"] = events
    return out
