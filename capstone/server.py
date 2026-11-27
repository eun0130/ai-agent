"""멀티모달 RAG 웹 서버 (표준 라이브러리 http.server).

실행: .venv\\Scripts\\python.exe server.py  →  http://127.0.0.1:8790/

API
  GET  /api/status                 모델 로드 여부, 두 DB 현황, 생성(LLM) 사용 가능 여부, 적재 작업
  GET  /api/library                문서 목록
  POST /api/upload?name=&caption=  본문 = 파일 바이트(PDF·이미지). 적재 작업을 큐에 넣는다
  POST /api/delete                 {"document"}
  POST /api/search                 {"query", "k_text", "k_image", "use_text", "use_image",
                                    "answer", "documents"}
  POST /api/report                 {"search_id", "pptx"} → 보고서(+PPT 다운로드 주소)
  POST /api/pptx                   {"report"} → 이미 만든 보고서를 PPT 로 변환
  GET  /api/image?id=              이미지 원본
  GET  /api/page?id=&keys=         근거 위치를 칠한 PDF 페이지 PNG
  GET  /api/download?file=         생성한 PPT
"""
import json
import mimetypes
import queue
import re
import sys
import threading
import time
import traceback
import uuid
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from mmrag import answer, config, embedder, llm, parsing, pipeline, preview, report, retrieval, store

MAX_UPLOAD = 200 * 1024 * 1024
JOBS = OrderedDict()
JOB_QUEUE = queue.Queue()
SEARCHES = OrderedDict()          # search_id → 검색 결과 (보고서 생성에 재사용)


def log(*a):
    print("[server]", *a, file=sys.stderr, flush=True)


# ── 적재 작업 ───────────────────────────────────────────────────────────
def worker():
    while True:
        job = JOB_QUEUE.get()
        job["status"] = "running"
        job["started"] = time.time()

        def progress(stage, done, total, msg):
            job.update(stage=stage, done=done, total=total, message=msg)

        try:
            job["result"] = pipeline.ingest(job["path"], job["caption"], progress)
            job["status"] = "done"
            retrieval.invalidate()
            log("적재 완료", job["result"])
            if job.get("sample"):
                _mark_samples()
        except Exception as exc:                     # noqa: BLE001
            job.update(status="error", message=f"적재 실패: {exc}")
            traceback.print_exc()
        job["finished"] = time.time()


def _safe_name(name):
    name = Path(unquote(name)).name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or f"upload_{uuid.uuid4().hex[:6]}"


# ── HTTP ────────────────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    server_version = "mmrag/1.0"

    def log_message(self, fmt, *args):            # 정적 파일 로그는 생략
        if "/api/" in (args[0] if args else ""):
            log(fmt % args)

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _err(self, code, msg):
        self._send(code, {"error": msg})

    def _json(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

    # GET
    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path in ("/", "/index.html"):
                return self._static("index.html")
            if url.path.startswith("/static/"):
                return self._static(url.path[len("/static/"):])
            if url.path == "/api/status":
                return self._send(200, status())
            if url.path == "/api/library":
                return self._send(200, store.library())
            if url.path == "/api/image":
                rows = store.get(store.images(), ids=[q.get("id", "")])
                if not rows:
                    return self._err(404, "이미지를 찾을 수 없습니다.")
                p = Path(rows[0]["image_path"])
                return self._send(200, p.read_bytes(), "image/png",
                                  {"Cache-Control": "max-age=3600"})
            if url.path == "/api/page":
                keys = [int(k) for k in q.get("keys", "").split(",") if k.strip().isdigit()]
                png, _ = preview.render(q.get("id", ""), keys)
                return self._send(200, png, "image/png")
            if url.path == "/api/download":
                name = Path(q.get("file", "")).name
                p = config.REPORT_DIR / name
                if not name.endswith(".pptx") or not p.is_file():
                    return self._err(404, "파일이 없습니다.")
                return self._send(200, p.read_bytes(),
                                  "application/vnd.openxmlformats-officedocument."
                                  "presentationml.presentation",
                                  {"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})
            return self._err(404, "없는 경로입니다.")
        except KeyError:
            return self._err(404, "항목을 찾을 수 없습니다.")
        except ValueError as exc:
            return self._err(400, str(exc))
        except Exception as exc:                     # noqa: BLE001
            traceback.print_exc()
            return self._err(500, f"서버 오류: {exc}")

    def _static(self, rel):
        p = (config.STATIC_DIR / rel).resolve()
        if config.STATIC_DIR.resolve() not in p.parents or not p.is_file():
            return self._err(404, "없는 파일입니다.")
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, p.read_bytes(), ctype)

    # POST
    def do_POST(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/api/upload":
                return self._upload(q)
            body = self._json()
            if url.path == "/api/delete":
                store.delete_document(body.get("document", ""))
                retrieval.invalidate()
                return self._send(200, {"ok": True})
            if url.path == "/api/search":
                return self._search(body)
            if url.path == "/api/report":
                return self._report(body)
            if url.path == "/api/pptx":
                return self._pptx(body)
            return self._err(404, "없는 경로입니다.")
        except Exception as exc:                     # noqa: BLE001
            traceback.print_exc()
            return self._err(500, f"서버 오류: {exc}")

    def _upload(self, q):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_UPLOAD:
            return self._err(400, "파일이 비었거나 200MB 를 넘습니다.")
        name = _safe_name(q.get("name", "upload.pdf"))
        ext = Path(name).suffix.lower()
        if ext != ".pdf" and ext not in parsing.IMAGE_EXT:
            return self._err(400, "PDF 또는 이미지(png·jpg·webp 등)만 올릴 수 있습니다.")
        config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        path = config.UPLOAD_DIR / name
        path.write_bytes(self.rfile.read(n))
        return self._send(200, _job_view(enqueue(path, q.get("caption", ""))))

    def _search(self, body):
        query = (body.get("query") or "").strip()
        if not query:
            return self._err(400, "검색어를 입력하세요.")
        k_text = max(1, min(int(body.get("k_text") or config.TOP_K_TEXT), 12))
        k_image = max(1, min(int(body.get("k_image") or config.TOP_K_IMAGE), 12))
        result = retrieval.search(query, k_text, k_image,
                                  use_text=body.get("use_text", True),
                                  use_image=body.get("use_image", True),
                                  documents=body.get("documents") or None)
        sid = uuid.uuid4().hex[:10]
        result["search_id"] = sid
        SEARCHES[sid] = result
        while len(SEARCHES) > 20:
            SEARCHES.popitem(last=False)
        if body.get("answer"):
            t0 = time.perf_counter()
            try:
                result["answer"] = answer.answer(result)
            except llm.LLMError as exc:
                result["answer"] = {"error": str(exc)}
            result["timing"]["answer_ms"] = round((time.perf_counter() - t0) * 1000)
        return self._send(200, result)

    def _report(self, body):
        result = SEARCHES.get(body.get("search_id", ""))
        if not result:
            return self._err(404, "검색 결과가 만료되었습니다. 다시 검색하세요.")
        rep = report.build(result)
        if body.get("pptx"):
            _attach_pptx(rep)
        return self._send(200, rep)

    def _pptx(self, body):
        rep = body.get("report")
        if not isinstance(rep, dict) or "evidence" not in rep:
            return self._err(400, "보고서 데이터가 없습니다.")
        return self._send(200, _attach_pptx(rep))


def _attach_pptx(rep):
    """보고서 dict → PPT 파일을 만들고 다운로드 주소를 붙인다."""
    config.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w가-힣]+", "_", rep.get("title") or rep.get("query", ""))[:30].strip("_")
    name = f"{time.strftime('%Y%m%d_%H%M%S')}_{stem or 'report'}.pptx"
    report.to_pptx(rep, config.REPORT_DIR / name)
    rep["pptx"] = f"/api/download?file={name}"
    rep["pptx_name"] = name
    return rep


def _job_view(job):
    return {k: job[k] for k in ("id", "file", "status", "stage", "done", "total", "message")
            } | {"result": job.get("result")}


def status():
    return {"model_loaded": embedder.loaded(), "llm": llm.available(),
            "gen_model": config.GEN_MODEL, "image_mode": config.IMAGE_EMBED_MODE,
            "weights": {"text": config.W_TEXT, "image": config.W_IMAGE, "rrf_k": config.RRF_K},
            "db": store.counts(), "jobs": [_job_view(j) for j in reversed(JOBS.values())]}


def enqueue(path, caption=""):
    job = {"id": uuid.uuid4().hex[:8], "file": Path(path).name, "path": str(path),
           "caption": caption, "status": "queued", "stage": "queue",
           "done": 0, "total": 0, "message": "대기 중", "created": time.time()}
    JOBS[job["id"]] = job
    while len(JOBS) > 30:
        JOBS.popitem(last=False)
    JOB_QUEUE.put(job)
    return job


BOOT_MARK = config.ROOT / "data" / ".samples_loaded"


def bootstrap():
    """처음 실행할 때 프로젝트 루트의 샘플 PDF 중 아직 DB 에 없는 것을 자동으로 적재한다.
    모두 들어가면 표시 파일을 남겨, 이후 사용자가 지운 샘플을 다시 넣지 않는다."""
    if BOOT_MARK.is_file():
        return
    have = {d["document"] for d in store.library()}
    todo = [p for p in sorted(config.PDF_DIR.glob("*.pdf")) if p.name not in have]
    if not todo:
        _mark_samples()
    for pdf in todo:
        log("샘플 자료 자동 적재:", pdf.name)
        enqueue(pdf)["sample"] = True


def _mark_samples():
    have = {d["document"] for d in store.library()}
    if all(p.name in have for p in config.PDF_DIR.glob("*.pdf")):
        BOOT_MARK.parent.mkdir(parents=True, exist_ok=True)
        BOOT_MARK.write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")


def main():
    threading.Thread(target=worker, daemon=True).start()
    bootstrap()
    threading.Thread(target=embedder.get_model, daemon=True).start()   # 모델 미리 로드
    srv = ThreadingHTTPServer((config.HOST, config.PORT), Handler)
    log(f"http://{config.HOST}:{config.PORT}/  (Ctrl+C 로 종료)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
