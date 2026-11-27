"""EmbeddingGemma 2 로드 테스트 (CPU / float32 / 오디오 인코더 제외)."""
import time
from collections import Counter

import torch
from sentence_transformers import SentenceTransformer

MODEL_PATH = r"C:\models\embeddinggemma-2"

t0 = time.perf_counter()
model = SentenceTransformer(
    MODEL_PATH,
    device="cpu",
    model_kwargs={"torch_dtype": torch.float32},  # float16 사용 금지 (NaN 발생)
    config_kwargs={"audio_config": None},         # 오디오 인코더 로드 안 함
)
load_sec = time.perf_counter() - t0

params = list(model.parameters())
n_params = sum(p.numel() for p in params)
dtypes = Counter(str(p.dtype) for p in params)
devices = Counter(str(p.device) for p in params)
dim = model.get_embedding_dimension()

# 오디오 인코더가 실제로 빠졌는지 확인
audio_params = sum(p.numel() for n, p in model.named_parameters() if "audio" in n.lower())
vision_params = sum(p.numel() for n, p in model.named_parameters() if "vision" in n.lower())

print("=" * 60)
print(f"모델 경로        : {MODEL_PATH}")
print(f"로드 시간        : {load_sec:.2f} 초")
print(f"파라미터 수      : {n_params:,} ({n_params / 1e6:.1f}M)")
print(f"  - vision 파라미터: {vision_params:,}")
print(f"  - audio 파라미터 : {audio_params:,}  (0 이면 오디오 인코더 제외됨)")
print(f"임베딩 차원      : {dim}")
print(f"가중치 dtype     : {dict(dtypes)}")
print(f"가중치 device    : {dict(devices)}")
print("=" * 60)

# 간단한 동작 확인: 질의/문서 임베딩 + 유사도
query = "솔더 다이 어태치에서 보이드를 줄이는 방법"
docs = [
    "Low-voiding solder die attach for power die while minimizing die tilt.",
    "오늘 서울의 날씨는 맑고 기온은 15도입니다.",
]
t1 = time.perf_counter()
q = model.encode(query, prompt_name="SearchQuery", convert_to_tensor=True)
d = model.encode(docs, prompt_name="Document", convert_to_tensor=True)
enc_sec = time.perf_counter() - t1
sims = model.similarity(q, d)[0]

print(f"인코딩 시간      : {enc_sec:.2f} 초 (질의 1 + 문서 {len(docs)})")
print(f"임베딩 dtype     : {q.dtype}, shape={tuple(q.shape)}, NaN 포함={bool(torch.isnan(d).any() or torch.isnan(q).any())}")
for doc, s in zip(docs, sims.tolist()):
    print(f"  sim={s:.4f}  {doc}")
