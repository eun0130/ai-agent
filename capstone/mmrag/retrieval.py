"""하이브리드 멀티모달 검색.

텍스트 (Text DB)
  ① dense    : 질의 ↔ 청크 벡터
  ② sentence : 질의 ↔ 문장 벡터, 청크별 최고 문장 점수 (긴 청크 속 한 문장도 놓치지 않음)
  ③ bm25     : 키워드 일치 (모델명·약어·수치처럼 벡터가 놓치기 쉬운 정확 일치)
  → 가중 RRF 로 융합하고, 청크 안에서 질의와 가장 가까운 문장을 핵심 문장으로 표시

이미지 (Image DB)
  ① visual   : 질의 ↔ 이미지 벡터 (EmbeddingGemma 2 교차 모달)
  ② caption  : 질의 ↔ 캡션 벡터
  ③ page     : 상위 텍스트 결과와 같은 페이지에 있는 그림 (텍스트 ↔ 그림 교차 연결)
  → 가중 RRF 로 융합한 뒤 MMR 로 비슷한 패널이 겹치지 않게 고름

텍스트↔텍스트와 텍스트↔이미지 코사인은 분포가 달라(모달리티 갭) 원점수를 바로 더하지 않고
순위 기반 RRF 로 합친다.
"""
import math
import re
import threading
import time
from collections import Counter, defaultdict

import numpy as np

from . import config, embedder, store

# ── BM25 ─────────────────────────────────────────────────────────────────
_STOP = set("a an the of to in on for and or with by is are was were be as at from that this "
            "these those it its into than then which what how why when where who".split())
_BM25 = {"version": -1, "index": None}
_BM25_LOCK = threading.Lock()
VERSION = {"n": 0}            # 적재·삭제 때마다 올려 BM25 를 다시 만든다


def tokenize(text):
    text = text.lower()
    toks = [t for t in re.findall(r"[a-z0-9][a-z0-9.\-]*[a-z0-9]|[a-z0-9]", text) if t not in _STOP]
    for word in re.findall(r"[가-힣]+", text):        # 한글은 2글자 단위(바이그램)
        toks += [word] if len(word) < 2 else [word[i:i + 2] for i in range(len(word) - 1)]
    return toks


class BM25:
    def __init__(self, rows, k1=1.5, b=0.75):
        self.ids = [r["id"] for r in rows]
        self.docs = [Counter(tokenize(r["text"])) for r in rows]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = sum(self.lens) / max(len(self.lens), 1)
        df = Counter(t for d in self.docs for t in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
        self.k1, self.b = k1, b

    def search(self, query, n):
        q = set(tokenize(query))
        scores = []
        for i, d in enumerate(self.docs):
            s = 0.0
            for t in q:
                f = d.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (
                        f + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avg))
            if s > 0:
                scores.append((s, self.ids[i]))
        scores.sort(reverse=True)
        return scores[:n]


def _bm25():
    with _BM25_LOCK:
        if _BM25["version"] != VERSION["n"]:
            _BM25["index"] = BM25(store.get(store.chunks()))
            _BM25["version"] = VERSION["n"]
        return _BM25["index"]


def invalidate():
    VERSION["n"] += 1


# ── 융합 도구 ────────────────────────────────────────────────────────────
def _rrf(rankings, weights):
    """rankings: {신호: [id, ...] (순위순)} → {id: 점수}"""
    fused = defaultdict(float)
    for name, ids in rankings.items():
        for rank, i in enumerate(ids, start=1):
            fused[i] += weights[name] / (config.RRF_K + rank)
    return fused


def _max_rrf(weights, names):
    return sum(weights[n] for n in names) / (config.RRF_K + 1)


# ── 텍스트 검색 ──────────────────────────────────────────────────────────
def search_text(query, qvec, k, where=None):
    dense = store.query(store.chunks(), qvec, config.CANDIDATES, where)
    sents = store.query(store.sentences(), qvec, config.SENTENCE_CANDIDATES, where)
    bm = _bm25().search(query, config.CANDIDATES)
    if where:                                   # BM25 는 전체 인덱스라 문서 필터를 따로 적용
        allowed = {r["id"] for r in store.get(store.chunks(), where=where)}
        bm = [(s, i) for s, i in bm if i in allowed]

    best_sent = {}
    for s in sents:                             # 청크별 최고 문장
        if s["chunk_id"] not in best_sent:
            best_sent[s["chunk_id"]] = s
    rankings = {"dense": [r["id"] for r in dense],
                "sentence": list(best_sent),
                "bm25": [i for _, i in bm]}
    fused = _rrf(rankings, config.W_TEXT)
    top = sorted(fused, key=fused.get, reverse=True)[:k]
    if not top:
        return []

    rows = {r["id"]: r for r in store.get(store.chunks(), ids=top)}
    dense_score = {r["id"]: r["score"] for r in dense}
    bm_score = {i: s for s, i in bm}
    rank_of = {name: {i: n for n, i in enumerate(ids, start=1)} for name, ids in rankings.items()}

    # 핵심 문장: 선택된 청크의 문장 벡터를 모두 꺼내 질의와 비교
    sent_rows = store.get(store.sentences(), where={"chunk_id": {"$in": top}}, embeddings=True)
    by_chunk = defaultdict(list)
    for s in sent_rows:
        by_chunk[s["chunk_id"]].append((float(s["vec"] @ qvec), s["sent_index"], s["text"]))

    best = _max_rrf(config.W_TEXT, rankings)
    hits = []
    for n, cid in enumerate(top, start=1):
        r = rows[cid]
        ranked = sorted(by_chunk.get(cid, []), reverse=True)
        key = [{"text": t, "score": round(sc, 4), "sent_index": si} for sc, si, t in ranked[:2]
               if sc >= ranked[0][0] - 0.03]       # 1위와 거의 같은 2위까지
        hits.append({
            "ref": f"T{n}", "id": cid, "document": r["document"], "page": r["page"],
            "kind": r["kind"], "text": r["text"], "key_sentences": key,
            "score": round(fused[cid] / best, 4),
            "signals": {
                "dense": {"rank": rank_of["dense"].get(cid), "score": _r(dense_score.get(cid))},
                "sentence": {"rank": rank_of["sentence"].get(cid),
                             "score": _r(best_sent[cid]["score"]) if cid in best_sent else None},
                "bm25": {"rank": rank_of["bm25"].get(cid), "score": _r(bm_score.get(cid))},
            },
        })
    return hits


def _r(x):
    return None if x is None else round(float(x), 4)


# ── 이미지 검색 ──────────────────────────────────────────────────────────
def search_images(qvec, k, text_hits, where=None):
    vis = store.query(store.images(), qvec, config.CANDIDATES, where, embeddings=True)
    caps = store.query(store.captions(), qvec, config.CANDIDATES, where)
    cand = {r["id"]: r for r in vis}

    # 상위 텍스트 결과와 같은 페이지의 그림
    page_strength = {}
    for n, h in enumerate(text_hits[:config.PAGE_LINK_TOP], start=1):
        same = store.get(store.images(), embeddings=True, where={
            "$and": [{"document": h["document"]}, {"page": h["page"]}]})
        for r in same:
            cand.setdefault(r["id"], r)
            page_strength.setdefault(r["id"], (n, h["ref"]))
    cap_score = {c["image_id"]: c["score"] for c in caps}
    missing = [c["image_id"] for c in caps if c["image_id"] not in cand]
    if missing:
        for r in store.get(store.images(), ids=missing, embeddings=True):
            cand[r["id"]] = r
    if not cand:
        return []

    for r in cand.values():                     # 후보 전체의 시각 점수를 같은 기준으로 계산
        r["visual"] = float(r["vec"] @ qvec)
    rankings = {
        "visual": sorted(cand, key=lambda i: cand[i]["visual"], reverse=True),
        "caption": [c["image_id"] for c in caps if c["image_id"] in cand],
        "page": sorted(page_strength, key=lambda i: page_strength[i][0]),
    }
    fused = _rrf(rankings, config.W_IMAGE)
    best = _max_rrf(config.W_IMAGE, rankings)
    rank_of = {name: {i: n for n, i in enumerate(ids, start=1)} for name, ids in rankings.items()}

    chosen = _mmr(cand, fused, k)
    hits = []
    for n, iid in enumerate(chosen, start=1):
        r = cand[iid]
        hits.append({
            "ref": f"I{n}", "id": iid, "document": r["document"], "page": r["page"],
            "kind": r["kind"], "caption": r["caption"], "context": r["context"],
            "width": r["width"], "height": r["height"], "has_bbox": bool(r.get("bbox")),
            "score": round(fused[iid] / best, 4),
            "signals": {
                "visual": {"rank": rank_of["visual"].get(iid), "score": _r(r["visual"])},
                "caption": {"rank": rank_of["caption"].get(iid), "score": _r(cap_score.get(iid))},
                "page": {"rank": rank_of["page"].get(iid),
                         "with": page_strength[iid][1] if iid in page_strength else None},
            },
        })
    return hits


def _mmr(cand, fused, k):
    """관련성(융합 점수)과 이미 고른 그림과의 유사도를 함께 고려해 k 장을 고른다.
    같은 캡션을 공유하는 패널은 유사도 0.9 이상으로 간주해 한 그림이 결과를 독점하지 않게 한다."""
    ids = sorted(fused, key=fused.get, reverse=True)
    if not ids:
        return []
    top = fused[ids[0]]
    chosen = []
    while ids and len(chosen) < k:
        def gain(i):
            rel = fused[i] / top
            if not chosen:
                return rel
            sim = 0.0
            for j in chosen:
                s = float(cand[i]["vec"] @ cand[j]["vec"])
                if cand[i]["caption"] and cand[i]["caption"] == cand[j]["caption"]:
                    s = max(s, 0.9)
                sim = max(sim, s)
            return config.MMR_LAMBDA * rel - (1 - config.MMR_LAMBDA) * sim
        nxt = max(ids, key=gain)
        chosen.append(nxt)
        ids.remove(nxt)
    return chosen


# ── 통합 ─────────────────────────────────────────────────────────────────
def search(query, k_text=None, k_image=None, use_text=True, use_image=True, documents=None):
    t0 = time.perf_counter()
    qvec = embedder.embed_query(query)
    t1 = time.perf_counter()
    where = {"document": {"$in": documents}} if documents else None
    text_hits = search_text(query, qvec, k_text or config.TOP_K_TEXT, where) if use_text else []
    # 이미지만 켠 경우에도 페이지 연결 신호를 쓰도록 내부적으로 텍스트 상위 결과를 계산
    link = text_hits or (search_text(query, qvec, config.PAGE_LINK_TOP, where) if use_image else [])
    image_hits = search_images(qvec, k_image or config.TOP_K_IMAGE, link, where) if use_image else []
    return {"query": query, "text": text_hits, "images": image_hits,
            "timing": {"embed_ms": round((t1 - t0) * 1000), "search_ms":
                       round((time.perf_counter() - t1) * 1000)}}
