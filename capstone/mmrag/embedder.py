"""EmbeddingGemma 2 임베딩. 텍스트·이미지가 같은 768차원 공간에 놓인다."""
import hashlib
import os
import sys
import threading
from pathlib import Path

import numpy as np
import torch
from PIL import Image

from . import config

_MODEL = None
_LOCK = threading.Lock()          # 웹 서버에서 검색·적재가 동시에 encode 하지 않도록


def get_model():
    """모델을 한 번만 불러온다. GPU 없는 노트북 기준: CPU, float32, 오디오 인코더 제외."""
    global _MODEL
    with _LOCK:
        if _MODEL is None:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")   # 로컬 폴더만 사용
            from sentence_transformers import SentenceTransformer

            print("[embed] 모델 로드 중...", file=sys.stderr)
            _MODEL = SentenceTransformer(
                config.MODEL_PATH,
                device="cpu",
                model_kwargs={"torch_dtype": torch.float32},  # float16 금지: NaN/깨진 임베딩
                config_kwargs={"audio_config": None},
            )
    return _MODEL


def loaded():
    return _MODEL is not None


def _encode(inputs, progress=False, **kw):
    model = get_model()
    with _LOCK:
        vecs = model.encode(inputs, convert_to_tensor=True, normalize_embeddings=True,
                            show_progress_bar=progress, **kw)
    if torch.isnan(vecs).any():
        raise RuntimeError("임베딩에 NaN 이 있습니다. dtype 이 float32 인지 확인하세요.")
    return vecs.cpu().numpy().astype(np.float32)


def embed_documents(texts, progress=False):
    """문서 쪽 텍스트(청크·문장·캡션) 임베딩."""
    if not texts:
        return np.zeros((0, 768), np.float32)
    return _encode(texts, progress, prompt_name=config.DOC_PROMPT, batch_size=config.TEXT_BATCH)


def embed_query(text):
    """검색 질의 임베딩 (1개)."""
    return _encode([text], prompt_name=config.QUERY_PROMPT)[0]


def image_input(path, text="", mode=None):
    """이미지 입력 dict. interleaved 이고 text 가 있으면 텍스트와 이미지를 한 입력으로 묶는다."""
    img = Image.open(path).convert("RGB")
    if text and (mode or config.IMAGE_EMBED_MODE) == "interleaved":
        return {"text": f"{text} <|image|>", "image": img}
    return {"image": img}


CACHE_PATH = config.ROOT / "data" / "cache" / "image_vectors.npz"
_CACHE = None


def cache_key(path, text, mode=None):
    """이미지 내용 + 함께 넣은 텍스트 + 방식 → 키. 파일명이 바뀌어도 같은 그림이면 재사용."""
    mode = mode or config.IMAGE_EMBED_MODE
    digest = hashlib.sha1(Path(path).read_bytes()).hexdigest()
    return hashlib.sha1(f"{digest}|{text if mode == 'interleaved' else ''}|{mode}".encode()).hexdigest()


def _cache():
    global _CACHE
    if _CACHE is None:
        _CACHE = dict(np.load(CACHE_PATH)) if CACHE_PATH.is_file() else {}
    return _CACHE


def save_cache():
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.savez(CACHE_PATH, **_cache())


def embed_images(items, progress=False, on_step=None, mode=None):
    """items: [(path, text)] → 벡터. 캐시에 있는 그림은 다시 계산하지 않는다(CPU 에서 장당 ≈14초).
    on_step(done, total) 으로 진행률을 알린다."""
    mode = mode or config.IMAGE_EMBED_MODE
    cache = _cache()
    keys = [cache_key(p, t, mode) for p, t in items]
    todo = [i for i, k in enumerate(keys) if k not in cache]
    done = len(items) - len(todo)
    if on_step:
        on_step(done, len(items))
    for s in range(0, len(todo), config.IMAGE_BATCH):
        idx = todo[s:s + config.IMAGE_BATCH]
        batch = [image_input(*items[i], mode=mode) for i in idx]
        for i, v in zip(idx, _encode(batch, progress, batch_size=config.IMAGE_BATCH)):
            cache[keys[i]] = v
        done += len(idx)
        if on_step:
            on_step(done, len(items))
    if todo:
        save_cache()
    return np.stack([cache[k] for k in keys]) if keys else np.zeros((0, 768), np.float32)
