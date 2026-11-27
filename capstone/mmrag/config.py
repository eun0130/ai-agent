"""멀티모달 RAG 설정값 모음."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# ── 임베딩 모델 (CPU / float32 / 오디오 인코더 제외는 embedder.py 에서 적용) ──────────
MODEL_PATH = r"C:\models\embeddinggemma-2"
QUERY_PROMPT = "SearchQuery"      # 질의: "task: search result | query: "
DOC_PROMPT = "Document"           # 문서: "title: none | text: "
TEXT_BATCH = 16
IMAGE_BATCH = 2                   # CPU 에서 이미지 1장 ≈ 14초
# 이미지 벡터 방식: "interleaved" = 캡션·페이지 제목 텍스트와 이미지를 한 입력으로 임베딩
#                  "visual"      = 이미지만 임베딩
IMAGE_EMBED_MODE = "interleaved"

# ── 경로 ─────────────────────────────────────────────────────────────────
PDF_DIR = ROOT                    # ingest.py 기본 입력: 프로젝트 루트의 *.pdf
UPLOAD_DIR = ROOT / "data" / "uploads"
IMAGE_DIR = ROOT / "data" / "images"
REPORT_DIR = ROOT / "data" / "reports"
STATIC_DIR = ROOT / "static"
# 두 개의 독립 DB
TEXT_DB_DIR = ROOT / "chroma_db" / "text"      # chunks(청크) + sentences(문장 단위 인덱스)
IMAGE_DB_DIR = ROOT / "chroma_db" / "image"    # images(이미지 벡터) + captions(캡션 벡터)

# ── 서버 ─────────────────────────────────────────────────────────────────
HOST = "127.0.0.1"
PORT = 8790

# ── 텍스트 청킹 ──────────────────────────────────────────────────────────
CHUNK_CHARS = 1000                # 청크 최대 글자 수
OVERLAP_CHARS = 200               # 앞 청크 끝 블록을 이 길이 이하면 다음 청크에 이어 붙임
MIN_BLOCK_CHARS = 3               # 페이지 번호 같은 조각 제거
MIN_SENTENCE_CHARS = 25           # 문장 인덱스에 넣을 최소 길이(짧은 조각은 앞 문장에 붙임)

# ── 이미지 추출 ──────────────────────────────────────────────────────────
MIN_IMAGE_SIDE = 100              # 짧은 변이 이보다 작으면 아이콘으로 보고 제외
CAPTION_MAX_GAP = 200             # 이미지 아래 이 거리(pt) 안의 'Fig. n' 줄을 캡션으로 봄
CONTEXT_CHARS = 120               # 이미지 메타데이터에 붙일 페이지 첫 블록(제목) 길이

# ── 검색 ─────────────────────────────────────────────────────────────────
TOP_K_TEXT = 5
TOP_K_IMAGE = 4
CANDIDATES = 20                   # 각 신호에서 꺼낼 후보 수
SENTENCE_CANDIDATES = 40
RRF_K = 60                        # Reciprocal Rank Fusion 상수
# 텍스트 신호 가중치: 청크 벡터 / 최고 문장 벡터 / BM25 키워드
W_TEXT = {"dense": 1.0, "sentence": 1.0, "bm25": 0.6}
# 이미지 신호 가중치: 이미지 벡터 / 캡션 벡터 / 상위 텍스트와 같은 페이지
W_IMAGE = {"visual": 1.0, "caption": 0.8, "page": 0.6}
PAGE_LINK_TOP = 5                 # 페이지 연결에 쓰는 상위 텍스트 결과 수
MMR_LAMBDA = 0.7                  # 이미지 다양성(1=관련성만, 0=다양성만)

# ── 생성 (OpenAI, 선택) ─────────────────────────────────────────────────
GEN_MODEL = "gpt-5.6-luna"
GEN_MAX_TOKENS = 1200
REPORT_MAX_TOKENS = 3000
LLM_IMAGES = 3                    # 답변 생성 시 함께 보낼 상위 이미지 수


def _env(name):
    """환경변수 또는 .env 에서 값을 읽는다."""
    val = os.environ.get(name, "").strip()
    if val:
        return val
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                if k.strip() == name:
                    return v.strip().strip("'\"")
    return ""


def api_key():
    return _env("OPENAI_API_KEY")
