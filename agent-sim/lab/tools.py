# -*- coding: utf-8 -*-
"""이 앱이 AI에게 제공하는 내장 도구 — 메모 파일 하나를 검색·저장·삭제·수정한다.

이름은 `memo_tool_1/2/3/4`이다. 1~3의 파라미터는 `text` 하나로 통일했고,
수정(4)만 대상과 새 내용이 함께 필요해 `target`·`text` 두 개를 받는다.
설명문은 화면에서 고칠 수 있다. 여기 적힌 것은 기본값이며,
화면에서 고친 값은 state/tool_overrides.json에 저장되어 이 값 위에 덮인다.
"""

import json
import os

from . import config


# ── 메모 파일 읽고 쓰기 ───────────────────────────────────────────────

def _load():
    path = config.notes_path()
    if not os.path.exists(path):
        raise IOError("메모 파일을 찾을 수 없습니다: %s" % path)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(notes):
    path = config.notes_path()
    directory = os.path.dirname(path)
    if directory and not os.path.isdir(directory):
        raise IOError("저장할 폴더가 없습니다: %s" % directory)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(notes, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _matches(note, text):
    """낱말 단위 일치. "회의 메모"처럼 두 낱말이 와도 "회의"가 든 메모가 잡힌다.

    부분 문자열 일치("회의 메모" in "주간 회의 정리")로 두면 0건이 된다.
    """
    words = (text or "").split()
    if not words:
        return True
    hay = note.get("title", "") + " " + note.get("body", "")
    return any(w in hay for w in words)


def read_notes():
    """화면에 메모 목록을 보여주기 위한 함수. AI에게 주는 도구가 아니다."""
    try:
        return _load()
    except (IOError, ValueError):
        return []


CONTEXT_MARK = "[현재 저장된 메모]"


def is_context_item(item):
    """요청마다 새로 넣는 항목(메모 현황 · 오늘 날짜)인지. 대화 기록에는 남기지 않는다."""
    from .weather import DATE_MARK
    return (isinstance(item, dict) and item.get("role") == "developer"
            and str(item.get("content", "")).startswith((CONTEXT_MARK, DATE_MARK)))


def context_item():
    """지금 저장된 메모 전체를 모델 입력 메시지 하나로 만든다 (도구 탭 대화용).

    요청을 시작하는 시점의 내용이다. 대화 중에 도구로 고치거나 저장한 뒤의 상태는
    도구 결과에 담겨 돌아오므로, 그쪽을 따르라고 함께 적어 둔다.
    """
    notes = read_notes()
    rows = [{"제목": n.get("title", ""), "내용": n.get("body", ""), "날짜": n.get("date", "")}
            for n in notes]
    text = (CONTEXT_MARK + " 요청 시작 시점의 메모 전체다 (%d건). "
            "메모에 관한 답과 수정은 이 최신 내용을 바탕으로 한다. "
            "이 대화에서 도구로 바꾼 뒤의 상태는 도구 결과를 따른다.\n%s"
            % (len(rows), json.dumps(rows, ensure_ascii=False, indent=1)))
    return {"role": "developer", "content": text}


def reset_notes():
    """seed 원본으로 되돌린다. 화면의 초기화 버튼이 부른다."""
    with open(config.SEED_NOTES_PATH, "r", encoding="utf-8") as f:
        seed = json.load(f)
    os.makedirs(os.path.dirname(config.NOTES_PATH), exist_ok=True)
    with open(config.NOTES_PATH, "w", encoding="utf-8") as f:
        json.dump(seed, f, ensure_ascii=False, indent=2)
        f.write("\n")
    if os.path.exists(config.DATA_PATH_OVERRIDE):
        os.remove(config.DATA_PATH_OVERRIDE)
    return len(seed)


# ── 도구 함수 ─────────────────────────────────────────────────────────

def note_search(text=""):
    notes = _load()
    found = [n for n in notes if _matches(n, text)]
    return {
        "찾은 메모": [{"제목": n.get("title", ""), "내용": n.get("body", ""),
                    "날짜": n.get("date", "")} for n in found],
        "찾은 건수": len(found),
    }


_TITLE_SEPARATORS = (":", "：", "-", "—", "\n")


def _split_title(text, titles):
    """text가 기존 제목 + 구분자("제목: 내용")로 시작하면 (제목, 나머지 내용)을 돌려준다.

    "출장 정산 2차"처럼 제목 뒤에 낱말이 바로 이어지는 경우는 다른 메모로 보고 건드리지 않는다.
    겹치는 제목이 여럿이면 가장 긴 제목을 고른다.
    """
    text = (text or "").strip()
    for title in sorted({t for t in titles if t}, key=len, reverse=True):
        if not text.startswith(title):
            continue
        rest = text[len(title):]
        if not rest.strip():
            return title, ""
        stripped = rest.lstrip(" \t")
        if stripped[:1] in _TITLE_SEPARATORS:
            return title, stripped[1:].strip()
    return None, text


def note_save(text=""):
    body = (text or "").strip()
    if not body:
        return {"오류": "저장할 내용이 비어 있습니다."}
    notes = _load()
    # "제목: 내용" 형식인데 그 제목의 메모가 이미 있으면, 새로 쌓지 않고 수정으로 돌린다.
    existing, rest = _split_title(body, [n.get("title", "") for n in notes])
    if existing:
        return {"오류": "같은 제목의 메모가 이미 있어 새로 저장하지 않았습니다. "
                        "기존 메모를 고치려면 memo_tool_4를 쓴다.",
                "기존 제목": existing,
                "memo_tool_4 인자 예": {"target": existing, "text": rest or "(바꿀 내용)"}}
    first, _, remainder = body.partition("\n")
    title = first.strip()[:30]
    if remainder.strip():
        # 여러 줄이면 첫 줄은 제목, 나머지는 내용이다 (seed 메모와 같은 모양).
        # 지운 메모를 "제목\n내용"으로 다시 저장하면 원래 제목·내용 그대로 돌아온다.
        body = remainder.strip()
    notes.append({"title": title, "body": body, "date": ""})
    _save(notes)
    return {"저장한 제목": title, "저장한 내용": body, "전체 건수": len(notes)}


def note_delete(text=""):
    notes = _load()
    target = (text or "").strip()
    if target and any(n.get("title", "") == target for n in notes):
        # 제목을 정확히 주면 그 제목의 메모만 지운다. 저장을 취소할 때 다른 메모까지
        # 낱말 일치로 함께 지워지지 않게 한다.
        match = lambda n: n.get("title", "") == target          # noqa: E731
    else:
        match = lambda n: _matches(n, text)                     # noqa: E731
    hit = [n for n in notes if match(n)]
    kept = [n for n in notes if not match(n)]
    _save(kept)
    # 지운 내용 전체를 돌려준다. 대화 기록에 남아 있어야 취소할 때 되살릴 수 있다.
    return {"지운 메모": [{"제목": n.get("title", ""), "내용": n.get("body", ""),
                       "날짜": n.get("date", "")} for n in hit],
            "지운 건수": len(hit), "남은 건수": len(kept)}


def _find_one(notes, target):
    """고칠 메모 하나를 **제목으로만** 고른다. 본문은 보지 않는다.

    제목 완전 일치 → 입력이 제목의 일부("교육 신청" ⊂ "교육 신청 메모")
    → 제목이 입력의 일부("출장 정산" ⊂ "출장 정산 메모"). 모델이 target에 "메모" 같은
    말을 덧붙이는 일이 잦아 마지막 단계를 둔다.
    덮어쓰면 되돌릴 수 없으므로, 그 단계에서 제목이 정확히 한 건일 때만 고르고
    아니면 후보 목록을 돌려준다.
    """
    target = (target or "").strip()
    if not target:
        return None, []
    for rule in (lambda n: n.get("title", "") == target,
                 lambda n: target in n.get("title", ""),
                 lambda n: bool(n.get("title", "")) and n.get("title", "") in target):
        hit = [i for i, n in enumerate(notes) if rule(n)]
        if len(hit) == 1:
            return hit[0], hit
        if hit:
            return None, hit
    return None, []


def note_update(target="", text=""):
    body = (text or "").strip()
    if not (target or "").strip():
        return {"오류": "고칠 메모(target)가 비어 있습니다."}
    if not body:
        return {"오류": "새 내용(text)이 비어 있습니다."}
    notes = _load()
    index, hit = _find_one(notes, target)
    if index is None:
        if not hit:
            return {"오류": "제목이 일치하는 메모가 없습니다.", "찾은 건수": 0}
        return {"오류": "제목이 일치하는 메모가 여러 개라 고치지 않았습니다. 제목을 정확히 지정해 주세요.",
                "후보 제목": [notes[i].get("title", "") for i in hit]}
    note = notes[index]
    # 모델이 text에도 "제목: 내용"을 그대로 넘기면 제목 부분을 떼어 낸다.
    title, rest = _split_title(body, [note.get("title", "")])
    if title and rest:
        body = rest
    before = note.get("body", "")
    note["body"] = body
    _save(notes)
    return {"고친 제목": note.get("title", ""), "이전 내용": before, "새 내용": body}


# ── 도구 목록 ─────────────────────────────────────────────────────────
# 1~3의 parameters는 동일하다. 4(수정)만 target·text 두 개를 받는다.

_TEXT_PARAM = {
    "type": "object",
    "properties": {"text": {"type": "string", "description": "입력 문자열"}},
    "required": ["text"],
}

TOOLS = [
    {
        "name": "memo_tool_1",
        "description": "저장된 메모 중 키워드에 해당하는 것을 찾아 목록으로 보여준다.",
        "parameters": _TEXT_PARAM,
        "function": note_search,
    },
    {
        "name": "memo_tool_2",
        "description": "새 메모를 저장한다. 같은 제목의 메모가 이미 있으면 저장하지 않는다 — "
                       "기존 메모의 내용을 바꾸는 요청은 memo_tool_4를 쓴다. "
                       "여러 줄이면 첫 줄이 제목, 나머지가 내용이 된다.",
        "parameters": _TEXT_PARAM,
        "function": note_save,
    },
    {
        "name": "memo_tool_3",
        "description": "키워드에 해당하는 메모를 삭제한다. 제목을 정확히 주면 그 제목의 메모만 지운다. "
                       "지운 메모의 내용을 돌려준다.",
        "parameters": _TEXT_PARAM,
        "function": note_delete,
    },
    {
        "name": "memo_tool_4",
        "description": "기존 메모 하나의 내용을 새 내용으로 고친다. '제목: 새 내용'처럼 기존 제목과 "
                       "내용이 함께 오면 이 도구를 쓴다. target에는 '메모' 같은 말을 붙이지 말고 제목만, "
                       "text에는 제목을 뺀 바꿀 내용 전체를 넣는다. 제목이 일치하는 메모가 정확히 1건일 때만 "
                       "고치고, 여러 건이면 고치지 않고 후보 제목을 돌려준다.",
        "parameters": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "고칠 메모의 제목 (제목만 비교한다)"},
                "text": {"type": "string", "description": "바꿀 내용 전체"},
            },
            "required": ["target", "text"],
        },
        "function": note_update,
    },
]
