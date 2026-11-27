"""근거 위치를 표시한 PDF 페이지 이미지를 만든다."""
import re

import pymupdf

from . import store


def _find(page, sentence):
    """정리된 문장은 원문 줄바꿈·하이픈과 다를 수 있어, 앞부분부터 점점 짧게 잘라 찾는다."""
    words = sentence.split()
    for n in (12, 8, 5):
        if len(words) < 3:
            break
        rects = page.search_for(" ".join(words[:n]))
        if rects:
            # 문장 끝부분도 찾아 한 줄 이상 이어지는 영역을 모두 칠한다
            tail = page.search_for(" ".join(words[-min(n, len(words)):]))
            return _span(page, rects[0], tail[0] if tail else rects[0])
    return []


def _span(page, start, end):
    """start 줄부터 end 줄까지 같은 단(column)에 있는 줄 영역."""
    if end.y0 < start.y0:
        return [start]
    out = []
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            r = pymupdf.Rect(line["bbox"])
            if r.y0 >= start.y0 - 1 and r.y1 <= end.y1 + 1 and r.x1 > start.x0 - 40 and \
                    r.x0 < max(start.x1, end.x1) + 40:
                out.append(r)
    return out or [start, end]


def render(item_id, keys=None, dpi=110):
    """chunk id('doc#t3') 또는 image id('doc#i2') → (png bytes, 페이지 번호).
    keys: 노랗게 강조할 문장 번호(sent_index) 목록."""
    if "#i" in item_id:
        rows = store.get(store.images(), ids=[item_id])
    else:
        rows = store.get(store.chunks(), ids=[item_id])
    if not rows:
        raise KeyError(item_id)
    row = rows[0]
    if row["kind"] != "pdf":
        raise ValueError("PDF 가 아닌 자료는 페이지 미리보기가 없습니다.")

    doc = pymupdf.open(row["source"])
    page = doc[row["page"] - 1]
    if "#i" in item_id:
        if row.get("bbox"):
            rect = pymupdf.Rect([float(v) for v in row["bbox"].split(",")])
            annot = page.add_rect_annot(rect + (-4, -4, 4, 4))
            annot.set_colors(stroke=(0.06, 0.46, 0.43))
            annot.set_border(width=3)
            annot.update()
    else:
        # 청크 전체는 연한 청록, 질의와 가장 가까운 핵심 문장은 노랑
        keys = set(keys or ())
        for s in store.get(store.sentences(), where={"chunk_id": item_id}):
            color = (1, 0.88, 0.3) if s["sent_index"] in keys else (0.8, 0.94, 0.92)
            for r in _find(page, re.sub(r"\s+", " ", s["text"])):
                annot = page.add_highlight_annot(r)
                annot.set_colors(stroke=color)
                annot.update()
    png = page.get_pixmap(dpi=dpi, annots=True).tobytes("png")
    n = row["page"]
    doc.close()
    return png, n
