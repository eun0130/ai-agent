# -*- coding: utf-8 -*-
"""벡터 기반 검색의 기본 함수.

질문을 문서와 같은 모델로 임베딩하고, ChromaDB에서 코사인 거리가 가장 가까운
청크를 꺼낸다. HyDE·리랭킹·핵심 문장 표시 없이 검색만 한다.

    from lab.retrieve import search
    for hit in search("How is RAM tested?"):
        print(hit["rank"], hit["score"], hit["document"], hit["text"][:80])
"""

from . import llm, store

DEFAULT_K = 3


def search(question, k=DEFAULT_K):
    """질문과 가장 가까운 청크 k개(기본 3개)를 유사도 높은 순으로 돌려준다.

    각 항목: rank, score(코사인 유사도), distance, text, document, chunk_index,
    page, strategy, n_chars. DB가 비어 있으면 빈 목록을 돌려준다.
    """
    question = (question or "").strip()
    if not question:
        raise ValueError("질문이 비어 있습니다")
    if k < 1:
        raise ValueError("k는 1 이상이어야 합니다")
    return store.query(llm.embed_one(question), k)
