# -*- coding: utf-8 -*-
"""검색 후보를 다시 정렬한다 (reranking).

벡터 검색은 질문과 청크를 각각 따로 임베딩해 거리만 잰다. 빠르지만, 질문의 의도와
청크 내용을 함께 읽고 판단하지는 않는다. 리랭킹은 벡터 검색으로 후보를 넉넉히(15~30개)
꺼낸 뒤, 모델이 질문과 청크를 함께 읽고 "답하는 데 도움이 되는가"를 판정한 확률로
다시 줄 세운다.

리랭커는 두 가지다. 둘 다 글을 쓰지 않고 확률만 돌려주는 모델이며, 후보마다 예/아니오
질문 하나를 만들어 요청 한 번으로 모두 평가한다.

  decisions  OpenAI Decisions API (`POST /v1/decisions`, gpt-6-luna)
             `predicate` 질문 → `probability`
  jev        TypeSafe AI의 System One 모델 Jev (typesafe-sdk)
             `Noul` 질문 → `noul`
"""

import time

from . import config, llm

INSTRUCTIONS = (
    "Does the passage below contain information that helps answer the user's question? "
    "The question may be in Korean and the passage in English; judge by meaning, not language. "
    "Answer true only if the passage is directly relevant to what is asked.\n\nPassage:\n%s"
)


def _state(question):
    return "User question: %s" % question


def _score_decisions(question, hits):
    """→ {후보 이름: 확률}"""
    res = llm._post("decisions", {
        "model": config.RERANK_MODEL,
        "input": _state(question),
        "questions": [{"type": "predicate", "name": "c%d" % i,
                       "instructions": INSTRUCTIONS % h["text"]}
                      for i, h in enumerate(hits)],
    })
    # refusal 등 판정하지 못한 후보는 빠진다
    return ({a.get("name"): float(a.get("probability") or 0.0)
             for a in res.get("answers") or [] if a.get("type") == "predicate"},
            config.RERANK_MODEL)


def jev_status():
    """Jev를 쓸 수 있는지. → (가능 여부, 안 될 때 이유)"""
    try:
        import typesafe_sdk                     # noqa: F401
    except ImportError:
        return False, "typesafe-sdk가 없습니다. pip install typesafe-sdk"
    if not config.typesafe_key():
        return False, "TYPESAFE_API_KEY가 없습니다. .env에 추가하세요."
    return True, None


def _jev_error(exc):
    """TypeSafe SDK 오류를 읽기 쉬운 한 줄 메시지로 바꾼다."""
    import typesafe_sdk as ts
    if isinstance(exc, ts.TypeSafeAuthenticationError):
        return "TypeSafe API 키가 유효하지 않습니다. .env의 TYPESAFE_API_KEY를 확인하세요."
    if isinstance(exc, ts.TypeSafePermissionDeniedError):
        return "이 키로는 Jev를 호출할 수 없습니다. 얼리 액세스 승인 여부를 확인하세요."
    if isinstance(exc, ts.TypeSafeRateLimitError):
        return "TypeSafe 호출 한도에 걸렸습니다. 잠시 뒤 다시 시도하세요."
    if isinstance(exc, ts.TypeSafeAPIConnectionError):
        return "TypeSafe 서버에 연결하지 못했습니다 — %s" % exc.__class__.__name__
    return "TypeSafe 요청 실패 — %s" % (str(exc)[:160] or exc.__class__.__name__)


def _score_jev(question, hits):
    ok, why = jev_status()
    if not ok:
        raise llm.LLMError(why)
    import typesafe_sdk as ts
    try:
        with ts.TypeSafeClient(api_key=config.typesafe_key(), model=config.JEV_MODEL,
                               timeout=config.JEV_TIMEOUT) as client:
            res = client.system_one(
                state=_state(question),
                questions={"c%d" % i: ts.Noul(instructions=INSTRUCTIONS % h["text"])
                           for i, h in enumerate(hits)},
            )
    except ts.TypeSafeError as exc:
        raise llm.LLMError(_jev_error(exc)) from exc
    return {name: float(a.noul) for name, a in res.nouls.items()}, res.model


_ENGINES = {"decisions": _score_decisions, "jev": _score_jev}


def rerank(question, hits, engine="decisions"):
    """→ (재정렬된 후보 목록, 소요 시간 초, 실제 응답한 모델명)

    각 후보에 rerank_score(0~1), vector_rank(원래 순위)를 붙이고 rank를 새로 매긴다.
    확률이 같으면 원래 벡터 순위를 따른다. 판정받지 못한 후보는 0점으로 둔다.
    """
    if engine not in _ENGINES:
        raise ValueError("지원하지 않는 리랭커: %s" % engine)
    if not hits:
        return [], 0.0, None
    t0 = time.time()
    prob, model = _ENGINES[engine](question, hits)
    latency = time.time() - t0

    out = []
    for i, h in enumerate(hits):
        name = "c%d" % i
        out.append({**h, "vector_rank": h["rank"], "rerank_score": round(prob.get(name, 0.0), 4),
                    "rerank_refused": name not in prob})
    out.sort(key=lambda h: (-h["rerank_score"], h["vector_rank"]))
    for r, h in enumerate(out, 1):
        h["rank"] = r
    return out, round(latency, 2), model
