"""검색 결과 → 구조화된 보고서(JSON) → (선택) PowerPoint.

LLM 키가 있으면 근거를 바탕으로 보고서 문장을 생성하고, 없으면 핵심 문장을 뽑아 추출형 보고서를 만든다.
두 경우 모두 같은 구조를 쓰므로 화면 미리보기와 PPT 생성 코드는 하나다.
"""
import datetime as dt
import json
import re
from collections import defaultdict

from . import answer, config, llm, store

REPORT_PROMPT = """아래 [근거]만 사용해 [주제]에 대한 기술 보고서를 한국어로 작성하세요.
반드시 아래 JSON 하나만 출력합니다(설명·코드블록 없이).

{{
  "title": "보고서 제목 (25자 이내)",
  "subtitle": "한 줄 부제",
  "summary": ["핵심 요약 3~4개, 각 60자 이내, 끝에 [T1] 같은 근거 번호"],
  "sections": [
    {{"heading": "소제목 (20자 이내)",
      "bullets": ["구체적 내용 2~4개, 각 80자 이내, 끝에 근거 번호"],
      "image": "이 절에 어울리는 그림 번호(I1 등) 또는 null"}}
  ],
  "conclusion": ["결론·시사점 2~3개"],
  "next_steps": ["추가로 확인할 점 1~3개"]
}}

규칙: sections 는 2~4개. 근거에 없는 수치는 쓰지 말 것. 근거 번호는 T(텍스트), I(그림)만 사용.
그림 I 번호는 첨부 이미지 순서와 같습니다.

[주제]
{query}

[근거]
{evidence}
"""


def _parse_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise llm.LLMError("보고서 JSON 을 해석하지 못했습니다.")
    return json.loads(m.group(0))


def _extractive(result):
    """LLM 없이 만드는 보고서: 문서별로 핵심 문장을 모은다."""
    by_doc = defaultdict(list)
    for h in result["text"]:
        by_doc[h["document"]].append(h)
    img_by_doc = {}
    for h in result["images"]:
        img_by_doc.setdefault(h["document"], h["ref"])
    summary = [f"{h['key_sentences'][0]['text'][:110]} [{h['ref']}]"
               for h in result["text"][:3] if h["key_sentences"]]
    sections = []
    for doc, hits in list(by_doc.items())[:4]:
        bullets = [f"{k['text'][:150]} [{h['ref']}]" for h in hits for k in h["key_sentences"][:1]]
        sections.append({"heading": re.sub(r"\.pdf$", "", doc)[:40], "bullets": bullets[:4],
                         "image": img_by_doc.get(doc)})
    return {"title": result["query"][:40], "subtitle": "검색 결과 기반 추출형 요약",
            "summary": summary, "sections": sections,
            "conclusion": ["AI 생성 없이 검색된 핵심 문장으로 구성한 보고서입니다."],
            "next_steps": ["OPENAI_API_KEY 를 설정하면 서술형 보고서를 생성합니다."]}


def build(result):
    """보고서 dict 를 만든다. 근거 목록(evidence)과 생성 방식(mode)을 함께 담는다."""
    mode, error = "extractive", None
    if llm.available():
        try:
            out = llm.generate(REPORT_PROMPT.format(query=result["query"],
                                                    evidence=answer.evidence_block(result)),
                               images=answer.image_paths(result),
                               max_tokens=config.REPORT_MAX_TOKENS, json_mode=True)
            rep = _parse_json(out["text"])
            mode = "llm"
        except (llm.LLMError, json.JSONDecodeError) as exc:
            rep, error = _extractive(result), str(exc)
    else:
        rep = _extractive(result)

    refs = {h["ref"] for h in result["images"]}
    for s in rep.get("sections", []):
        if s.get("image") not in refs:
            s["image"] = None
    rep.update({
        "query": result["query"], "mode": mode, "error": error,
        "created": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "evidence": {
            "text": [{"ref": h["ref"], "document": h["document"], "page": h["page"],
                      "quote": (h["key_sentences"][0]["text"] if h["key_sentences"]
                                else h["text"][:200])} for h in result["text"]],
            "images": [{"ref": h["ref"], "id": h["id"], "document": h["document"],
                        "page": h["page"], "caption": h["caption"] or h["context"]}
                       for h in result["images"]],
        },
    })
    return rep


# ── PowerPoint ──────────────────────────────────────────────────────────
def to_pptx(rep, path):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Emu, Inches, Pt
    from PIL import Image

    INK, MUTED, ACCENT, SOFT = (RGBColor(0x1F, 0x23, 0x28), RGBColor(0x5B, 0x63, 0x6E),
                                RGBColor(0x0F, 0x76, 0x6E), RGBColor(0xF1, 0xF5, 0xF4))
    FONT = "Malgun Gothic"
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    W, H = prs.slide_width, prs.slide_height
    blank = prs.slide_layouts[6]
    img_paths = {r["id"]: r["image_path"]
                 for r in store.get(store.images(), ids=[i["id"] for i in rep["evidence"]["images"]])
                 } if rep["evidence"]["images"] else {}
    ref_to_img = {i["ref"]: i for i in rep["evidence"]["images"]}

    def text(slide, x, y, w, h, s, size=16, color=INK, bold=False, align=None):
        box = slide.shapes.add_textbox(x, y, w, h)
        tf = box.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = s
        if align:
            p.alignment = align
        for r in p.runs:
            r.font.size, r.font.bold, r.font.name = Pt(size), bold, FONT
            r.font.color.rgb = color
        return tf

    def bullets(slide, x, y, w, h, items, size=17):
        tf = slide.shapes.add_textbox(x, y, w, h).text_frame
        tf.word_wrap = True
        for n, item in enumerate(items):
            p = tf.paragraphs[0] if n == 0 else tf.add_paragraph()
            body, refs = _split_refs(item)
            r = p.add_run()
            r.text = "•  " + body
            r.font.size, r.font.name, r.font.color.rgb = Pt(size), FONT, INK
            if refs:
                r2 = p.add_run()
                r2.text = "  " + refs
                r2.font.size, r2.font.name, r2.font.color.rgb = Pt(size - 5), FONT, ACCENT
            p.space_after = Pt(10)

    def header(slide, title, kicker=""):
        bar = slide.shapes.add_shape(1, 0, 0, W, Inches(0.12))
        bar.fill.solid()
        bar.fill.fore_color.rgb = ACCENT
        bar.line.fill.background()
        if kicker:
            text(slide, Inches(0.6), Inches(0.35), Inches(12), Inches(0.4), kicker, 12, ACCENT, True)
        text(slide, Inches(0.6), Inches(0.65), Inches(12), Inches(0.8), title, 28, INK, True)

    def picture(slide, ref, x, y, w, h):
        info = ref_to_img.get(ref)
        p = img_paths.get(info["id"]) if info else None
        if not p:
            return
        iw, ih = Image.open(p).size
        scale = min(w / iw, (h - Inches(0.5)) / ih)
        pw, ph = int(iw * scale), int(ih * scale)
        slide.shapes.add_picture(p, x + (w - pw) // 2, y, Emu(pw), Emu(ph))
        text(slide, x, y + ph + Inches(0.08), w, Inches(0.4),
             f"[{ref}] {info['caption'][:70]} — {info['document'][:30]} p.{info['page']}",
             10, MUTED, align=PP_ALIGN.CENTER)

    # 1. 표지
    s = prs.slides.add_slide(blank)
    bg = s.shapes.add_shape(1, 0, 0, W, H)
    bg.fill.solid()
    bg.fill.fore_color.rgb = SOFT
    bg.line.fill.background()
    text(s, Inches(0.9), Inches(2.3), Inches(11.5), Inches(1.2), rep.get("title", ""), 40, INK, True)
    text(s, Inches(0.9), Inches(3.5), Inches(11.5), Inches(0.8), rep.get("subtitle", ""), 20, MUTED)
    text(s, Inches(0.9), Inches(5.6), Inches(11.5), Inches(0.5),
         f"질의: {rep['query']}   ·   {rep['created']}   ·   "
         f"근거 텍스트 {len(rep['evidence']['text'])}건 · 그림 {len(rep['evidence']['images'])}건",
         13, ACCENT)

    # 2. 요약
    s = prs.slides.add_slide(blank)
    header(s, "핵심 요약", "EXECUTIVE SUMMARY")
    first_img = next((sec["image"] for sec in rep.get("sections", []) if sec.get("image")),
                     rep["evidence"]["images"][0]["ref"] if rep["evidence"]["images"] else None)
    if first_img:
        bullets(s, Inches(0.6), Inches(1.7), Inches(7.2), Inches(5.3), rep.get("summary", []))
        picture(s, first_img, Inches(8.2), Inches(1.8), Inches(4.6), Inches(4.8))
    else:
        bullets(s, Inches(0.6), Inches(1.7), Inches(12), Inches(5.3), rep.get("summary", []), 19)

    # 3. 본문
    for n, sec in enumerate(rep.get("sections", []), start=1):
        s = prs.slides.add_slide(blank)
        header(s, sec.get("heading", ""), f"SECTION {n:02d}")
        if sec.get("image"):
            bullets(s, Inches(0.6), Inches(1.7), Inches(6.8), Inches(5.3), sec.get("bullets", []))
            picture(s, sec["image"], Inches(7.7), Inches(1.8), Inches(5.1), Inches(5.0))
        else:
            bullets(s, Inches(0.6), Inches(1.7), Inches(12), Inches(5.3), sec.get("bullets", []), 19)

    # 4. 그림 근거 모음 (최대 4장)
    imgs = rep["evidence"]["images"][:4]
    if imgs:
        s = prs.slides.add_slide(blank)
        header(s, "그림 근거", "VISUAL EVIDENCE")
        cw = Inches(12.2) // len(imgs)
        for j, im in enumerate(imgs):
            picture(s, im["ref"], Inches(0.6) + cw * j, Inches(1.9), cw - Inches(0.2), Inches(4.6))

    # 5. 결론
    s = prs.slides.add_slide(blank)
    header(s, "결론 및 다음 단계", "CONCLUSION")
    text(s, Inches(0.6), Inches(1.6), Inches(6), Inches(0.5), "결론", 16, ACCENT, True)
    bullets(s, Inches(0.6), Inches(2.1), Inches(6), Inches(4.8), rep.get("conclusion", []))
    text(s, Inches(6.9), Inches(1.6), Inches(6), Inches(0.5), "추가 확인", 16, ACCENT, True)
    bullets(s, Inches(6.9), Inches(2.1), Inches(5.9), Inches(4.8), rep.get("next_steps", []))

    # 6. 출처
    s = prs.slides.add_slide(blank)
    header(s, "출처", "REFERENCES")
    rows = [(e["ref"], f"{e['document']} p.{e['page']}", e["quote"][:110])
            for e in rep["evidence"]["text"]]
    rows += [(e["ref"], f"{e['document']} p.{e['page']}", "그림: " + (e["caption"] or "")[:100])
             for e in rep["evidence"]["images"]]
    rows = rows[:12]
    tbl = s.shapes.add_table(len(rows) + 1, 3, Inches(0.6), Inches(1.6), Inches(12.1),
                             Inches(0.4) * (len(rows) + 1)).table
    tbl.columns[0].width, tbl.columns[1].width = Inches(0.8), Inches(3.8)
    tbl.columns[2].width = Inches(7.5)
    for c, head in enumerate(("근거", "문서 · 페이지", "인용")):
        tbl.cell(0, c).text = head
    for r, row in enumerate(rows, start=1):
        for c, val in enumerate(row):
            tbl.cell(r, c).text = val
    for r in range(len(rows) + 1):
        for c in range(3):
            for p in tbl.cell(r, c).text_frame.paragraphs:
                for run in p.runs:
                    run.font.size, run.font.name = Pt(10 if r else 11), FONT
    footer = "AI 생성(" + config.GEN_MODEL + ")" if rep["mode"] == "llm" else "추출형(AI 생성 없음)"
    text(s, Inches(0.6), Inches(7.0), Inches(12), Inches(0.3),
         f"검색: EmbeddingGemma 2 로컬 하이브리드 검색 · 작성: {footer}", 10, MUTED)

    prs.save(path)
    return path


def _split_refs(item):
    m = re.search(r"((?:\s*\[[TI\d,\s]+\])+)\s*$", item)
    return (item[:m.start()].rstrip(), m.group(1).strip()) if m else (item, "")
