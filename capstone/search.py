"""명령줄 검색: 하이브리드 텍스트 검색 + 멀티모달 이미지 검색 (신호별 순위 표시).

사용법:
  python search.py "솔더 보이드 X-ray 사진"
  python search.py "die tilt 측정 결과" -k 3
"""
import argparse

from mmrag import retrieval


def _sig(sig):
    return " ".join(f"{k}#{v['rank']}" if v.get("rank") else f"{k}-" for k, v in sig.items())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("-k", type=int, default=3)
    args = ap.parse_args()

    res = retrieval.search(args.query, args.k, args.k)
    print(f"\n질의: {args.query}   ({res['timing']})")
    print("\n[텍스트]")
    for h in res["text"]:
        key = h["key_sentences"][0]["text"][:150] if h["key_sentences"] else h["text"][:150]
        print(f"  {h['ref']} {h['score']:.2f}  {h['document'][:28]} p{h['page']}  [{_sig(h['signals'])}]")
        print(f"        ▶ {key}")
    print("\n[이미지]")
    for h in res["images"]:
        print(f"  {h['ref']} {h['score']:.2f}  {h['document'][:28]} p{h['page']}  [{_sig(h['signals'])}]")
        print(f"        {h['caption'] or '(문맥) ' + h['context']}"[:140])


if __name__ == "__main__":
    main()
