"""PDF 파싱: 페이지별 텍스트 블록과 임베딩할 이미지(+캡션)를 뽑는다."""
import hashlib
import io
import re
from collections import Counter
from pathlib import Path

import pymupdf
from PIL import Image

from . import config

_CAPTION = re.compile(r"^\s*(fig(ure)?\.?|그림|table|표)\s*\d+", re.IGNORECASE)


def _clean(text):
    """줄 끝 하이픈 연결을 되살리고 공백을 정리한다."""
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    return re.sub(r"[ \t ]+", " ", text).strip()


def _blocks(page):
    """텍스트 블록 (bbox, text) 목록. 읽기 순서(위→아래, 왼→오른)로 정렬."""
    out = []
    for x0, y0, x1, y1, text, _no, btype in page.get_text("blocks", sort=True):
        if btype != 0:            # 0=텍스트, 1=이미지
            continue
        text = _clean(text)
        if len(text) >= config.MIN_BLOCK_CHARS:
            out.append((pymupdf.Rect(x0, y0, x1, y1), text))
    return out


def _caption_lines(page):
    """'Fig. n: ...' 로 시작하는 줄 (bbox, text) 목록. 블록은 본문과 합쳐지는 일이 많아 줄 단위로 본다."""
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"]).strip()
            if _CAPTION.match(text):
                out.append((pymupdf.Rect(line["bbox"]), re.sub(r"\s+", " ", text)))
    return out


def _caption_for(rect, captions):
    """이미지 아래쪽 CAPTION_MAX_GAP 안에서 가로로 겹치는 가장 가까운 캡션 줄.
    여러 장으로 된 그림(격자 패널)은 같은 캡션을 공유한다."""
    cands = [(line.y0 - rect.y1, text) for line, text in captions
             if -10 <= line.y0 - rect.y1 <= config.CAPTION_MAX_GAP
             and line.x1 > rect.x0 and line.x0 < rect.x1]
    return min(cands)[1] if cands else ""


def _load_image(doc, xref):
    """xref 이미지를 RGB PIL 로 연다. PIL 이 못 여는 형식(JBIG2 등)은 Pixmap 으로 변환."""
    try:
        raw = doc.extract_image(xref)
        return Image.open(io.BytesIO(raw["image"])).convert("RGB")
    except Exception:
        pix = pymupdf.Pixmap(doc, xref)
        if pix.n - pix.alpha >= 4 or pix.alpha:      # CMYK / 알파 → RGB
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        return Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")


def _repeated(doc):
    """여러 페이지에 똑같이 나오는 블록(머리글·꼬리글·학회명). 3쪽 이상 또는 절반 이상에서 반복."""
    count = Counter()
    for page in doc:
        count.update({re.sub(r"\d+", "#", t) for _, t in _blocks(page)})
    need = max(3, len(doc) // 2) if len(doc) >= 3 else 99
    return {t for t, c in count.items() if c >= need}


def parse_pdf(path):
    """PDF 하나를 파싱한다.

    반환: {"document": 파일명, "source": 경로, "kind": "pdf",
           "pages": [{"page": n, "blocks": [텍스트...]}],
           "images": [{"page", "path", "width", "height", "caption", "context", "bbox"}]}
    """
    path = Path(path)
    name = path.name
    stem = re.sub(r"[^\w.-]+", "_", path.stem)[:40]
    config.IMAGE_DIR.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(path)
    noise = _repeated(doc)
    pages, images, seen = [], [], set()
    for pno, page in enumerate(doc, start=1):
        blocks = [(r, t) for r, t in _blocks(page) if re.sub(r"\d+", "#", t) not in noise]
        pages.append({"page": pno, "blocks": [t for _, t in blocks]})
        captions = _caption_lines(page)
        # 캡션이 없는 그림(슬라이드 등)을 위한 페이지 문맥: 첫 블록(보통 제목)
        context = blocks[0][1][:config.CONTEXT_CHARS] if blocks else ""

        for idx, info in enumerate(page.get_images(full=True)):
            xref, w, h = info[0], info[2], info[3]
            if min(w, h) < config.MIN_IMAGE_SIDE:
                continue
            img = _load_image(doc, xref)
            digest = hashlib.sha1(img.tobytes()).hexdigest()
            if digest in seen:                      # 같은 그림이 여러 번 들어간 경우
                continue
            seen.add(digest)
            rects = page.get_image_rects(xref)
            caption = _caption_for(rects[0], captions) if rects else ""
            out = config.IMAGE_DIR / f"{stem}_p{pno}_{idx}.png"
            img.save(out)
            bbox = [round(v, 1) for v in rects[0]] if rects else []
            images.append({"page": pno, "path": str(out), "width": img.width,
                           "height": img.height, "caption": caption, "context": context,
                           "bbox": bbox})
    doc.close()
    return {"document": name, "source": str(path), "kind": "pdf",
            "pages": pages, "images": images}


IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}


def parse_image(path, caption=""):
    """단독 이미지 파일. 텍스트 청크는 없고 이미지 1장이 Image DB 에 들어간다."""
    path = Path(path)
    config.IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    img = Image.open(path).convert("RGB")
    out = config.IMAGE_DIR / f"{re.sub(r'[^\w.-]+', '_', path.stem)[:40]}_img.png"
    img.save(out)
    context = caption or path.stem.replace("_", " ")
    return {"document": path.name, "source": str(path), "kind": "image", "pages": [],
            "images": [{"page": 1, "path": str(out), "width": img.width, "height": img.height,
                        "caption": caption, "context": context, "bbox": []}]}


def parse_any(path, caption=""):
    return parse_image(path, caption) if Path(path).suffix.lower() in IMAGE_EXT else parse_pdf(path)
