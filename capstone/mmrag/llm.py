"""OpenAI Responses API 호출 (답변·보고서 생성용, 선택 기능).

검색은 전부 로컬에서 한다. 외부로 나가는 데이터는 이 모듈이 보내는 프롬프트(검색된 청크 원문과
상위 이미지)뿐이다. SDK 없이 urllib 로 호출한다(rag-sim 과 같은 방식).
"""
import base64
import io
import json
import time
import urllib.error
import urllib.request

from PIL import Image

from . import config

BASE = "https://api.openai.com/v1"
TIMEOUT = 120
_STATE = {"temperature_ok": True, "vision_ok": True}


class LLMError(Exception):
    pass


def available():
    return bool(config.api_key())


def _explain(code, raw):
    try:
        msg = json.loads(raw)["error"]["message"]
    except Exception:                              # noqa: BLE001
        msg = raw[:160]
    if code == 401:
        return "API 키가 유효하지 않습니다. .env 의 OPENAI_API_KEY 를 확인하세요."
    if code == 403:
        return "이 키로는 호출할 수 없습니다. 프로젝트와 허용 모델을 확인하세요."
    if code == 429:
        if "quota" in msg.lower() or "billing" in msg.lower():
            return "API 사용 한도(잔액)가 소진되었습니다."
        return "호출 한도에 걸렸습니다. 1~2분 뒤 다시 시도하세요."
    if code >= 500:
        return f"OpenAI 서버의 일시적인 오류입니다({code})."
    return f"요청이 거절되었습니다({code}) — {msg}"


def _post(path, payload, retries=2):
    key = config.api_key()
    if not key:
        raise LLMError("OPENAI_API_KEY 가 없습니다. 검색 결과만 표시합니다.")
    body = json.dumps(payload).encode("utf-8")
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(f"{BASE}/{path}", data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Bearer {key}")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = LLMError(_explain(e.code, e.read().decode("utf-8", "replace")))
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise last
        except (urllib.error.URLError, OSError) as e:
            last = LLMError(f"네트워크 실패 — {getattr(e, 'reason', None) or e.__class__.__name__}")
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise last
    raise last


def image_data_url(path, max_side=768):
    """이미지를 축소해 data URL 로 만든다(전송량 절약)."""
    img = Image.open(path).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def generate(prompt, images=(), max_tokens=None, json_mode=False):
    """prompt + (선택) 이미지 → 텍스트. 모델이 이미지 입력을 거부하면 텍스트만 보내 다시 시도한다."""
    def payload(with_images):
        content = [{"type": "input_text", "text": prompt}]
        if with_images:
            content += [{"type": "input_image", "image_url": image_data_url(p)} for p in images]
        p = {"model": config.GEN_MODEL,
             "input": [{"role": "user", "content": content}],
             "max_output_tokens": max_tokens or config.GEN_MAX_TOKENS,
             "reasoning": {"effort": "none"}, "store": False}
        if _STATE["temperature_ok"]:
            p["temperature"] = 0.2
        if json_mode:
            p["text"] = {"format": {"type": "json_object"}}
        return p

    use_images = bool(images) and _STATE["vision_ok"]
    for _ in range(3):
        try:
            res = _post("responses", payload(use_images))
            break
        except LLMError as exc:
            msg = str(exc)
            if "temperature" in msg and _STATE["temperature_ok"]:
                _STATE["temperature_ok"] = False
            elif use_images and ("image" in msg.lower() or "vision" in msg.lower()):
                _STATE["vision_ok"] = use_images = False
            else:
                raise
    else:
        raise LLMError("생성 요청이 반복해서 거절되었습니다.")

    texts = [part["text"] for item in res.get("output") or [] if item.get("type") == "message"
             for part in item.get("content") or []
             if part.get("type") == "output_text" and part.get("text")]
    text = "".join(texts).strip()
    if not text:
        reason = (res.get("incomplete_details") or {}).get("reason") or res.get("status", "이유 불명")
        raise LLMError(f"답변이 비어 있습니다 ({reason}).")
    return {"text": text, "used_images": use_images, "model": config.GEN_MODEL}
