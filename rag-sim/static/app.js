"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const el = (t, c, txt) => {
  const n = document.createElement(t);
  if (c) n.className = c;
  if (txt !== undefined) n.textContent = txt;
  return n;
};
const nf = (n) => (n ?? 0).toLocaleString("ko-KR");

let PAGE = 1, NPAGES = 1, DOCUMENT_REVISION = 0, PAGE_REQUEST = 0;
let DOCUMENT_READY = Promise.resolve();
let SELECTED_DOCUMENT = null, STORED_OFFSET = 0, STORE_REQUEST = 0;
let STRATEGY_LABELS = {};
const HAVE = { doc: false, chunks: 0, store: 0 };

// 청크 카드를 한 번에 모두 그리면 브라우저가 느려진다. 문서가 크면 천 개가 넘는다.
// 미리보기는 앞에서부터 이만큼만 그리고, [더 보기]를 누르면 이어서 그린다.
const PREVIEW_STEP = 40;
let ALL_CHUNKS = [], SHOWN = 0;

// ── 탭 ──────────────────────────────────────────────────────────
function show(pane) {
  $$(".pane").forEach((p) => p.classList.toggle("on", p.id === pane));
  $$(".tab").forEach((t) => {
    t.classList.toggle("on", t.dataset.pane === pane);
    t.setAttribute("aria-current", t.dataset.pane === pane ? "step" : "false");
  });
  gate();
}
$$(".tab").forEach((t) => { t.onclick = () => show(t.dataset.pane); });

/** 앞 단계가 끝나지 않았으면 무엇을 먼저 해야 하는지 안내한다. 탭 이동은 막지 않는다. */
function gate() {
  $("#btn-chunk").disabled = !HAVE.doc;
  $("#btn-embed").disabled = !HAVE.chunks;
  $("#p2-need").classList.toggle("hidden", HAVE.doc);
  $("#p3-need").classList.toggle("hidden", HAVE.chunks > 0);
  $("#p4-need").classList.toggle("hidden", HAVE.store > 0);
  $$(".tab").forEach((t) => {
    const done = (t.dataset.pane === "p1" && HAVE.doc)
      || (t.dataset.pane === "p2" && HAVE.chunks > 0)
      || (t.dataset.pane === "p3" && HAVE.store > 0);
    t.classList.toggle("done", !!done);
  });
}

// ── 상단 현황 ───────────────────────────────────────────────────
function setStatus(part) {
  if (part.doc !== undefined) {
    const d = part.doc;
    HAVE.doc = !!(d && d.loaded);
    $("#st-doc").textContent = HAVE.doc
      ? d.name : "—";
    $("#full-document-name").textContent = HAVE.doc ? d.name : "처리 중인 문서가 없습니다.";
    $("#doc-name-toggle").title = HAVE.doc ? d.name + " — 전체 이름 보기" : "처리 중인 문서가 없습니다.";
    $("#doc-name-toggle").disabled = !HAVE.doc;
    $("#st-size").textContent = HAVE.doc
      ? nf(d.n_pages) + "쪽 · " + nf(d.n_chars) + "자" : "—";
  }
  if (part.chunks !== undefined) {
    HAVE.chunks = part.chunks.count || 0;
    $("#st-chunks").textContent = HAVE.chunks
      ? nf(HAVE.chunks) + "개 · " + (part.chunks.label || "") : "—";
  }
  if (part.store !== undefined) {
    const s = part.store;
    HAVE.store = s.total || 0;
    $("#st-store").textContent = nf(HAVE.store);
    $("#st-database").textContent = s.database || "ChromaDB";
    $("#st-model").textContent = s.model ? s.model : "—";
  }
  gate();
}

$("#doc-name-toggle").onclick = () => {
  const button = $("#doc-name-toggle");
  const expanded = button.getAttribute("aria-expanded") !== "true";
  button.setAttribute("aria-expanded", String(expanded));
  $("#full-document-name").classList.toggle("hidden", !expanded);
};

function msg(id, text, kind) {
  const n = $(id);
  n.textContent = text || "";
  n.className = "msg" + (kind ? " " + kind : "");
}

async function api(path, opts) {
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({ error: "응답을 읽지 못했습니다" }));
  if (!res.ok || data.error) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

function cards(target, items) {
  const box = $(target);
  box.innerHTML = "";
  box.classList.remove("hidden");
  items.forEach(([k, v, warn]) => {
    const c = el("div", "card" + (warn ? " warn" : ""));
    c.appendChild(el("span", "k", k));
    c.appendChild(el("span", "v", v));
    box.appendChild(c);
  });
}

// ── ① PDF 업로드 ────────────────────────────────────────────────
function showDoc(d) {
  if (!d.loaded) { clearCurrentDocument(); return; }
  const thin = (d.thin_pages || []).length;
  cards("#doc-summary", [
    ["쪽", nf(d.n_pages)],
    ["뽑아낸 글자", nf(d.n_chars)],
    ["글자가 거의 없는 쪽", nf(thin), thin > 0],
  ]);
  NPAGES = d.n_pages; PAGE = 1;
  $("#doc-view").classList.remove("hidden");
  drawBars(d.pages || []);
  loadPage().catch(e => msg("#upload-msg", e.message, "err"));
  setStatus({ doc: d });
}

function drawBars(pages) {
  const box = $("#page-bars");
  box.innerHTML = "";
  const max = Math.max(1, ...pages.map((p) => p.n_chars));
  pages.forEach((p) => {
    const b = el("i");
    b.style.height = Math.max(3, Math.round((p.n_chars / max) * 42)) + "px";
    if (p.thin) b.classList.add("thin");
    b.title = p.page + "쪽 · " + nf(p.n_chars) + "자";
    b.onclick = () => { PAGE = p.page; loadPage(); };
    box.appendChild(b);
  });
}

async function loadPage() {
  const revision = DOCUMENT_REVISION, request = ++PAGE_REQUEST;
  const d = await api("/api/document?page=" + PAGE);
  if (revision !== DOCUMENT_REVISION || request !== PAGE_REQUEST) return;
  if (!d.loaded) { clearCurrentDocument(); return; }
  PAGE = d.page; NPAGES = d.n_pages;
  $("#page-label").textContent = PAGE + " / " + NPAGES;
  $("#page-chars").textContent = nf(d.n_chars) + "자"
    + (d.thin ? " — 글자가 거의 없습니다. 원본 PDF의 이 쪽을 열어 보세요." : "");
  $("#page-chars").className = "hint" + (d.thin ? " warn-text" : "");
  $("#doc-text").textContent = d.text || "(뽑아낸 글자가 없습니다)";
  const bars = $("#page-bars").children;
  for (let i = 0; i < bars.length; i++) bars[i].classList.toggle("cur", i === PAGE - 1);
}

function clearCurrentDocument() {
  DOCUMENT_REVISION++;
  PAGE = NPAGES = 1;
  ALL_CHUNKS = []; SHOWN = 0;
  ["#doc-summary", "#doc-view", "#chunk-summary", "#full-document-name"].forEach(id => $(id).classList.add("hidden"));
  ["#doc-summary", "#doc-text", "#page-bars", "#chunk-list", "#chunk-summary"].forEach(id => $(id).innerHTML = "");
  $("#page-label").textContent = "—";
  $("#page-chars").textContent = "";
  $("#doc-name-toggle").setAttribute("aria-expanded", "false");
  setStatus({ doc: { loaded: false }, chunks: { count: 0 } });
  msg("#chunk-msg", "");
  hideSemantic();
  msg("#embed-msg", "");
}

$("#file").onchange = () => {
  if (!$("#file").files[0]) return;
  clearCurrentDocument();
  msg("#upload-msg", "파일을 선택했습니다. [업로드 & 파싱]을 눌러 주세요.");
  $("#btn-upload").disabled = true;
  $("#file").disabled = true;
  DOCUMENT_READY = DOCUMENT_READY.catch(() => {}).then(() => api("/api/document/reset", { method: "POST" }));
  DOCUMENT_READY.then(() => {
    $("#btn-upload").disabled = false;
  }).catch(e => {
    msg("#upload-msg", "작업 상태 초기화 실패: " + e.message + " — 파일을 다시 선택하세요.", "err");
  }).finally(() => { $("#file").disabled = false; });
};

$("#btn-upload").onclick = async () => {
  const f = $("#file").files[0];
  if (!f) return msg("#upload-msg", "PDF를 골라 주세요", "err");
  $("#btn-upload").disabled = true;
  $("#file").disabled = true;
  clearCurrentDocument();
  msg("#upload-msg", "파싱 중…");
  const fd = new FormData(); fd.append("file", f);
  try {
    await DOCUMENT_READY;
    const d = await api("/api/upload", { method: "POST", body: fd });
    showDoc(d);
    msg("#upload-msg", "파싱 완료 — ② 청킹으로 넘어가세요", "ok");
  } catch (e) { msg("#upload-msg", e.message, "err"); }
  finally { $("#btn-upload").disabled = false; $("#file").disabled = false; }
};

$("#page-prev").onclick = () => { if (PAGE > 1) { PAGE--; loadPage(); } };
$("#page-next").onclick = () => { if (PAGE < NPAGES) { PAGE++; loadPage(); } };

// ── ② 청킹 ──────────────────────────────────────────────────────
/** 청크 원문. key가 있으면 그 구간(질문과 가장 가까운 문장)을 노란색으로 표시한다. */
function bodyNode(text, key) {
  const body = el("div", "body");
  if (!key) { body.textContent = text; return body; }
  body.appendChild(document.createTextNode(text.slice(0, key.start)));
  const mark = el("mark", "key", text.slice(key.start, key.end));
  mark.title = "질문과 가장 가까운 문장 · 유사도 " + key.score;
  body.appendChild(mark);
  body.appendChild(document.createTextNode(text.slice(key.end)));
  return body;
}

function chunkNode(c, extra) {
  const n = el("div", "chunk");
  const meta = el("div", "meta");
  if (extra && extra.rank !== undefined) meta.appendChild(el("span", "no", extra.rank + "위"));
  meta.appendChild(el("span", "no", "#" + (c.chunk_index ?? c.index)));
  if (extra && extra.score !== undefined)
    meta.appendChild(el("span", "score", "유사도 " + extra.score));
  meta.appendChild(el("span", null, (c.n_chars ?? c.text.length) + "자"));
  if (c.page) meta.appendChild(el("span", null, c.page + "쪽"));
  if (c.document) meta.appendChild(el("span", null, c.document));
  if (c.key_sentence)
    meta.appendChild(el("span", "key-score", "핵심 문장 유사도 " + c.key_sentence.score));
  if (extra && extra.badge) meta.appendChild(el("span", extra.badge[0], extra.badge[1]));
  ((extra && extra.badges) || []).forEach(([cls, txt]) => meta.appendChild(el("span", cls, txt)));
  n.appendChild(meta);
  n.appendChild(bodyNode(c.text, c.key_sentence));
  const toggle = el("button", "chunk-toggle", "원문 펼치기");
  toggle.setAttribute("aria-expanded", "false");
  const toggleBody = () => {
    const open = n.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "원문 접기" : "원문 펼치기";
  };
  toggle.onclick = (event) => { event.stopPropagation(); toggleBody(); };
  n.appendChild(toggle);
  n.onclick = (event) => {
    if (!event.target.closest("button, details")) toggleBody();
  };
  return n;
}

function renderMoreChunks() {
  const list = $("#chunk-list");
  const old = $("#chunk-more");
  if (old) old.remove();

  const next = ALL_CHUNKS.slice(SHOWN, SHOWN + PREVIEW_STEP);
  next.forEach((c) => list.appendChild(chunkNode({ ...c, chunk_index: c.index })));
  SHOWN += next.length;

  if (SHOWN < ALL_CHUNKS.length) {
    const bar = el("div", "more");
    bar.id = "chunk-more";
    bar.appendChild(el("span", "hint",
      ALL_CHUNKS.length + "개 중 " + SHOWN + "개를 보고 있습니다"));
    const b = el("button", null, "더 보기");
    b.onclick = renderMoreChunks;
    bar.appendChild(b);
    list.appendChild(bar);
  }
}

$("#btn-chunk").onclick = async () => {
  const revision = DOCUMENT_REVISION;
  const strategy = document.querySelector("input[name=strategy]:checked").value;
  const size = Number($("#size").value) || 500;
  msg("#chunk-msg", strategy === "semantic"
    ? "문장을 임베딩해 유사도를 재는 중… (문서가 크면 시간이 걸립니다)" : "자르는 중…");
  try {
    const d = await api("/api/chunk", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ strategy, size }),
    });
    if (revision !== DOCUMENT_REVISION) return;
    cards("#chunk-summary", [
      ["전략", d.strategy_label],
      ["청크", nf(d.summary.count)],
      ["최대", nf(d.summary.max) + "자"],
      ["최소", nf(d.summary.min) + "자"],
      ["평균", nf(d.summary.avg) + "자"],
    ]);
    if (d.semantic) {
      if (d.semantic.size_cuts) {
        const c = el("div", "card");
        c.appendChild(el("span", "k", "길이 상한 추가 절단"));
        c.appendChild(el("span", "v", nf(d.semantic.size_cuts) + "곳"));
        $("#chunk-summary").appendChild(c);
      }
      drawSemantic(d.semantic);
    } else hideSemantic();
    ALL_CHUNKS = d.chunks;
    SHOWN = 0;
    $("#chunk-list").innerHTML = "";
    renderMoreChunks();
    setStatus({ chunks: { count: d.summary.count, label: d.strategy_label } });
    msg("#chunk-msg", "청크 " + d.summary.count + "개 — ③ 임베딩으로 넘어가세요", "ok");
  } catch (e) { msg("#chunk-msg", e.message, "err"); }
};

// ── 의미 기반 청킹 차트 ─────────────────────────────────────────
const SVGNS = "http://www.w3.org/2000/svg";
const svgEl = (t, attrs) => {
  const n = document.createElementNS(SVGNS, t);
  Object.entries(attrs || {}).forEach(([k, v]) => n.setAttribute(k, v));
  return n;
};
const SEM_LINE = "#3a63d0", SEM_CUT = "#e8590c";
let SEM = null, SEM_POS = -1;

function hideSemantic() {
  SEM = null;
  $("#sem-chart").classList.add("hidden");
  $("#sem-tip").classList.add("hidden");
}

/** 인접 문장 유사도 라인 차트. x = 문장 경계(n↔n+1), y = 코사인 유사도. */
function drawSemantic(info) {
  if (!info.sims.length) { hideSemantic(); return; }
  $("#sem-chart").classList.remove("hidden");
  const svg = $("#sem-svg");
  svg.innerHTML = "";
  const W = Math.max(320, svg.clientWidth || 800), H = 240;
  const M = { l: 40, r: 12, t: 14, b: 30 };
  svg.setAttribute("viewBox", "0 0 " + W + " " + H);
  const sims = info.sims, n = sims.length, cuts = new Set(info.cuts);
  const minV = Math.min(...sims), maxV = Math.max(...sims);

  // y 범위는 데이터에 맞춰 0.1 단위로 넓힌다
  const lo = Math.floor(Math.min(minV, info.threshold) * 10) / 10;
  let hi = Math.ceil(maxV * 10) / 10;
  if (hi <= lo) hi = lo + 0.1;
  const x = (i) => M.l + (n === 1 ? 0 : (i / (n - 1)) * (W - M.l - M.r));
  const y = (v) => M.t + (1 - (v - lo) / (hi - lo)) * (H - M.t - M.b);

  // 격자·축 (흐리게)
  const yStep = (hi - lo) > 0.6 ? 0.2 : 0.1;
  for (let v = lo; v <= hi + 1e-9; v += yStep) {
    svg.appendChild(svgEl("line", { x1: M.l, x2: W - M.r, y1: y(v), y2: y(v), stroke: "#edf1f6" }));
    const t = svgEl("text", { x: M.l - 6, y: y(v) + 4, "text-anchor": "end" });
    t.textContent = v.toFixed(1);
    svg.appendChild(t);
  }
  const xTicks = Math.min(6, n - 1);
  for (let k = 0; k <= xTicks; k++) {
    const i = xTicks ? Math.round((k / xTicks) * (n - 1)) : 0;
    const anchor = k === 0 ? "start" : k === xTicks ? "end" : "middle";
    const t = svgEl("text", { x: x(i), y: H - 10, "text-anchor": anchor });
    t.textContent = "문장 " + (i + 1) + "↔" + (i + 2);
    svg.appendChild(t);
  }

  // 기준선 (하위 N%)
  const ty = y(info.threshold);
  svg.appendChild(svgEl("line", { x1: M.l, x2: W - M.r, y1: ty, y2: ty,
    stroke: "#7b8798", "stroke-width": 1.5, "stroke-dasharray": "5 4" }));
  const tl = svgEl("text", { x: M.l + 6, y: ty - 6, "text-anchor": "start", class: "thr-label" });
  tl.textContent = "하위 " + info.percentile + "% · " + info.threshold.toFixed(3);
  $("#sem-thr-label").textContent = "기준선 (하위 " + info.percentile + "% = "
    + info.threshold.toFixed(3) + ")";

  // 유사도 선
  const pts = sims.map((v, i) => x(i).toFixed(1) + "," + y(v).toFixed(1)).join(" ");
  svg.appendChild(svgEl("polyline", { points: pts, fill: "none", stroke: SEM_LINE,
    "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));

  // 절단점: 흰 테두리로 선과 떨어뜨린다
  info.cuts.forEach((i) => svg.appendChild(svgEl("circle", { cx: x(i), cy: y(sims[i]), r: 4,
    fill: SEM_CUT, stroke: "#fff", "stroke-width": 2 })));
  svg.appendChild(tl);                       // 선 위에 보이도록 나중에 그린다

  // 호버: 세로 십자선이 가장 가까운 경계에 붙는다
  const cross = svgEl("line", { y1: M.t, y2: H - M.b, stroke: "#9aa6b8", "stroke-width": 1, visibility: "hidden" });
  const dot = svgEl("circle", { r: 5, stroke: "#fff", "stroke-width": 2, visibility: "hidden" });
  const hit = svgEl("rect", { x: 0, y: 0, width: W, height: H, fill: "transparent" });
  svg.appendChild(cross);
  svg.appendChild(dot);
  svg.appendChild(hit);

  SEM = { info, sims, cuts, x, y, cross, dot, W };
  SEM_POS = -1;
  svg.setAttribute("aria-label", "인접 문장 유사도 " + n + "개. 최소 " + minV.toFixed(3)
    + ", 최대 " + maxV.toFixed(3) + ", 기준선 " + info.threshold.toFixed(3)
    + ", 절단점 " + info.cuts.length + "곳");

  const fromEvent = (ev) => {
    const r = svg.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * W;
    const i = Math.round(((px - M.l) / (W - M.l - M.r)) * (n - 1));
    return Math.max(0, Math.min(n - 1, i));
  };
  hit.onpointermove = (ev) => semFocus(fromEvent(ev));
  hit.onpointerleave = () => semFocus(-1);
  svg.onkeydown = (ev) => {
    if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") return;
    ev.preventDefault();
    const step = ev.key === "ArrowRight" ? 1 : -1;
    semFocus(Math.max(0, Math.min(n - 1, (SEM_POS < 0 ? 0 : SEM_POS + step))));
  };
  svg.onblur = () => semFocus(-1);

  // 표 보기: 툴팁 없이도 같은 값을 읽을 수 있게 한다
  const avg = sims.reduce((a, b) => a + b, 0) / n;
  const tbl = $("#sem-table");
  tbl.innerHTML = "";
  [["문장 수", nf(n + 1)], ["인접 쌍", nf(n)], ["최소", minV.toFixed(3)],
   ["평균", avg.toFixed(3)], ["최대", maxV.toFixed(3)],
   ["기준선 (하위 " + info.percentile + "%)", info.threshold.toFixed(3)],
   ["의미 절단점", nf(info.cuts.length) + "곳"], ["길이 상한 추가 절단", nf(info.size_cuts) + "곳"]]
    .forEach(([k, v]) => {
      const tr = el("tr");
      tr.appendChild(el("th", null, k));
      tr.appendChild(el("td", null, v));
      tbl.appendChild(tr);
    });
}

function semFocus(i) {
  if (!SEM) return;
  SEM_POS = i;
  const tip = $("#sem-tip");
  if (i < 0) {
    SEM.cross.setAttribute("visibility", "hidden");
    SEM.dot.setAttribute("visibility", "hidden");
    tip.classList.add("hidden");
    return;
  }
  const v = SEM.sims[i], cx = SEM.x(i), isCut = SEM.cuts.has(i);
  SEM.cross.setAttribute("x1", cx);
  SEM.cross.setAttribute("x2", cx);
  SEM.cross.setAttribute("visibility", "visible");
  SEM.dot.setAttribute("cx", cx);
  SEM.dot.setAttribute("cy", SEM.y(v));
  SEM.dot.setAttribute("fill", isCut ? SEM_CUT : SEM_LINE);
  SEM.dot.setAttribute("visibility", "visible");

  tip.innerHTML = "";
  const head = el("div");
  head.appendChild(el("span", "v", v.toFixed(3)));
  head.appendChild(document.createTextNode("  문장 " + (i + 1) + " ↔ " + (i + 2)));
  if (isCut) head.appendChild(el("span", "cut", "여기서 자름"));
  tip.appendChild(head);
  [[i, "앞"], [i + 1, "뒤"]].forEach(([k, label]) => {
    const s = el("div", "s");
    s.appendChild(el("b", null, label + " "));
    s.appendChild(document.createTextNode(SEM.info.sentences[k] || ""));
    tip.appendChild(s);
  });
  tip.classList.remove("hidden");
  // 차트 오른쪽 절반에서는 십자선 왼쪽에 띄워 잘리지 않게 한다
  const plotW = $("#sem-svg").getBoundingClientRect().width;
  const left = (cx / SEM.W) * plotW;
  if (left > plotW / 2) { tip.style.left = ""; tip.style.right = (plotW - left + 12) + "px"; }
  else { tip.style.right = ""; tip.style.left = (left + 12) + "px"; }
}

// ── ③ 임베딩 ────────────────────────────────────────────────────
function showStore(s) {
  cards("#store-summary", [
    ["적재된 청크", nf(s.total)],
    ["임베딩 모델", s.model || "-"],
    ["차원", s.dim ? nf(s.dim) : "-"],
  ]);
  const wrap = $("#store-docs");
  wrap.innerHTML = "";
  if (s.documents && s.documents.length) {
    const t = el("table", "document-table");
    const hr = el("tr");
    ["문서", "청크", "청킹 전략", "삭제"].forEach((h) => hr.appendChild(el("th", null, h)));
    const thead = el("thead"); thead.appendChild(hr); t.appendChild(thead);
    const tb = el("tbody");
    s.documents.forEach((d) => {
      const tr = el("tr");
      tr.classList.toggle("selected", SELECTED_DOCUMENT === d.document);
      const nameCell = el("td");
      const select = el("button", "document-link", d.document);
      select.setAttribute("aria-pressed", String(SELECTED_DOCUMENT === d.document));
      select.onclick = () => selectStoredDocument(d.document);
      nameCell.appendChild(select);
      tr.appendChild(nameCell);
      tr.appendChild(el("td", null, nf(d.chunks)));
      const strategyCell = el("td");
      strategyCell.textContent = STRATEGY_LABELS[d.strategy] || d.strategy;
      tr.appendChild(strategyCell);
      const deleteCell = el("td", "delete-cell");
      const trash = el("button", "trash");
      trash.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/></svg>';
      trash.title = d.document + "의 DB 기록 삭제";
      trash.setAttribute("aria-label", trash.title);
      trash.onclick = () => deleteStoredDocument(d, trash);
      deleteCell.appendChild(trash);
      tr.appendChild(deleteCell);
      tb.appendChild(tr);
    });
    t.appendChild(tb); wrap.appendChild(t);
  }
  if (SELECTED_DOCUMENT && !(s.documents || []).some(d => d.document === SELECTED_DOCUMENT)) clearStoredDocument();
  if (!s.total) wrap.appendChild(el("p", "hint", "데이터베이스에 적재된 문서가 없습니다."));
  setStatus({ store: s });
}

function clearStoredDocument() {
  SELECTED_DOCUMENT = null; STORE_REQUEST++;
  $("#stored-document").classList.add("hidden");
  $("#stored-records").innerHTML = "";
  $("#peek-out").classList.add("hidden");
  $("#peek-document").textContent = "문서 목록에서 조회할 문서를 선택하세요.";
}

async function selectStoredDocument(name, more = false) {
  const request = ++STORE_REQUEST;
  if (!more) {
    SELECTED_DOCUMENT = name; STORED_OFFSET = 0;
    $("#stored-records").innerHTML = "";
    $("#peek-out").classList.add("hidden");
    $("#peek-idx").value = 0;
  }
  $("#stored-document").classList.remove("hidden");
  $("#stored-title").textContent = name + " — 조회 중…";
  $("#peek-document").textContent = "선택 문서: " + name;
  $("#stored-more").classList.add("hidden");
  $$(".document-link").forEach(b => {
    const selected = b.textContent === name;
    b.setAttribute("aria-pressed", String(selected));
    b.closest("tr").classList.toggle("selected", selected);
  });
  try {
    const d = await api("/api/store/document", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document: name, offset: STORED_OFFSET }),
    });
    if (request !== STORE_REQUEST) return;
    $("#stored-title").textContent = name + " · " + nf(d.total) + "개 청크";
    d.records.forEach(r => {
      const card = chunkNode({ ...r, document: null });
      card.querySelector(".meta").appendChild(el("span", null, STRATEGY_LABELS[r.strategy] || r.strategy));
      const vector = el("details", "vector-details");
      const summary = el("summary");
      summary.appendChild(el("span", "vector-dimension", "벡터 " + nf(r.dim) + "차원"));
      summary.appendChild(el("span", "vector-action", "앞 10개 보기"));
      vector.appendChild(summary);
      vector.appendChild(el("div", "vec", "[" + r.vector_head.join(", ") + ", …]"));
      vector.addEventListener("toggle", () => {
        summary.querySelector(".vector-action").textContent = vector.open ? "접기" : "앞 10개 보기";
      });
      card.appendChild(vector);
      $("#stored-records").appendChild(card);
    });
    if (!d.total) $("#stored-records").appendChild(el("p", "hint", "이 문서의 DB 기록이 없습니다."));
    STORED_OFFSET = d.next_offset;
    $("#stored-more").classList.toggle("hidden", STORED_OFFSET >= d.total);
  } catch (e) {
    if (request === STORE_REQUEST) $("#stored-title").textContent = e.message;
  }
}
$("#stored-more").onclick = () => selectStoredDocument(SELECTED_DOCUMENT, true);

async function deleteStoredDocument(d, button) {
  if (!confirm(d.document + "\n\n이 문서의 청크 " + d.chunks + "개와 벡터·메타데이터를 데이터베이스에서 삭제할까요? 원본 PDF와 현재 파싱·청킹 결과는 유지됩니다.")) return;
  button.disabled = true;
  try {
    const result = await api("/api/store/delete-document", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document: d.document }),
    });
    showStore(result.status);
    clearSearchResults();
    msg("#embed-msg", d.document + " · " + result.deleted + "개 청크 삭제 완료", "ok");
  } catch (e) { msg("#embed-msg", e.message, "err"); }
  finally { button.disabled = false; }
}

$("#btn-embed").onclick = async () => {
  msg("#embed-msg", "임베딩 중… 창을 닫지 마세요");
  $("#btn-embed").disabled = true;
  try {
    const d = await api("/api/embed", { method: "POST" });
    showStore(d.status);
    msg("#embed-msg", d.added + "건 적재 완료 — ④ 검색으로 넘어가세요", "ok");
  } catch (e) { msg("#embed-msg", e.message, "err"); }
  finally { $("#btn-embed").disabled = false; }
};

$("#btn-reset").onclick = async () => {
  if (!confirm("데이터베이스의 모든 문서·청크·벡터를 삭제할까요?")) return;
  try {
    const d = await api("/api/reset", { method: "POST" });
    clearStoredDocument();
    showStore(d.status);
    clearSearchResults();
    msg("#embed-msg", "데이터베이스를 비웠습니다", "ok");
  } catch (e) { msg("#embed-msg", e.message, "err"); }
};

$("#btn-peek").onclick = async () => {
  const idx = Number($("#peek-idx").value) || 0;
  if (!SELECTED_DOCUMENT) return msg("#peek-msg", "문서 목록에서 조회할 문서를 선택하세요", "err");
  try {
    const d = await api("/api/vector", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document: SELECTED_DOCUMENT, chunk_index: idx }),
    });
    const out = $("#peek-out");
    out.classList.remove("hidden");
    out.textContent = "#" + idx + " → " + d.dim + "차원 중 앞 10개  ["
      + d.head.join(", ") + ", …]";
    msg("#peek-msg", "", "ok");
  } catch (e) { msg("#peek-msg", e.message, "err"); }
};

// ── ④ 검색 ──────────────────────────────────────────────────────
async function search() {
  const query = $("#query").value.trim();
  const k = Number($("#k").value) || 5;
  const wantAnswer = $("#gen").checked;
  const mode = currentMode();
  const candidates = Number($("#candidates").value) || 20;
  if (!query) return msg("#search-msg", "질문을 입력하세요", "err");
  msg("#search-msg", (mode === "hyde" ? "가상 답변을 만들고 검색" : mode === "rerank"
    ? "후보 " + candidates + "개를 리랭킹" : "검색") + (wantAnswer ? "한 뒤 답을 만드는 중…" : " 중…"));
  $("#btn-search").disabled = true;
  try {
    const d = await api("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, k, answer: wantAnswer, mode, candidates,
        reranker: $("#reranker").value }),
    });

    const hy = d.hyde, rr = d.rerank;
    $("#compare").classList.toggle("split", !!hy);
    $("#compare").classList.toggle("rerank", !!rr);
    $("#hyde-col").classList.toggle("hidden", !hy);
    $("#rr-col").classList.toggle("hidden", !rr);
    const baseHead = $("#base-head");
    baseHead.classList.toggle("hidden", !hy && !rr);
    baseHead.innerHTML = "";
    baseHead.appendChild(document.createTextNode(rr ? "벡터 검색 후보 " : "기존 방식 "));
    baseHead.appendChild(el("span", null, rr ? d.hits.length + "개 · 유사도 순" : "질문을 그대로 임베딩해 검색"));

    // 양쪽 결과 비교: 같은 청크가 상대편 몇 위에 있는지 표시한다
    const rankIn = (hits) => new Map(hits.map((h) => [h.document + "#" + h.chunk_index, h.rank]));
    const badge = (h, other, otherName) => {
      if (!other) return null;
      const r = other.get(h.document + "#" + h.chunk_index);
      return r ? ["both", "공통 · " + otherName + " " + r + "위"] : ["only", "이쪽에서만"];
    };
    const baseRanks = rankIn(d.hits), hydeRanks = hy ? rankIn(hy.hits) : null;

    renderAnswer("#answer", d.answer);
    if (rr) {
      $("#query-vec").classList.add("hidden");
      renderCandidates("#hits", d.hits, d.k);
      renderRerank(rr, d);
    } else {
      showVec("#query-vec", "질문 벡터", d.query_vector_head, d.dim);
      renderHits("#hits", d.hits, (h) => badge(h, hydeRanks, "HyDE"));
    }

    if (hy) {
      const doc = $("#hyde-doc");
      doc.innerHTML = "";
      const head = el("div", "head");
      head.appendChild(el("span", null, "가상 답변 · " + hy.model));
      head.appendChild(el("span", null, hy.gen_latency + "초"));
      head.appendChild(el("span", null, "기존과 겹친 청크 " + hy.overlap + "/" + d.k));
      doc.appendChild(head);
      doc.appendChild(el("div", null, hy.hypothetical));
      renderAnswer("#hyde-answer", hy.answer);
      showVec("#hyde-vec", "가상 답변 벡터", hy.query_vector_head, d.dim);
      renderHits("#hyde-hits", hy.hits, (h) => badge(h, baseRanks, "기존"));
    }

    const summary = rr ? "후보 " + rr.candidates + "개 → 상위 " + d.k + "개 · 리랭킹 " + rr.latency + "초"
      : d.hits.length + "건" + (hy ? " · 겹침 " + hy.overlap + "/" + d.k : "");
    if (d.key_error) msg("#search-msg", summary + " · " + d.key_error, "err");
    else msg("#search-msg", summary, "ok");
  } catch (e) { msg("#search-msg", e.message, "err"); }
  finally { $("#btn-search").disabled = false; }
}

function currentMode() {
  const r = document.querySelector("input[name=mode]:checked");
  return r ? r.value : "";
}

// 후보 수는 리랭킹에서만 쓴다
function syncMode() {
  const on = currentMode() === "rerank";
  $("#cand-wrap").classList.toggle("hidden", !on);
  $("#rr-wrap").classList.toggle("hidden", !on);
}

/** 서버가 알려 준 리랭커 사용 가능 여부를 반영한다. 못 쓰는 리랭커는 이유와 함께 비활성화한다. */
function setRerankers(list) {
  (list || []).forEach((r) => {
    const opt = $("#reranker").querySelector('option[value="' + r.id + '"]');
    if (!opt) return;
    opt.disabled = !r.ok;
    opt.textContent = r.label + (r.ok ? "" : " (사용 불가)");
    opt.title = r.why || "";
  });
  const cur = $("#reranker").selectedOptions[0];
  if (cur && cur.disabled) $("#reranker").value = "decisions";
  const off = (list || []).filter((r) => !r.ok);
  $("#rr-wrap").title = off.map((r) => r.label + ": " + r.why).join("\n");
}
$$("input[name=mode]").forEach((r) => r.addEventListener("change", syncMode));
syncMode();

/** 왼쪽 20%: 벡터 검색 후보. 리랭킹 후 몇 위가 되었는지, 상위 K에 들었는지 표시한다. */
function renderCandidates(id, hits, k) {
  const box = $(id);
  box.innerHTML = "";
  if (!hits.length) {
    box.appendChild(el("p", "hint", "데이터베이스가 비어 있습니다. ③에서 먼저 적재하세요."));
    return;
  }
  const list = el("ol", "cand-list");
  hits.forEach((h) => {
    const top = h.rerank_rank <= k;
    const li = el("li", "cand" + (top ? " top" : ""));
    li.title = h.document + " · " + h.page + "쪽 · 청크 #" + h.chunk_index;
    const l1 = el("div", "line1");
    l1.appendChild(el("span", "vr", h.rank + "위"));
    l1.appendChild(el("span", "sc", h.score.toFixed(3)));
    l1.appendChild(el("span", "to", "→ " + h.rerank_rank + "위"));
    li.appendChild(l1);
    li.appendChild(el("div", "src", "#" + h.chunk_index + " · " + h.page + "쪽 · " + h.document));
    li.appendChild(el("div", "snip", h.text));
    list.appendChild(li);
  });
  box.appendChild(list);
}

/** 오른쪽 80%: 리랭킹 상위 K개. 관련도 확률과 벡터 순위 대비 변화를 표시한다. */
function renderRerank(rr, d) {
  const sum = $("#rr-summary");
  sum.innerHTML = "";
  const head = el("div", "head");
  head.appendChild(el("span", null, "리랭커 · " + rr.engine_label + " (" + rr.model + ")"));
  head.appendChild(el("span", null, "후보 " + rr.candidates + "개 → 상위 " + d.k + "개"));
  head.appendChild(el("span", null, rr.latency + "초"));
  if (rr.refused) head.appendChild(el("span", null, "판정 거부 " + rr.refused + "개(0점 처리)"));
  sum.appendChild(head);
  const moved = rr.hits.filter((h) => h.vector_rank > d.k).length;
  const best = Math.max(0, ...rr.hits.map((h) => h.rerank_score));
  // 리랭킹은 후보 안에서 순서만 바꾼다. 후보에 관련 청크가 없으면 결과를 바꿀 수 없다.
  if (best < 0.5) sum.appendChild(el("div", "hint warn-text",
    "리랭커가 관련 있다고 판정한 후보가 없습니다(최고 관련도 " + best.toFixed(2)
    + "). 벡터 검색 후보에 답이 들어 있지 않은 경우입니다. 후보 수를 늘리거나 HyDE로 검색해 보세요."));
  sum.appendChild(el("div", null, moved
    ? "벡터 검색 상위 " + d.k + "개 밖에 있던 청크 " + moved + "개가 근거로 올라왔습니다."
    : "근거 " + d.k + "개가 모두 벡터 검색 상위 " + d.k + "개 안에서 나왔습니다. 순서만 바뀌었을 수 있습니다."));
  renderAnswer("#rr-answer", rr.answer);
  renderHits("#rr-hits", rr.hits, () => null, (h) => {
    const diff = h.vector_rank - h.rank;
    return [
      ["rel", "관련도 " + h.rerank_score.toFixed(2)],
      diff > 0 ? ["up", "벡터 " + h.vector_rank + "위 → ▲" + diff]
        : diff < 0 ? ["down", "벡터 " + h.vector_rank + "위 → ▼" + (-diff)]
        : ["same", "벡터 " + h.vector_rank + "위 → 유지"],
    ];
  });
}

function clearSearchResults() {
  ["#hits", "#hyde-hits", "#hyde-doc", "#rr-hits", "#rr-summary"].forEach((id) => { $(id).innerHTML = ""; });
  ["#answer", "#query-vec", "#hyde-answer", "#hyde-vec", "#hyde-col", "#rr-col", "#rr-answer", "#base-head"]
    .forEach((id) => $(id).classList.add("hidden"));
  $("#compare").classList.remove("split", "rerank");
}

function renderAnswer(id, ans) {
  const a = $(id);
  a.innerHTML = "";
  a.classList.toggle("hidden", !ans);
  if (!ans) return;
  const head = el("div", "head");
  head.appendChild(el("span", null, "답변 · " + ans.model));
  head.appendChild(el("span", null, "근거 " + ans.used.length + "조각"));
  head.appendChild(el("span", null, "프롬프트 " + nf(ans.prompt_chars) + "자"));
  head.appendChild(el("span", null, ans.latency + "초"));
  a.appendChild(head);
  a.appendChild(el("div", "text", ans.text));
}

function showVec(id, label, head, dim) {
  const v = $(id);
  v.classList.remove("hidden");
  v.textContent = label + " " + dim + "차원 중 앞 10개 — [" + head.join(", ") + ", …]";
}

function renderHits(id, hits, badgeOf, badgesOf) {
  const box = $(id);
  box.innerHTML = "";
  if (!hits.length) {
    box.appendChild(el("p", "hint", "데이터베이스가 비어 있습니다. ③에서 먼저 적재하세요."));
    return;
  }
  hits.forEach((h) => {
    const node = chunkNode(h, { rank: h.rank, score: h.score, badge: badgeOf(h),
      badges: badgesOf ? badgesOf(h) : null });
    // 접힌 상태에서는 핵심 문장이 가려질 수 있어 펼쳐서 보여 준다
    if (h.key_sentence) {
      node.classList.add("open");
      const t = node.querySelector(".chunk-toggle");
      t.setAttribute("aria-expanded", "true");
      t.textContent = "원문 접기";
    }
    box.appendChild(node);
  });
}

$("#btn-search").onclick = search;
$("#query").addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });

// ── 시작 ────────────────────────────────────────────────────────
(async () => {
  const initialRevision = DOCUMENT_REVISION;
  try {
    const s = await api("/api/status");
    STRATEGY_LABELS = s.strategies || {};
    setRerankers(s.rerankers);
    showStore(s.store);
    if (initialRevision !== DOCUMENT_REVISION) return;
    if (s.document && s.document.loaded) {
      showDoc(s.document);
      msg("#upload-msg", "현재 파싱된 문서입니다. 다른 파일을 선택하면 이전 결과가 초기화됩니다.");
    } else clearCurrentDocument();
    // 새로고침해도 청킹까지 진행한 상태가 현황에 남아 있어야 한다
    const c = s.chunking || {};
    if (c.summary && c.summary.count) {
      setStatus({ chunks: { count: c.summary.count, label: c.label } });
      const r = document.querySelector('input[name=strategy][value="' + c.strategy + '"]');
      if (r) r.checked = true;
      if (c.size) $("#size").value = c.size;
    }
  } catch (e) { /* 서버가 막 시작했을 때는 조용히 넘어간다 */ }
  show("p1");
})();
