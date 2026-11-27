"""적재 파이프라인: 파싱 → 청킹·문장 분할 → 임베딩(텍스트·문장·이미지·캡션) → 두 DB 적재."""
import time

from . import chunking, embedder, parsing, store


def ingest(path, caption="", on_progress=None):
    """파일 하나(PDF 또는 이미지)를 적재한다.

    on_progress(stage, done, total, message) 로 단계별 진행을 알린다.
    """
    def report(stage, done=0, total=0, msg=""):
        if on_progress:
            on_progress(stage, done, total, msg)

    t0 = time.perf_counter()
    report("parse", msg="PDF 파싱 · 이미지 추출")
    parsed = parsing.parse_any(path, caption)
    chunk_list = chunking.chunk_pages(parsed["pages"])
    sent_list = [{"text": s, "page": c["page"], "chunk_index": c["chunk_index"], "sent_index": j}
                 for c in chunk_list for j, s in enumerate(chunking.split_sentences(c["text"]))]
    imgs = parsed["images"]

    report("text", 0, 1, f"텍스트 임베딩: 청크 {len(chunk_list)} · 문장 {len(sent_list)}")
    chunk_vecs = embedder.embed_documents([c["text"] for c in chunk_list])
    sent_vecs = embedder.embed_documents([s["text"] for s in sent_list])
    cap_texts = [im["caption"] or im["context"] for im in imgs if (im["caption"] or im["context"])]
    caption_vecs = embedder.embed_documents(cap_texts)
    report("text", 1, 1, "텍스트 임베딩 완료")

    def step(done, total):
        report("image", done, total, f"이미지 임베딩 {done}/{total}")

    report("image", 0, len(imgs), f"이미지 임베딩 0/{len(imgs)}")
    # interleaved: 캡션(없으면 페이지 제목)을 이미지와 같은 입력에 넣어 문맥을 함께 담는다
    image_vecs = embedder.embed_images(
        [(im["path"], im["caption"] or im["context"]) for im in imgs], on_step=step)

    report("store", msg="DB 적재")
    counts = store.replace_document(parsed, chunk_list, chunk_vecs, sent_list, sent_vecs,
                                    image_vecs, caption_vecs)
    counts["seconds"] = round(time.perf_counter() - t0, 1)
    counts["document"] = parsed["document"]
    report("done", 1, 1, "완료")
    return counts
