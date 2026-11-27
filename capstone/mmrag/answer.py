"""검색 결과(텍스트 청크 + 이미지)를 근거로 답변을 만든다."""
import re

from . import config, llm, store

PROMPT = """당신은 반도체·소재 기술 문서를 읽고 답하는 연구 보조원입니다.
아래 [근거]만 사용해 [질문]에 한국어로 답하세요.

규칙
- 근거에 없는 내용은 추측하지 말고 "자료에서 확인되지 않습니다"라고 쓰세요.
- 문장 끝에 사용한 근거 번호를 [T1], [I2] 처럼 붙이세요. T 는 텍스트, I 는 함께 첨부한 그림입니다.
- 그림은 첨부 순서대로 I1, I2 ... 입니다. 그림에서 읽은 내용은 그림 번호로 인용하세요.
- 3~6 문장, 핵심부터. 수치와 조건은 원문 그대로 쓰세요. 원문이 영어면 용어는 영어를 병기하세요.

[질문]
{query}

[근거]
{evidence}
"""


def evidence_block(result, max_chars=1400):
    lines = []
    for h in result["text"]:
        lines.append(f"[{h['ref']}] ({h['document']} p.{h['page']})\n{h['text'][:max_chars]}")
    for h in result["images"][:config.LLM_IMAGES]:
        desc = h["caption"] or h["context"] or "(캡션 없음)"
        lines.append(f"[{h['ref']}] 그림 ({h['document']} p.{h['page']}) 캡션: {desc}")
    return "\n\n".join(lines)


def image_paths(result):
    ids = [h["id"] for h in result["images"][:config.LLM_IMAGES]]
    if not ids:
        return []
    rows = {r["id"]: r["image_path"] for r in store.get(store.images(), ids=ids)}
    return [rows[i] for i in ids if i in rows]


def answer(result):
    if not result["text"] and not result["images"]:
        return {"text": "검색된 자료가 없습니다. 먼저 자료를 추가하세요.", "citations": []}
    out = llm.generate(PROMPT.format(query=result["query"], evidence=evidence_block(result)),
                       images=image_paths(result))
    out["citations"] = citations(out["text"])
    return out


def citations(text):
    """[T1], [T1, I2], [T1][I2] 모두 인식한다."""
    groups = re.findall(r"\[((?:[TI]\d+\s*,?\s*)+)\]", text)
    return sorted(set(re.findall(r"[TI]\d+", " ".join(groups))), key=lambda c: (c[0], int(c[1:])))
