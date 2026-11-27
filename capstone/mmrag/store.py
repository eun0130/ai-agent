"""벡터 저장소: 독립된 ChromaDB 두 개.

Text DB  (chroma_db/text)  : chunks    — 청크 벡터 (답변 근거 단위)
                             sentences — 문장 벡터 (정밀 매칭·핵심 문장 하이라이트)
Image DB (chroma_db/image) : images    — 이미지 벡터 (캡션·제목과 함께 interleaved 임베딩)
                             captions  — 캡션 텍스트 벡터 (텍스트 질의 ↔ 캡션)

앱에서 계산한 벡터를 넣으므로 Chroma 기본 임베딩 함수는 쓰지 않는다. 거리는 cosine.
"""
import threading

import chromadb
import numpy as np

from . import config

_CLIENTS = {}
_LOCK = threading.Lock()


def _col(db, name):
    with _LOCK:
        if db not in _CLIENTS:
            path = config.TEXT_DB_DIR if db == "text" else config.IMAGE_DB_DIR
            path.mkdir(parents=True, exist_ok=True)
            _CLIENTS[db] = chromadb.PersistentClient(path=str(path))
        return _CLIENTS[db].get_or_create_collection(
            name, metadata={"hnsw:space": "cosine"}, embedding_function=None)


def chunks():
    return _col("text", "chunks")


def sentences():
    return _col("text", "sentences")


def images():
    return _col("image", "images")


def captions():
    return _col("image", "captions")


ALL = (chunks, sentences, images, captions)


def _add(col, ids, docs, metas, vecs, batch=500):
    for i in range(0, len(ids), batch):
        col.add(ids=ids[i:i + batch], documents=docs[i:i + batch],
                metadatas=metas[i:i + batch],
                embeddings=np.asarray(vecs[i:i + batch], np.float32))


def delete_document(document):
    for col in ALL:
        col().delete(where={"document": document})


def replace_document(parsed, chunk_list, chunk_vecs, sent_list, sent_vecs,
                     image_vecs, caption_vecs):
    """문서 하나를 두 DB 에 다시 적재한다(기존 항목은 지움)."""
    doc, src, kind = parsed["document"], parsed["source"], parsed["kind"]
    delete_document(doc)
    base = {"document": doc, "source": src, "kind": kind}

    _add(chunks(),
         [f"{doc}#t{c['chunk_index']}" for c in chunk_list],
         [c["text"] for c in chunk_list],
         [{**base, "page": c["page"], "chunk_index": c["chunk_index"],
           "n_chars": len(c["text"])} for c in chunk_list],
         chunk_vecs)
    _add(sentences(),
         [f"{doc}#t{s['chunk_index']}s{s['sent_index']}" for s in sent_list],
         [s["text"] for s in sent_list],
         [{**base, "page": s["page"], "chunk_id": f"{doc}#t{s['chunk_index']}",
           "sent_index": s["sent_index"]} for s in sent_list],
         sent_vecs)

    imgs = parsed["images"]
    img_ids = [f"{doc}#i{i}" for i in range(len(imgs))]
    _add(images(), img_ids,
         [im["caption"] or im["context"] for im in imgs],
         [{**base, "page": im["page"], "image_path": im["path"], "caption": im["caption"],
           "context": im["context"], "width": im["width"], "height": im["height"],
           "bbox": ",".join(map(str, im["bbox"]))} for im in imgs],
         image_vecs)
    # 캡션(없으면 페이지 제목)이 있는 이미지만 캡션 벡터를 둔다
    cap_rows = [(iid, im) for iid, im in zip(img_ids, imgs) if (im["caption"] or im["context"])]
    if cap_rows:
        _add(captions(), [iid for iid, _ in cap_rows],
             [im["caption"] or im["context"] for _, im in cap_rows],
             [{**base, "image_id": iid, "page": im["page"]} for iid, im in cap_rows],
             caption_vecs)
    return {"chunks": len(chunk_list), "sentences": len(sent_list),
            "images": len(imgs), "captions": len(cap_rows)}


def query(col, vec, n, where=None, embeddings=False):
    """벡터 검색. 점수 = 1 - cosine distance."""
    count = col.count()
    if count == 0:
        return []
    inc = ["documents", "metadatas", "distances"] + (["embeddings"] if embeddings else [])
    res = col.query(query_embeddings=np.asarray([vec], np.float32), n_results=min(n, count),
                    where=where, include=inc)
    out = []
    for j, (i, t, m, d) in enumerate(zip(res["ids"][0], res["documents"][0],
                                         res["metadatas"][0], res["distances"][0])):
        row = {"id": i, "text": t, "score": 1 - d, **m}
        if embeddings:
            row["vec"] = np.asarray(res["embeddings"][0][j], np.float32)
        out.append(row)
    return out


def get(col, ids=None, where=None, embeddings=False):
    inc = ["documents", "metadatas"] + (["embeddings"] if embeddings else [])
    res = col.get(ids=ids, where=where, include=inc)
    out = []
    for j, (i, t, m) in enumerate(zip(res["ids"], res["documents"], res["metadatas"])):
        row = {"id": i, "text": t, **m}
        if embeddings:
            row["vec"] = np.asarray(res["embeddings"][j], np.float32)
        out.append(row)
    return out


def library():
    """문서별 현황: 두 DB 의 항목 수."""
    docs = {}
    for name, fn in (("chunks", chunks), ("sentences", sentences),
                     ("images", images), ("captions", captions)):
        for m in fn().get(include=["metadatas"])["metadatas"]:
            d = docs.setdefault(m["document"], {"document": m["document"], "kind": m["kind"],
                                                "source": m["source"], "chunks": 0,
                                                "sentences": 0, "images": 0, "captions": 0,
                                                "pages": 0})
            d[name] += 1
            d["pages"] = max(d["pages"], m.get("page", 0))
    return sorted(docs.values(), key=lambda d: d["document"])


def counts():
    return {"text_db": {"chunks": chunks().count(), "sentences": sentences().count()},
            "image_db": {"images": images().count(), "captions": captions().count()}}
