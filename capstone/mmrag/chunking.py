"""텍스트 청킹: 페이지 안에서 블록을 CHUNK_CHARS 까지 묶는다(청크가 페이지를 넘지 않음)."""
import re

from . import config

_SENT = re.compile(r"(?<=[.!?。])\s+")


def _split_long(text, limit):
    """한 블록이 limit 보다 길면 문장 경계에서 자른다."""
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for sent in _SENT.split(text):
        if cur and len(cur) + 1 + len(sent) > limit:
            parts.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        parts.append(cur)
    return parts


_ABBR = re.compile(r"(\b(?:Fig|Figs|Eq|Ref|No|vs|e\.g|i\.e|al|approx)\.)\s+$", re.IGNORECASE)


def split_sentences(text):
    """청크 → 문장 목록 (문장 인덱스용). 'Fig. 3' 같은 약어에서는 자르지 않고,
    MIN_SENTENCE_CHARS 보다 짧은 조각은 앞 문장에 붙인다."""
    raw, buf = [], ""
    for part in _SENT.split(text):
        buf = f"{buf} {part}".strip() if buf else part
        if _ABBR.search(buf + " "):
            continue
        raw.append(buf)
        buf = ""
    if buf:
        raw.append(buf)
    out = []
    for s in raw:
        if out and len(s) < config.MIN_SENTENCE_CHARS:
            out[-1] = f"{out[-1]} {s}"
        else:
            out.append(s)
    if len(out) > 1 and len(out[0]) < config.MIN_SENTENCE_CHARS:
        out[1] = f"{out[0]} {out[1]}"
        out.pop(0)
    return out


def chunk_pages(pages):
    """[{"page", "blocks"}] → [{"text", "page", "chunk_index"}]"""
    chunks = []
    for page in pages:
        pieces = [p for b in page["blocks"] for p in _split_long(b, config.CHUNK_CHARS)]
        cur = []
        for piece in pieces:
            if cur and sum(len(c) + 1 for c in cur) + len(piece) > config.CHUNK_CHARS:
                chunks.append((page["page"], " ".join(cur)))
                # 오버랩: 마지막 블록이 짧으면 다음 청크 앞에 이어 붙여 문맥을 잇는다
                cur = [cur[-1]] if len(cur[-1]) <= config.OVERLAP_CHARS else []
                if cur and len(cur[0]) + 1 + len(piece) > config.CHUNK_CHARS:
                    cur = []          # 오버랩을 붙이면 상한을 넘는 경우 생략
            cur.append(piece)
        if cur:
            chunks.append((page["page"], " ".join(cur)))
    return [{"text": t, "page": p, "chunk_index": i} for i, (p, t) in enumerate(chunks)]
