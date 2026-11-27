# -*- coding: utf-8 -*-
"""문서를 조각으로 자르는 세 가지 방식. 오버랩 없이 자른다.

  fixed      길이만 기준으로 자른다. 문서 구조를 고려하지 않는다.
  structure  절 번호나 제목 줄을 경계로 삼는다. 구획이 뚜렷한 문서에 적합하다.
  paragraph  빈 줄로 나뉜 문단을 최소 단위로 삼는다. 문단 중간을 자르지 않는다.
  semantic   문장을 임베딩해 인접 문장끼리 유사도를 잰다. 유사도가 하위 20%인
             곳(주제가 바뀌는 곳)에서 자른다. 임베딩 API를 호출한다.
"""

import re

from . import config, keysent, llm, parsing

# "2.2.1", "제10조", "Section 4", "4.1 Title" 같은 구획 시작 줄
_HEADING = re.compile(
    r"^\s*("
    r"\d+(\.\d+)+\.?\s+\S"                 # 2.2.1 제목
    r"|제\s*\d+\s*조"                       # 제10조
    r"|(Section|Chapter|Appendix)\s+\S"     # Section 4
    r"|\d+\.\s+[A-Z가-힣]"                  # 4. Title
    r")",
    re.IGNORECASE,
)


def _mk(text, start, pages, index, strategy):
    text = text.strip()
    return {
        "index": index,
        "text": text,
        "n_chars": len(text),
        "page": parsing.page_of(pages, start),
        "strategy": strategy,
    }


def _split_long(text, start, size):
    """상한을 넘는 덩어리를 길이 기준으로 다시 나눈다. (조각, 시작 위치) 목록을 돌려준다.

    마지막 조각이 너무 짧으면 앞 조각에 붙인다. `tations.`처럼 단어 중간이
    잘린 8자짜리 조각을 만들지 않기 위해서다.
    """
    out = []
    for i in range(0, len(text), size):
        out.append((text[i:i + size], start + i))
    if len(out) > 1 and len(out[-1][0].strip()) < size * 0.2:
        tail = out.pop()
        prev, prev_start = out[-1]
        out[-1] = (prev + tail[0], prev_start)
    return out


def _merge_short(blocks, size, floor_ratio=0.4):
    """연속된 짧은 덩어리를 상한까지 묶는다.

    구조 경계 전략은 목차 페이지에서 조각이 지나치게 잘게 나뉜다. `7.7. USB` 같은
    항목이 한 줄씩 끊겨 8~10자짜리 조각이 수백 개 생기므로 이웃 덩어리끼리 묶는다.
    """
    floor = size * floor_ratio
    out = []
    for body, start in blocks:
        if out and len(body.strip()) < floor and len(out[-1][0]) + len(body) + 1 <= size:
            prev, prev_start = out[-1]
            out[-1] = (prev + "\n" + body, prev_start)
        else:
            out.append((body, start))
    return out


def chunk_fixed(doc, size):
    pages, text = doc["pages"], doc["text"]
    out = []
    for i in range(0, len(text), size):
        piece = text[i:i + size]
        if piece.strip():
            out.append(_mk(piece, i, pages, len(out), "fixed"))
    return out


def chunk_structure(doc, size):
    pages, text = doc["pages"], doc["text"]
    lines = text.split("\n")

    # 제목 줄에서 끊어 덩어리를 만든다
    blocks, cur, cur_start, pos = [], [], 0, 0
    for ln in lines:
        if _HEADING.match(ln) and cur:
            blocks.append(("\n".join(cur), cur_start))
            cur, cur_start = [], pos
        cur.append(ln)
        pos += len(ln) + 1
    if cur:
        blocks.append(("\n".join(cur), cur_start))

    blocks = _merge_short(blocks, size)

    out = []
    for body, start in blocks:
        if not body.strip():
            continue
        for piece, off in (_split_long(body, start, size) if len(body) > size
                           else [(body, start)]):
            if piece.strip():
                out.append(_mk(piece, off, pages, len(out), "structure"))
    return out


def chunk_paragraph(doc, size):
    pages, text = doc["pages"], doc["text"]

    # 빈 줄로 문단을 나누되 시작 위치를 함께 들고 간다
    paras, pos = [], 0
    for part in re.split(r"\n\s*\n", text):
        paras.append((part, pos))
        pos += len(part) + 2

    out, buf, buf_start = [], "", None
    for body, start in paras:
        if not body.strip():
            continue
        if len(body) > size:                          # 문단 하나가 상한을 넘으면
            if buf:
                out.append(_mk(buf, buf_start, pages, len(out), "paragraph"))
                buf, buf_start = "", None
            for piece, off in _split_long(body, start, size):
                if piece.strip():
                    out.append(_mk(piece, off, pages, len(out), "paragraph"))
            continue
        if buf and len(buf) + len(body) + 2 > size:   # 더 담으면 넘친다
            out.append(_mk(buf, buf_start, pages, len(out), "paragraph"))
            buf, buf_start = "", None
        if not buf:
            buf, buf_start = body, start
        else:
            buf += "\n\n" + body
    if buf:
        out.append(_mk(buf, buf_start, pages, len(out), "paragraph"))
    return out


def _percentile(values, pct):
    """선형 보간 백분위수. pct=20이면 하위 20% 지점의 값."""
    xs = sorted(values)
    if not xs:
        return 0.0
    pos = (len(xs) - 1) * pct / 100.0
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _merge_fragments(text, spans, min_letters=8):
    """글자(영문·숫자·한글)가 거의 없는 조각을 앞 문장에 붙인다.

    목차의 점선(`. . . . 5`)은 문장 분리기에서 `.` 하나짜리 문장 수백 개가 된다.
    똑같은 `.`끼리는 유사도가 1.0이라 차트와 절단점이 모두 왜곡된다.
    """
    out = []
    for s, e in spans:
        if out and sum(ch.isalnum() for ch in text[s:e]) < min_letters:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


def _sentence_vectors(doc, spans):
    """문장 벡터. 같은 문서를 크기만 바꿔 다시 자를 때 API를 또 부르지 않도록 문서에 보관한다."""
    cached = doc.get("_sentence_vectors")
    if cached and cached[0] == spans:
        return cached[1]
    text = doc["text"]
    print("의미 기반 청킹 — 문장 %d개 임베딩" % len(spans))
    vecs = llm.embed_many([text[s:e] for s, e in spans],
                          lambda done, total: print("  문장 임베딩 %d/%d" % (done, total)))
    doc["_sentence_vectors"] = (spans, vecs)
    return vecs


def chunk_semantic(doc, size):
    """→ (청크 목록, 차트용 정보)

    1. 문장으로 나눠(글자가 거의 없는 조각은 앞 문장에 붙여) 임베딩한다.
    2. 이웃한 두 문장의 코사인 유사도를 구한다. 문장 n개 → 유사도 n-1개.
    3. 유사도 분포의 하위 20% 값을 기준선으로 삼고, 그 이하인 경계에서 자른다.
    4. 길이 상한을 넘으면 문장 경계에서 한 번 더 자른다. 문장 하나가 상한을 넘으면 길이로 자른다.
    """
    pages, text = doc["pages"], doc["text"]
    spans = _merge_fragments(text, keysent.split_sentences(text))
    pct = config.SEMANTIC_CUT_PERCENTILE
    if len(spans) < 2:
        return chunk_fixed(doc, size), {"sims": [], "threshold": None, "percentile": pct,
                                         "cuts": [], "size_cuts": 0, "sentences": []}

    vecs = _sentence_vectors(doc, spans)
    sims = [keysent._cosine(vecs[i], vecs[i + 1]) for i in range(len(vecs) - 1)]
    threshold = _percentile(sims, pct)
    cuts = {i for i, v in enumerate(sims) if v <= threshold}   # i와 i+1 사이에서 자른다

    out, size_cuts = [], 0
    g_start, g_end = spans[0]

    def flush(s, e):
        body = text[s:e]
        pieces = _split_long(body, s, size) if len(body) > size else [(body, s)]
        for piece, off in pieces:
            if piece.strip():
                out.append(_mk(piece, off, pages, len(out), "semantic"))

    for i in range(1, len(spans)):
        s, e = spans[i]
        if i - 1 in cuts:
            flush(g_start, g_end)
            g_start, g_end = s, e
        elif e - g_start > size:               # 이 문장까지 담으면 상한을 넘는다
            flush(g_start, g_end)
            size_cuts += 1
            g_start, g_end = s, e
        else:
            g_end = e
    flush(g_start, g_end)

    info = {
        "sims": [round(v, 4) for v in sims],
        "threshold": round(threshold, 4),
        "percentile": pct,
        "cuts": sorted(cuts),
        "size_cuts": size_cuts,
        # 차트 툴팁에 보여 줄 문장 앞부분
        "sentences": [" ".join(text[s:e].split())[:80] for s, e in spans],
    }
    return out, info


_FN = {"fixed": chunk_fixed, "structure": chunk_structure, "paragraph": chunk_paragraph,
       "semantic": chunk_semantic}


def chunk_with_info(doc, strategy, size=None):
    """→ (청크 목록, 전략별 부가 정보 또는 None)"""
    if strategy not in _FN:
        raise ValueError("지원하지 않는 전략: %s" % strategy)
    size = int(size or config.CHUNK_SIZE_DEFAULT)
    size = max(config.CHUNK_SIZE_MIN, min(config.CHUNK_SIZE_MAX, size))
    got = _FN[strategy](doc, size)
    chunks, info = got if isinstance(got, tuple) else (got, None)
    for i, c in enumerate(chunks):             # 번호를 다시 매긴다
        c["index"] = i
    return chunks, info


def chunk(doc, strategy, size=None):
    return chunk_with_info(doc, strategy, size)[0]


def summarize(chunks):
    if not chunks:
        return {"count": 0, "min": 0, "max": 0, "avg": 0}
    sizes = [c["n_chars"] for c in chunks]
    return {
        "count": len(chunks),
        "min": min(sizes),
        "max": max(sizes),
        "avg": round(sum(sizes) / len(sizes)),
    }
