# -*- coding: utf-8 -*-
"""검색된 청크에서 질문과 가장 가까운 문장(key sentence)을 찾는다.

청크 단위 검색은 "어느 조각인가"까지만 알려 준다. 조각 안에서 어느 문장이
질문에 답하는지 보이려면 문장마다 다시 임베딩해 질문 벡터와 비교한다.
문서 임베딩과 같은 모델을 쓰므로 청크 검색과 같은 기준으로 거리를 잰다.
"""

import math
import re

from . import llm

# 문장 끝(. ! ? 。) 뒤의 공백, 또는 빈 줄에서 자른다.
_BOUNDARY = re.compile(r"(?<=[.!?。])\s+|\n\s*\n")

# 이보다 짧은 문장은 후보에서 뺀다. "7.7." 같은 번호 조각이 뽑히지 않게 한다.
MIN_CHARS = 8


def split_sentences(text):
    """→ [(start, end)] 앞뒤 공백을 뺀 문장 구간."""
    spans, pos = [], 0
    for m in list(_BOUNDARY.finditer(text)) + [None]:
        end = m.start() if m else len(text)
        seg = text[pos:end]
        lead = len(seg) - len(seg.lstrip())
        s, e = pos + lead, pos + len(seg.rstrip())
        if e > s:
            spans.append((s, e))
        if m:
            pos = m.end()
    return spans


def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _utf16(text, i):
    """Python 문자 위치 → 브라우저(JavaScript) 문자열 위치. 이모지 등은 2칸이다."""
    return len(text[:i].encode("utf-16-le")) // 2


def annotate(hits, query_vec):
    """각 검색 결과에 key_sentence {start, end, text, score}를 붙인다.

    문장 임베딩은 모든 청크의 문장을 모아 한 번에 요청한다.
    """
    jobs = []                                   # (hit, start, end, sentence)
    for h in hits:
        text = h.get("text") or ""
        spans = split_sentences(text)
        cands = [(s, e) for s, e in spans if len(text[s:e].strip()) >= MIN_CHARS] or spans
        jobs += [(h, s, e, text[s:e]) for s, e in cands]
    if not jobs:
        return 0

    vecs = llm.embed_many([j[3] for j in jobs])
    best = {}
    for (h, s, e, sent), v in zip(jobs, vecs):
        score = _cosine(query_vec, v)
        if id(h) not in best or score > best[id(h)][0]:
            best[id(h)] = (score, h, s, e, sent)

    for score, h, s, e, sent in best.values():
        text = h["text"]
        h["key_sentence"] = {"start": _utf16(text, s), "end": _utf16(text, e),
                             "text": sent, "score": round(score, 4)}
    return len(jobs)
