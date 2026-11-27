# -*- coding: utf-8 -*-
"""rag-lab 설정값. 화면에서 선택하는 값(청킹 전략·크기, K)을 제외한 설정은 여기에 모아 둔다."""

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ── 경로 ────────────────────────────────────────────────────────────
DATA_DIR = os.path.join(ROOT, "data")          # 업로드한 PDF
STORE_DIR = os.path.join(ROOT, "chroma_db")    # 벡터 저장소
STATIC_DIR = os.path.join(ROOT, "static")

# ── 서버 ────────────────────────────────────────────────────────────
HOST = "127.0.0.1"
PORT = 8765

# ── 모델 ────────────────────────────────────────────────────────────
# 질문과 문서를 같은 모델로 임베딩한다. 차원은 dimensions로 줄일 수 있다(기본 1536).
EMBED_MODEL = "text-embedding-3-small"
EMBED_DIM = 1536
EMBED_BATCH = 100

# 답변을 생성하는 모델. 검색으로 꺼낸 청크를 근거로 문장을 만든다.
GEN_MODEL = "gpt-5.6-luna"
GEN_MAX_TOKENS = 1024

# 리랭킹 모델. OpenAI Decisions API가 지원하는 유일한 모델이다.
RERANK_MODEL = "gpt-6-luna"

# 두 번째 리랭커: TypeSafe AI의 System One 모델 Jev (typesafe-sdk, TYPESAFE_API_KEY 필요).
JEV_MODEL = "jev-latest"
JEV_TIMEOUT = 30.0

RERANKERS = {
    "decisions": "OpenAI Decisions",
    "jev": "TypeSafe Jev",
}

COLLECTION = "rag_lab"

# ── 청킹 ────────────────────────────────────────────────────────────
CHUNK_SIZE_DEFAULT = 500
CHUNK_SIZE_MIN = 100
CHUNK_SIZE_MAX = 2000

STRATEGIES = {
    "fixed": "고정 길이",
    "structure": "구조 경계",
    "paragraph": "문단",
    "semantic": "의미 기반",
}

# 의미 기반 청킹: 인접 문장 유사도가 하위 이 백분위 이하인 곳에서 자른다.
SEMANTIC_CUT_PERCENTILE = 20

# ── 검색 ────────────────────────────────────────────────────────────
TOP_K_DEFAULT = 5
TOP_K_MAX = 20

# 리랭킹 후보 수. 벡터 검색으로 이만큼 꺼낸 뒤 다시 정렬해 상위 K개를 쓴다.
RERANK_CANDIDATES = (15, 20, 25, 30)
RERANK_CANDIDATES_DEFAULT = 20


def _env(name):
    """환경변수 또는 .env에서 값을 읽는다."""
    key = os.environ.get(name, "").strip()
    if key:
        return key
    path = os.path.join(ROOT, ".env")
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                if k.strip() == name:
                    return v.strip().strip("'\"")
    return ""


def api_key():
    """OpenAI API 키."""
    return _env("OPENAI_API_KEY")


def typesafe_key():
    """TypeSafe AI API 키 (Jev 리랭커용, 선택)."""
    return _env("TYPESAFE_API_KEY")
