# -*- coding: utf-8 -*-
"""rag-lab 반도체 문서 검색 MCP 서버 (stdio / 로컬 HTTP).

AI Agent가 rag-lab 벡터 DB(chroma_db/)에 적재된 반도체 기술 문서를 검색할 수 있게
`lab.retrieve.search`를 MCP 도구 하나로 내보낸다. 표준 라이브러리만 쓴다.

    python mcp_server.py           # stdio: 클라이언트가 이 프로세스를 직접 띄운다
    python mcp_server.py --http    # 로컬 서버: http://127.0.0.1:8780/mcp (Streamable HTTP)

Agent 쪽 설정 예:
    stdio : {"command": "python", "args": ["<이 파일 경로>"]}
    HTTP  : {"url": "http://127.0.0.1:8780/mcp"}

규칙:
  - stdout에는 MCP 메시지만 쓴다. 그 밖의 출력(로그·라이브러리 출력)은 stderr로 보낸다.
  - 검색에는 임베딩 API를 쓰므로 rag-lab의 .env에 OPENAI_API_KEY가 있어야 한다.
  - DB는 읽기만 한다.
"""

import contextlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from lab import config, llm, retrieve   # noqa: E402

SERVER_INFO = {"name": "rag-lab-semiconductor-search", "version": "1.0.0"}
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
K_MAX = 10

TOOL_NAME = "search_semiconductor_documents"
TOOL = {
    "name": TOOL_NAME,
    "title": "반도체 기술 문서 검색",
    "description": (
        "반도체 기술 문서 벡터 검색. rag-lab에 적재된 반도체 품질·신뢰성 문서에서 질문과 의미가 "
        "가장 가까운 본문 청크를 유사도 순으로 돌려준다(기본 3개). 다루는 주제: 반도체 소프트 에러"
        "(알파 입자·우주선 중성자, SER), SRAM/DRAM 메모리 테스트와 ECC·패리티, 반도체 패키지의 "
        "흡습 민감도(MSL)·베이킹·리플로우·박리(delamination), 반도체 제조사 품질 핸드북·PCN(공정 "
        "변경 통지) 등. 반도체 관련 사실을 답하기 전에 근거를 찾을 때 쓴다. 결과마다 문서명·쪽·청크 "
        "번호·유사도가 붙으므로 답변에 출처로 인용할 수 있다. 문서가 영문이므로 질문을 영어 "
        "기술 용어로 바꿔 검색하면 더 정확하다. 유사도가 낮으면(대략 0.3 미만) 관련 근거가 "
        "없다는 뜻일 수 있다."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "검색할 반도체 관련 질문이나 키워드. 영어 기술 용어 권장. "
                               "예: 'How is SRAM tested for soft errors?', 'MSL baking conditions before reflow'",
            },
            "k": {
                "type": "integer",
                "description": "돌려받을 청크 수 (기본 3, 최대 %d)" % K_MAX,
                "minimum": 1,
                "maximum": K_MAX,
                "default": retrieve.DEFAULT_K,
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
}

_OUT = sys.stdout.buffer          # MCP 메시지 전용. print()는 stderr로 돌린다.


def _send(message):
    _OUT.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))
    _OUT.flush()


def _log(text):
    sys.stderr.write("[rag-lab-mcp] %s\n" % text)
    sys.stderr.flush()


def _format(query, hits):
    """모델이 읽기 좋은 본문. 출처를 함께 적는다."""
    if not hits:
        return "검색 결과가 없습니다. rag-lab 벡터 DB가 비어 있습니다(③ 임베딩에서 먼저 적재)."
    lines = ["질문: %s" % query, "반도체 문서에서 가장 가까운 청크 %d개 (유사도 높은 순)" % len(hits), ""]
    for h in hits:
        lines.append("[%d] %s · %s쪽 · 청크 #%s · 유사도 %.4f"
                     % (h["rank"], h.get("document"), h.get("page"), h.get("chunk_index"), h["score"]))
        lines.append(" ".join((h.get("text") or "").split()))
        lines.append("")
    return "\n".join(lines).rstrip()


def _call_search(args):
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        return _error_result("query(검색할 질문)를 문자열로 지정하세요.")
    k = args.get("k", retrieve.DEFAULT_K)
    if not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= K_MAX:
        return _error_result("k는 1~%d 사이의 정수여야 합니다." % K_MAX)
    if not config.api_key():
        return _error_result("rag-lab의 .env에 OPENAI_API_KEY가 없어 검색할 수 없습니다.")
    try:
        # 라이브러리가 stdout에 무언가 찍어도 MCP 메시지를 깨지 않도록 stderr로 돌린다
        with contextlib.redirect_stdout(sys.stderr):
            hits = retrieve.search(query, k)
    except llm.LLMError as e:
        return _error_result("임베딩 호출 실패 — %s" % e)
    except Exception as e:                       # noqa: BLE001
        _log("검색 오류: %r" % e)
        return _error_result("검색 실패 — %s" % e)
    results = [{key: h.get(key) for key in
                ("rank", "score", "document", "page", "chunk_index", "strategy", "text")}
               for h in hits]
    _log("검색 %r → %d건" % (query[:60], len(results)))
    return {"content": [{"type": "text", "text": _format(query.strip(), hits)}],
            "structuredContent": {"query": query.strip(), "results": results},
            "isError": False}


def _error_result(text):
    return {"content": [{"type": "text", "text": text}], "isError": True}


def _handle(msg):
    """요청 하나 → 응답 dict (알림이면 None)."""
    method, mid = msg.get("method"), msg.get("id")
    params = msg.get("params") or {}
    if mid is None:                              # notifications/initialized 등 알림은 답하지 않는다
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": "반도체 기술 문서(rag-lab 벡터 DB)를 검색하는 도구 하나를 제공합니다."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        if params.get("name") != TOOL_NAME:
            raise _RpcError(-32602, "알 수 없는 도구: %s" % params.get("name"))
        return _call_search(params.get("arguments") or {})
    raise _RpcError(-32601, "지원하지 않는 메서드: %s" % method)


class _RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _dispatch(msg):
    """JSON-RPC 메시지 하나 → 응답 메시지 (알림이면 None). stdio·HTTP가 함께 쓴다."""
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "잘못된 요청"}}
    try:
        result = _handle(msg)
    except _RpcError as e:
        return {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": e.code, "message": str(e)}}
    except Exception as e:                       # noqa: BLE001
        return {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(e)}}
    if result is None:
        return None
    return {"jsonrpc": "2.0", "id": msg.get("id"), "result": result}


# ── stdio ────────────────────────────────────────────────────────────

def serve_stdio():
    _log("stdio 시작 — 도구 %s, DB %s" % (TOOL_NAME, config.STORE_DIR))
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            _send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON 파싱 실패"}})
            continue
        reply = _dispatch(msg)
        if reply is not None:
            _send(reply)


# ── Streamable HTTP (로컬 서버) ──────────────────────────────────────
# MCP Streamable HTTP 전송 방식의 최소 구현이다. 엔드포인트 하나(/mcp)에 POST로
# JSON-RPC를 받고 application/json으로 답한다. 서버가 먼저 보내는 메시지가 없으므로
# GET(SSE 스트림)은 405로 거절한다. 세션 없이 요청마다 독립적으로 처리한다.

HTTP_HOST = "127.0.0.1"
HTTP_PORT = 8780
HTTP_PATH = "/mcp"


def _origin_ok(origin):
    """DNS 리바인딩 방지: 브라우저가 보낸 Origin은 로컬 주소만 허용한다. 없으면(비브라우저) 허용."""
    if not origin:
        return True
    from urllib.parse import urlparse
    host = urlparse(origin).hostname or ""
    return host in ("127.0.0.1", "localhost", "::1")


def serve_http(host=HTTP_HOST, port=HTTP_PORT):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        server_version = "rag-lab-mcp"

        def log_message(self, fmt, *args):
            _log(fmt % args)

        def _reply(self, code, obj=None, extra=None):
            body = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            if obj is not None:
                self.send_header("Content-Type", "application/json; charset=utf-8")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _path(self):
            return self.path.split("?", 1)[0].rstrip("/") or "/"

        def do_GET(self):
            if self._path() == "/health":
                return self._reply(200, {"ok": True, "server": SERVER_INFO, "tool": TOOL_NAME,
                                         "endpoint": HTTP_PATH})
            if self._path() == HTTP_PATH:   # 서버 → 클라이언트 SSE 스트림은 제공하지 않는다
                return self._reply(405, None, {"Allow": "POST"})
            return self._reply(404, {"error": "not found"})

        def do_DELETE(self):
            return self._reply(405, None, {"Allow": "POST"})

        def do_POST(self):
            if self._path() != HTTP_PATH:
                return self._reply(404, {"error": "not found"})
            if not _origin_ok(self.headers.get("Origin")):
                return self._reply(403, {"jsonrpc": "2.0", "id": None,
                                         "error": {"code": -32600, "message": "허용되지 않은 Origin"}})
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            try:
                msg = json.loads(raw.decode("utf-8") or "null")
            except ValueError:
                return self._reply(400, {"jsonrpc": "2.0", "id": None,
                                         "error": {"code": -32700, "message": "JSON 파싱 실패"}})
            if isinstance(msg, list):           # 예전 버전 클라이언트의 일괄 요청
                replies = [r for r in (_dispatch(m) for m in msg) if r is not None]
                return self._reply(200, replies) if replies else self._reply(202)
            reply = _dispatch(msg)
            if reply is None:                   # 알림·응답 메시지는 202로 받기만 한다
                return self._reply(202)
            return self._reply(200, reply)

    srv = ThreadingHTTPServer((host, port), Handler)
    _log("HTTP 시작 — http://%s:%d%s (도구 %s, DB %s)" % (host, port, HTTP_PATH, TOOL_NAME, config.STORE_DIR))
    _log("종료하려면 Ctrl+C")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        _log("종료합니다.")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="rag-lab 반도체 문서 검색 MCP 서버")
    ap.add_argument("--http", action="store_true", help="stdio 대신 로컬 HTTP 서버로 실행")
    ap.add_argument("--host", default=HTTP_HOST, help="HTTP 바인딩 주소 (기본 127.0.0.1)")
    ap.add_argument("--port", type=int, default=HTTP_PORT, help="HTTP 포트 (기본 %d)" % HTTP_PORT)
    args = ap.parse_args(argv)
    if args.http:
        serve_http(args.host, args.port)
    else:
        serve_stdio()


if __name__ == "__main__":
    main()
