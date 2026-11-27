"""이미지 검색 방식 비교 평가.

질의마다 정답 그림(문서·페이지·캡션 키워드)을 정해 두고, 아래 방식의 Hit@1 / Hit@3 / MRR 을 비교한다.
  visual       : 이미지만 임베딩
  interleaved  : 캡션(없으면 페이지 제목) + <|image|> 를 한 입력으로 임베딩 (EmbeddingGemma 2)
  caption      : 캡션 텍스트 벡터만
  *+caption    : 위 벡터 순위와 캡션 순위를 RRF 로 융합 (retrieval.py 와 같은 방식)

이미지 벡터는 embedder 캐시(data/cache/image_vectors.npz)를 쓰므로 새 DB 적재 때 재사용된다.
"""
import sys

import numpy as np

from mmrag import config, embedder, parsing

A = "20190027701.pdf"
B = "57206-maintaining-low-voiding-solder-die-attach-for-power-die-while-minimizing-die-tilt.pdf"

# (질의, 문서, 페이지, 캡션에 포함될 키워드 또는 None)
QUERIES = [
    ("스프레더 위에 올려진 다이 사진", B, 1, "Fig. 1"),
    ("초음파 검사 장비에 쓰는 고무 부트 지그", B, 3, "Fig. 4"),
    ("솔더 보이드가 보이는 초음파 검사 결과 이미지", B, 4, "Fig. 5"),
    ("다이 기울기를 보여주는 그레이스케일 이미지", B, 5, "Fig. 8"),
    ("본드라인 두께와 기울기를 재기 위한 단면 사진", B, 5, "Fig. 9"),
    ("cross section image used to measure bondline", B, 5, "Fig. 9"),
    ("툴링, 스프레더, 프리폼, 다이 적층 구성", B, 6, "Fig. 10"),
    ("세 가지 베젤 형태", B, 6, "Fig. 11"),
    ("흑백 이미지에 오버레이를 얹은 보이드 분석", B, 5, "Fig. 7"),
    ("매립 배선과 센서 미앤더 코일 제작 공정", A, 4, None),
    ("NEP 측정 결과 그래프", A, 9, None),
    ("마이크로파 SQUID 멀티플렉서 판독 구조", A, 8, None),
    ("UHR 어레이 구성 요소", A, 7, None),
    ("main array pixel layout", A, 5, None),
]


def vectors(items, mode):
    """items: [(path, text)] → 벡터. embedder 의 이미지 벡터 캐시를 함께 쓴다."""
    print(f"[{mode}] 이미지 벡터 준비...", file=sys.stderr)
    return embedder.embed_images(items, progress=True, mode=mode)


def rrf(*rank_lists, weights):
    score = np.zeros(len(rank_lists[0]))
    for ranks, w in zip(rank_lists, weights):
        score += w / (config.RRF_K + ranks)
    return score


def ranks_of(scores):
    order = np.argsort(-scores)
    r = np.empty_like(order)
    r[order] = np.arange(1, len(order) + 1)
    return r


def main():
    imgs = []
    for name in (A, B):
        imgs += [{**im, "document": name} for im in parsing.parse_pdf(config.PDF_DIR / name)["images"]]
    items = [(im["path"], im["caption"] or im["context"]) for im in imgs]
    vis = vectors(items, "visual")
    inter = vectors(items, "interleaved")
    cap = embedder.embed_documents([t for _, t in items])

    def gold(doc, page, kw):
        return {i for i, im in enumerate(imgs) if im["document"] == doc and im["page"] == page
                and (kw is None or kw in im["caption"])}

    methods = {"visual": [], "interleaved": [], "caption": [],
               "visual+caption": [], "interleaved+caption": []}
    rows = []
    for q, doc, page, kw in QUERIES:
        qv = embedder.embed_query(q)
        g = gold(doc, page, kw)
        s = {"visual": vis @ qv, "interleaved": inter @ qv, "caption": cap @ qv}
        r = {k: ranks_of(v) for k, v in s.items()}
        s["visual+caption"] = rrf(r["visual"], r["caption"], weights=(1.0, config.W_IMAGE["caption"]))
        s["interleaved+caption"] = rrf(r["interleaved"], r["caption"],
                                       weights=(1.0, config.W_IMAGE["caption"]))
        line = [q[:24]]
        for m in methods:
            order = list(np.argsort(-s[m]))
            first = min(order.index(i) for i in g) + 1
            methods[m].append(first)
            line.append(first)
        rows.append(line)

    names = list(methods)
    print(f"\n{'질의':<26}" + "".join(f"{n:>21}" for n in names))
    for line in rows:
        print(f"{line[0]:<26}" + "".join(f"{v:>21}" for v in line[1:]))
    print("\n정답 첫 등장 순위 기준")
    print(f"{'방식':<22}{'Hit@1':>8}{'Hit@3':>8}{'MRR':>8}")
    for m, firsts in methods.items():
        f = np.array(firsts)
        print(f"{m:<22}{(f == 1).mean():>8.2f}{(f <= 3).mean():>8.2f}{(1 / f).mean():>8.3f}")


if __name__ == "__main__":
    main()
