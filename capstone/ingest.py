"""명령줄 적재: PDF·이미지 → Text DB / Image DB.

사용법:
  python ingest.py                 # 프로젝트 루트의 *.pdf 전부
  python ingest.py a.pdf b.png     # 지정한 파일만
  python ingest.py --dry-run       # 파싱·청킹 결과만 보고 임베딩/적재는 하지 않음
"""
import argparse
import sys
from pathlib import Path

from mmrag import chunking, config, parsing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    files = [Path(p) for p in args.files] or sorted(config.PDF_DIR.glob("*.pdf"))
    if not files:
        sys.exit(f"자료가 없습니다: {config.PDF_DIR}")

    for f in files:
        if args.dry_run:
            parsed = parsing.parse_any(f)
            chunks = chunking.chunk_pages(parsed["pages"])
            n_sent = sum(len(chunking.split_sentences(c["text"])) for c in chunks)
            print(f"\n== {parsed['document']}  청크 {len(chunks)} · 문장 {n_sent} · "
                  f"이미지 {len(parsed['images'])}")
            for im in parsed["images"]:
                print(f"    p{im['page']:<2} {im['width']}x{im['height']:<5} "
                      f"{im['caption'][:60] or '(문맥) ' + im['context'][:50]}")
            continue

        from mmrag import pipeline

        def progress(stage, done, total, msg):
            print(f"\r  [{stage}] {msg}" + " " * 10, end="", file=sys.stderr, flush=True)

        print(f"\n== {f.name}")
        res = pipeline.ingest(f, on_progress=progress)
        print(f"\n  청크 {res['chunks']} · 문장 {res['sentences']} · 이미지 {res['images']} · "
              f"캡션 {res['captions']}  ({res['seconds']}s)")

    if not args.dry_run:
        from mmrag import store
        print("\n[DB 현황]", store.counts())


if __name__ == "__main__":
    main()
