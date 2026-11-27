# -*- coding: utf-8 -*-
"""로컬 웹서버와 API.

화면은 네 구획이고, 각 구획이 앞 구획의 산출물을 받는다.
  ① 문서   → ② 청킹 → ③ 임베딩·적재 → ④ 검색 테스트
"""

import json
import os
import re
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import answer as answer_mod
from . import chunking, config, hyde, keysent, llm, parsing, rerank, store

# 파싱 결과와 청킹 결과는 서버 메모리에 보관한다. 서버를 종료하면 사라진다.
# 적재한 데이터만 chroma_db에 남는다.
STATE = {"doc": None, "name": None, "chunks": [], "strategy": None, "size": None}


def _read_upload(headers, rfile):
    """multipart/form-data에서 파일 하나를 꺼낸다. → (파일명, 바이트)

    표준 라이브러리의 cgi 모듈은 Python 3.13에서 제거되었다. PC마다
    Python 버전이 다를 수 있어 직접 파싱한다.
    """
    ctype = headers.get("Content-Type") or ""
    m = re.search(r'boundary="?([^";]+)"?', ctype)
    if not m:
        return None, None
    boundary = ("--" + m.group(1)).encode()
    raw = rfile.read(int(headers.get("Content-Length") or 0))

    for part in raw.split(boundary):
        if b"\r\n\r\n" not in part:
            continue
        head, _, data = part.partition(b"\r\n\r\n")
        head_s = head.decode("utf-8", "replace")
        if "filename=" not in head_s:
            continue
        fn = re.search(r'filename="([^"]*)"', head_s)
        if not fn or not fn.group(1):
            continue
        return fn.group(1), data.rstrip(b"\r\n-")
    return None, None


def _json(handler, obj, code=200):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    server_version = "rag-lab"

    def log_message(self, fmt, *args):
        print("  %s" % (fmt % args))

    # ── 정적 파일 ───────────────────────────────────────────────────
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            path = "/index.html"
        if path == "/api/status":
            return self._api_status()
        if path == "/api/document":
            return self._api_document()
        if path == "/api/chunks":
            return self._api_chunks()

        fs = os.path.join(config.STATIC_DIR, path.lstrip("/"))
        if not os.path.isfile(fs):
            return _json(self, {"error": "not found"}, 404)
        ctype = ("text/html" if fs.endswith(".html") else
                 "text/css" if fs.endswith(".css") else
                 "application/javascript" if fs.endswith(".js") else
                 "application/octet-stream")
        with open(fs, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "%s; charset=utf-8" % ctype)
        # 화면 파일을 고친 뒤 새로고침하면 바로 반영되도록 캐시하지 않는다
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/document/reset":
                STATE.update(doc=None, name=None, chunks=[], strategy=None, size=None)
                return _json(self, {"ok": True})
            if path == "/api/upload":
                return self._api_upload()
            if path == "/api/chunk":
                return self._api_chunk()
            if path == "/api/embed":
                return self._api_embed()
            if path == "/api/search":
                return self._api_search()
            if path in ("/api/store/document", "/api/store/delete-document"):
                body = self._body()
                name = body.get("document")
                if not isinstance(name, str) or not name.strip():
                    return _json(self, {"error": "문서명을 지정하세요"}, 400)
                if path == "/api/store/document":
                    offset = max(0, int(body.get("offset", 0)))
                    return _json(self, store.document_records(name, offset))
                deleted = store.delete_document(name)
                return _json(self, {"deleted": deleted, "status": store.status()})
            if path == "/api/vector":
                return self._api_vector()
            if path == "/api/reset":
                store.reset()
                return _json(self, {"ok": True, "status": store.status()})
            return _json(self, {"error": "not found"}, 404)
        except Exception as e:                 # noqa: BLE001
            traceback.print_exc()
            return _json(self, {"error": str(e)}, 500)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    # ── ① 문서 ─────────────────────────────────────────────────────
    def _api_upload(self):
        filename, data = _read_upload(self.headers, self.rfile)
        if not filename or not data:
            return _json(self, {"error": "파일이 없습니다"}, 400)

        os.makedirs(config.DATA_DIR, exist_ok=True)
        name = os.path.basename(filename)
        dest = os.path.join(config.DATA_DIR, name)
        with open(dest, "wb") as f:
            f.write(data)

        STATE.update(doc=None, name=None, chunks=[], strategy=None, size=None)
        print("파싱 시작 — %s" % name)
        doc = parsing.parse_pdf(dest)
        STATE.update({"doc": doc, "name": name, "chunks": [],
                      "strategy": None, "size": None})
        print("파싱 완료 — %d쪽 / %d자 / 글자가 거의 없는 페이지 %d쪽"
              % (doc["n_pages"], doc["n_chars"], len(doc["thin_pages"])))
        return _json(self, self._doc_payload())

    def _doc_payload(self):
        doc = STATE["doc"]
        if not doc:
            return {"loaded": False}
        return {
            "loaded": True,
            "name": STATE["name"],
            "n_pages": doc["n_pages"],
            "n_chars": doc["n_chars"],
            "thin_pages": doc["thin_pages"],
            "empty_pages": doc["empty_pages"],
            "pages": [{"page": p["page"], "n_chars": p["n_chars"],
                       "thin": parsing.is_thin(p)} for p in doc["pages"]],
        }

    def _api_document(self):
        q = self.path.split("?", 1)
        page = 1
        if len(q) > 1:
            for kv in q[1].split("&"):
                if kv.startswith("page="):
                    page = int(kv[5:] or 1)
        doc = STATE["doc"]
        if not doc:
            return _json(self, {"loaded": False})
        page = max(1, min(page, doc["n_pages"]))
        p = doc["pages"][page - 1]
        return _json(self, {"loaded": True, "page": page,
                            "n_pages": doc["n_pages"],
                            "n_chars": p["n_chars"],
                            "thin": parsing.is_thin(p),
                            "text": p["text"]})

    # ── ② 청킹 ─────────────────────────────────────────────────────
    def _api_chunk(self):
        if not STATE["doc"]:
            return _json(self, {"error": "먼저 PDF를 올려 주세요"}, 400)
        body = self._body()
        strategy = body.get("strategy", "fixed")
        size = body.get("size", config.CHUNK_SIZE_DEFAULT)
        chunks, info = chunking.chunk_with_info(STATE["doc"], strategy, size)
        STATE.update({"chunks": chunks, "strategy": strategy, "size": size})
        print("청킹 — %s / %d자 기준 / 청크 %d개"
              % (config.STRATEGIES[strategy], size, len(chunks)))
        return _json(self, {"strategy": strategy,
                            "strategy_label": config.STRATEGIES[strategy],
                            "size": size,
                            "summary": chunking.summarize(chunks),
                            "semantic": info,
                            "chunks": chunks})

    def _api_chunks(self):
        return _json(self, {"chunks": STATE["chunks"],
                            "strategy": STATE["strategy"],
                            "summary": chunking.summarize(STATE["chunks"])})

    # ── ③ 임베딩 · 적재 ────────────────────────────────────────────
    def _api_embed(self):
        if not STATE["chunks"]:
            return _json(self, {"error": "먼저 청킹을 실행하세요"}, 400)
        chunks = STATE["chunks"]
        print("임베딩 시작 — %d개" % len(chunks))

        def progress(done, total):
            print("  임베딩 %d/%d" % (done, total))

        vectors = llm.embed_many([c["text"] for c in chunks], progress)
        store.add(STATE["name"], chunks, vectors)
        print("적재 완료 — %s / %d건" % (STATE["name"], len(chunks)))
        return _json(self, {"ok": True, "added": len(chunks),
                            "status": store.status()})

    def _api_status(self):
        # 새로고침해도 지금까지 진행한 단계가 화면에 그대로 복원되어야 한다
        return _json(self, {"store": store.status(),
                            "document": self._doc_payload(),
                            "chunking": {"strategy": STATE["strategy"],
                                         "label": config.STRATEGIES.get(STATE["strategy"]),
                                         "size": STATE["size"],
                                         "summary": chunking.summarize(STATE["chunks"])},
                            "strategies": config.STRATEGIES,
                            "rerankers": self._rerankers(),
                            "defaults": {"size": config.CHUNK_SIZE_DEFAULT,
                                         "k": config.TOP_K_DEFAULT}})

    @staticmethod
    def _rerankers():
        """리랭커별 사용 가능 여부. Jev는 SDK와 키가 있어야 켜진다."""
        jev_ok, jev_why = rerank.jev_status()
        return [{"id": "decisions", "label": config.RERANKERS["decisions"], "ok": True, "why": None},
                {"id": "jev", "label": config.RERANKERS["jev"], "ok": jev_ok, "why": jev_why}]

    def _api_vector(self):
        body = self._body()
        got = store.peek_vector(body.get("document"), int(body.get("chunk_index", 0)))
        return _json(self, got or {"error": "적재되지 않은 청크입니다"})

    # ── ④ 검색 ─────────────────────────────────────────────────────
    def _api_search(self):
        body = self._body()
        q = (body.get("query") or "").strip()
        k = max(1, min(int(body.get("k", config.TOP_K_DEFAULT)), config.TOP_K_MAX))
        if not q:
            return _json(self, {"error": "질문을 입력하세요"}, 400)
        # mode: None(벡터 검색만) / "hyde"(HyDE 비교) / "rerank"(리랭킹)
        mode = body.get("mode") or ("hyde" if body.get("hyde") else None)
        n = k
        if mode == "rerank":
            n = int(body.get("candidates") or config.RERANK_CANDIDATES_DEFAULT)
            if n not in config.RERANK_CANDIDATES:
                n = config.RERANK_CANDIDATES_DEFAULT
            k = min(k, n)
        vec = llm.embed_one(q)
        hits = store.query(vec, n)
        print("검색 — %r → 1위 %s" % (q[:40], hits[0]["chunk_index"] if hits else "없음"))

        out = {"query": q, "k": k, "mode": mode, "hits": hits,
               "query_vector_head": [round(float(x), 4) for x in vec[:10]],
               "dim": len(vec)}

        # 리랭킹: 벡터 검색 후보 n개를 Decisions API로 다시 정렬해 상위 k개를 근거로 쓴다
        rr = None
        if mode == "rerank":
            engine = body.get("reranker") or "decisions"
            if engine not in config.RERANKERS:
                engine = "decisions"
            ranked, latency, model = rerank.rerank(q, hits, engine)
            pos = {(h["document"], h["chunk_index"]): h["rank"] for h in ranked}
            for h in hits:                     # 왼쪽 후보 목록에 리랭킹 후 순위를 표시한다
                h["rerank_rank"] = pos[(h["document"], h["chunk_index"])]
            rr = {"hits": ranked[:k], "candidates": len(hits), "latency": latency,
                  "engine": engine, "engine_label": config.RERANKERS[engine], "model": model,
                  "refused": sum(1 for h in ranked if h["rerank_refused"])}
            out["rerank"] = rr
            print("   리랭킹(%s) — 후보 %d개 / %.2f초 → 1위 #%s (벡터 %s위)"
                  % (engine, len(hits), latency, ranked[0]["chunk_index"] if ranked else "-",
                     ranked[0]["vector_rank"] if ranked else "-"))

        # HyDE: 가상 답변을 만들어 그 벡터로 한 번 더 검색한다
        hy = None
        if mode == "hyde":
            t0 = time.time()
            hypo = hyde.hypothetical(q)
            gen_latency = time.time() - t0
            hvec = llm.embed_one(hypo)
            hy = {"hypothetical": hypo, "hits": store.query(hvec, k),
                  "query_vector_head": [round(float(x), 4) for x in hvec[:10]],
                  "gen_latency": round(gen_latency, 2), "model": config.GEN_MODEL}
            ids = lambda hs: {(h["document"], h["chunk_index"]) for h in hs}   # noqa: E731
            hy["overlap"] = len(ids(hits) & ids(hy["hits"]))
            out["hyde"] = hy
            print("   HyDE — 가상 답변 %d자 / %.2f초 → 1위 %s / 기존과 겹침 %d/%d"
                  % (len(hypo), gen_latency,
                     hy["hits"][0]["chunk_index"] if hy["hits"] else "없음", hy["overlap"], k))

        # 근거 청크마다 질문과 가장 가까운 문장을 찾는다. 양쪽 결과를 한 번에 임베딩한다.
        # 실패해도 검색 결과는 돌려준다.
        # 리랭킹 모드에서는 근거로 쓰는 상위 k개에만 표시한다.
        out["key_error"] = None
        targets = rr["hits"] if rr else hits + (hy["hits"] if hy else [])
        try:
            n_sent = keysent.annotate(targets, vec)
            print("   핵심 문장 — 문장 %d개 임베딩" % n_sent)
        except llm.LLMError as e:
            out["key_error"] = "핵심 문장을 찾지 못했습니다 — %s" % e

        # 답변 생성은 선택 사항이다. 검색 결과를 먼저 확인한 뒤 켤 수 있다.
        # HyDE 비교 중이면 두 답변을 동시에 만든다.
        if body.get("answer"):
            def timed(hs):
                t0 = time.time()
                got = answer_mod.answer(q, hs)
                return {**got, "latency": round(time.time() - t0, 2), "model": config.GEN_MODEL}

            if rr:                             # 리랭킹 결과 상위 k개로만 답한다
                got = rr["answer"] = timed(rr["hits"])
            else:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    base_f = pool.submit(timed, hits)
                    hyde_f = pool.submit(timed, hy["hits"]) if hy else None
                    got = out["answer"] = base_f.result()
                    if hyde_f:
                        hy["answer"] = hyde_f.result()
            print("   답변 생성 — %d자 프롬프트 / %.2f초" % (got["prompt_chars"], got["latency"]))
        return _json(self, out)


def serve():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    srv = ThreadingHTTPServer((config.HOST, config.PORT), Handler)
    print("rag-lab  http://%s:%d/" % (config.HOST, config.PORT))
    print("종료하려면 이 창에서 Ctrl+C를 누르세요.\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n종료합니다.")
