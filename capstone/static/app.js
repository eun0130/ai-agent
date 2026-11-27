// MM-RAG Studio 프런트엔드 (빌드 없음)
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const short = (name, n = 38) => (name.length > n ? name.slice(0, n - 1) + "…" : name).replace(/\.pdf$/i, "");

const S = { status: null, library: [], scope: new Set(), result: null, polling: null };

const SIGNALS = {
  text: [
    { key: "dense", label: "청크 벡터", color: "#0f766e" },
    { key: "sentence", label: "문장 벡터", color: "#5eead4" },
    { key: "bm25", label: "BM25", color: "#94a3b8" },
  ],
  image: [
    { key: "visual", label: "시각", color: "#b45309" },
    { key: "caption", label: "캡션", color: "#fbbf24" },
    { key: "page", label: "페이지 연결", color: "#0f766e" },
  ],
};
const EXAMPLES = [
  "솔더 보이드가 보이는 초음파 검사 이미지",
  "다이 기울기(die tilt)는 어떻게 측정했나?",
  "보이드율을 낮추기 위한 리플로우 조건",
  "MMC 어레이 판독 구조",
  "NEP 측정 결과",
];

// ── API ───────────────────────────────────────────────
async function api(path, body, opts = {}) {
  const res = await fetch(path, body === undefined ? opts : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `요청 실패 (${res.status})`);
  return data;
}
function toast(msg, err = false) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = msg;
  document.body.append(t);
  setTimeout(() => t.remove(), 3800);
}

// ── 상태 · 라이브러리 ─────────────────────────────────
async function refreshStatus() {
  const st = await api("/api/status");
  S.status = st;
  $("#db-text").textContent = st.db.text_db.chunks.toLocaleString();
  $("#db-text-sub").textContent = `청크 · 문장 ${st.db.text_db.sentences.toLocaleString()}`;
  $("#db-image").textContent = st.db.image_db.images.toLocaleString();
  $("#db-image-sub").textContent = `이미지 · 캡션 ${st.db.image_db.captions.toLocaleString()}`;
  $("#dot-model").className = "dot " + (st.model_loaded ? "on" : "wait");
  $("#dot-llm").className = "dot " + (st.llm ? "on" : "");
  $("#llm-label").textContent = st.llm ? `생성: ${st.gen_model}` : "생성 키 없음 · 검색·추출형 보고서만";
  renderJobs(st.jobs);
  const active = st.jobs.some((j) => j.status === "queued" || j.status === "running");
  if (active && !S.polling) S.polling = setInterval(tick, 1500);
  if (!active && S.polling) { clearInterval(S.polling); S.polling = null; }
  return st;
}
let lastDone = 0;
async function tick() {
  const st = await refreshStatus();
  const done = st.jobs.filter((j) => j.status === "done").length;
  if (done !== lastDone) { lastDone = done; refreshLibrary(); }
}

function renderJobs(jobs) {
  $("#jobs").innerHTML = jobs.slice(0, 5).map((j) => {
    const pct = j.status === "done" ? 100 : j.total ? Math.round((j.done / j.total) * 100) : j.status === "running" ? 8 : 0;
    const msg = j.status === "done" && j.result
      ? `완료 · 청크 ${j.result.chunks} · 문장 ${j.result.sentences} · 이미지 ${j.result.images} (${j.result.seconds}s)`
      : j.message;
    return `<div class="job ${j.status} ${j.stage === "image" ? "image-stage" : ""}">
      <b>${esc(j.file)}</b><span>${esc(msg)}</span>
      ${j.status === "done" || j.status === "error" ? "" : `<div class="bar"><i style="width:${pct}%"></i></div>`}
    </div>`;
  }).join("");
}

async function refreshLibrary() {
  S.library = await api("/api/library");
  const names = new Set(S.library.map((d) => d.document));
  if (!S.scope.size || [...S.scope].some((n) => !names.has(n))) S.scope = new Set(names);
  const ul = $("#library");
  if (!S.library.length) {
    ul.innerHTML = `<li><span class="empty">아직 자료가 없습니다. 위에서 PDF나 이미지를 추가하세요.</span></li>`;
  } else {
    ul.innerHTML = S.library.map((d) => `
      <li>
        <input type="checkbox" data-doc="${esc(d.document)}" ${S.scope.has(d.document) ? "checked" : ""} aria-label="검색 범위에 포함">
        <div>
          <div class="name" title="${esc(d.document)}">${esc(d.document)}</div>
          <div class="counts">
            ${d.kind === "pdf" ? `<span class="pill k">${d.pages}쪽</span>` : `<span class="pill k">이미지</span>`}
            ${d.chunks ? `<span class="pill t">텍스트 ${d.chunks}</span>` : ""}
            ${d.images ? `<span class="pill i">그림 ${d.images}</span>` : ""}
          </div>
        </div>
        <button class="del" data-del="${esc(d.document)}" title="삭제" aria-label="삭제">×</button>
      </li>`).join("");
  }
  scopeNote();
  refreshStatus();
}
function scopeNote() {
  const n = S.library.length, k = S.scope.size;
  $("#scope-note").textContent = n && k < n ? `검색 범위: ${k}/${n}개 문서` : n ? `검색 범위: 전체 ${n}개 문서` : "";
}

$("#library").addEventListener("change", (e) => {
  const doc = e.target.dataset.doc;
  if (!doc) return;
  e.target.checked ? S.scope.add(doc) : S.scope.delete(doc);
  scopeNote();
});
$("#library").addEventListener("click", async (e) => {
  const doc = e.target.dataset.del;
  if (!doc || !confirm(`'${doc}' 을(를) 두 DB에서 삭제할까요?`)) return;
  await api("/api/delete", { document: doc });
  toast("삭제했습니다.");
  refreshLibrary();
});
$("#scope-all").addEventListener("click", () => {
  S.scope = new Set(S.library.map((d) => d.document));
  refreshLibrary();
});

// ── 업로드 ────────────────────────────────────────────
async function upload(files) {
  for (const f of files) {
    const cap = encodeURIComponent($("#img-caption").value.trim());
    try {
      await api(`/api/upload?name=${encodeURIComponent(f.name)}&caption=${cap}`, undefined, { method: "POST", body: f });
      toast(`'${f.name}' 적재를 시작했습니다.`);
    } catch (err) { toast(err.message, true); }
  }
  $("#img-caption").value = "";
  refreshStatus();
}
const drop = $("#drop");
$("#file").addEventListener("change", (e) => { upload([...e.target.files]); e.target.value = ""; });
drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("#file").click(); } });
["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => upload([...e.dataTransfer.files]));

// ── 검색 ──────────────────────────────────────────────
$("#examples").innerHTML = EXAMPLES.map((q) => `<button type="button">${esc(q)}</button>`).join("");
$("#examples").addEventListener("click", (e) => {
  if (e.target.tagName === "BUTTON") { $("#q").value = e.target.textContent; $("#ask").requestSubmit(); }
});

$("#ask").addEventListener("submit", async (e) => {
  e.preventDefault();
  const query = $("#q").value.trim();
  if (!query) return $("#q").focus();
  if (!S.library.length) return toast("먼저 자료를 추가하세요.", true);
  const useText = $("#use-text").checked, useImage = $("#use-image").checked;
  if (!useText && !useImage) return toast("텍스트 DB나 이미지 DB 중 하나는 켜야 합니다.", true);
  const wantAnswer = $("#use-answer").checked && S.status?.llm;

  $("#main").classList.remove("empty");
  $("#results").hidden = false;
  $("#go").disabled = true;
  $("#report").innerHTML = "";
  $("#meta").textContent = S.status?.model_loaded ? "검색 중…" : "모델을 불러오는 중입니다(첫 검색은 10초가량 걸립니다)…";
  $("#gallery").innerHTML = `<div class="skeleton" style="height:160px"></div>`;
  $("#texts").innerHTML = `<div class="skeleton"></div><div class="skeleton"></div>`;
  $("#answer").hidden = !wantAnswer;
  if (wantAnswer) $("#answer").innerHTML = `<h2>AI 답변</h2><div class="skeleton"></div><div class="skeleton" style="width:70%"></div>`;

  const docs = S.scope.size < S.library.length ? [...S.scope] : null;
  const body = { query, use_text: useText, use_image: useImage, documents: docs,
    k_text: +$("#k-text").value, k_image: +$("#k-image").value };
  try {
    // 검색 결과를 먼저 보여 주고, 답변은 두 번째 요청으로 받는다
    const res = await api("/api/search", { ...body, answer: false });
    S.result = res;
    renderResults(res);
    if (wantAnswer) {
      const full = await api("/api/search", { ...body, answer: true });
      S.result = full;
      renderResults(full);
    }
  } catch (err) {
    toast(err.message, true);
    $("#meta").textContent = err.message;
  } finally {
    $("#go").disabled = false;
    refreshStatus();
  }
});

function contributions(kind, signals) {
  const w = S.status.weights[kind], k = S.status.weights.rrf_k;
  return SIGNALS[kind].map((s) => {
    const r = signals[s.key]?.rank;
    return { ...s, rank: r, value: r ? w[s.key] / (k + r) : 0, max: w[s.key] / (k + 1) };
  });
}
function sigbar(kind, signals) {
  const parts = contributions(kind, signals);
  const total = parts.reduce((a, p) => a + p.max, 0);
  return `<div class="sigbar" aria-hidden="true">${parts.map((p) => `<i style="width:${(p.value / total) * 100}%;background:${p.color}"></i>`).join("")}</div>
    <div class="siglegend">${parts.map((p) => `<span style="--c:${p.color}" class="${p.rank ? "" : "off"}">${p.label} ${p.rank ? "#" + p.rank : "–"}</span>`).join("")}</div>`;
}

function renderResults(res) {
  const t = res.timing;
  $("#meta").innerHTML = `<span>“${esc(res.query)}”</span><span>텍스트 ${res.text.length} · 그림 ${res.images.length}</span>
    <span>질의 임베딩 ${t.embed_ms}ms · 검색 ${t.search_ms}ms${t.answer_ms ? ` · 답변 ${(t.answer_ms / 1000).toFixed(1)}s` : ""}</span>`;

  // 답변
  if (res.answer) {
    const a = res.answer;
    $("#answer").hidden = false;
    $("#answer").innerHTML = a.error
      ? `<h2>AI 답변</h2><div class="err">${esc(a.error)}</div>`
      : `<h2>AI 답변</h2><div class="body">${formatAnswer(a.text)}</div>
         <div class="foot">${esc(a.model)} · 근거 ${a.citations.length}건 인용${a.used_images ? " · 상위 그림을 함께 보고 답함" : ""} — 칩을 누르면 해당 근거로 이동합니다.</div>`;
  }

  // 갤러리
  $("#gallery").innerHTML = res.images.length ? res.images.map((h) => `
    <button class="gal" id="card-${h.ref}" data-ref="${h.ref}">
      <div class="thumb" style="background-image:url('/api/image?id=${encodeURIComponent(h.id)}')"><span class="ref i">${h.ref}</span></div>
      <div class="cap ${h.caption ? "" : "ctx"}">${esc(h.caption || h.context || "(캡션 없음)")}</div>
      <div class="src">${esc(short(h.document, 30))} · p.${h.page}${h.signals.page.with ? ` · ${h.signals.page.with}와 같은 페이지` : ""}</div>
      <div class="sig">${sigbar("image", h.signals)}</div>
    </button>`).join("") : `<p class="hint">이미지 DB에서 찾은 그림이 없습니다.</p>`;

  // 텍스트
  $("#texts").innerHTML = res.text.length ? res.text.map((h) => `
    <article class="tcard" id="card-${h.ref}">
      <div>
        <div class="head"><span class="ref t">${h.ref}</span><b title="${esc(h.document)}">${esc(short(h.document, 48))}</b><span>p.${h.page}</span></div>
        <div class="snip clamp">${highlight(h.text, h.key_sentences)}</div>
      </div>
      <div class="side">
        <div class="score">${(h.score * 100).toFixed(0)}<small>융합 점수</small></div>
        ${sigbar("text", h.signals)}
        <div class="acts">
          ${h.kind === "pdf" ? `<button data-page="${h.ref}">페이지 보기</button>` : ""}
          <button data-expand>펼치기</button>
        </div>
      </div>
    </article>`).join("") : `<p class="hint">텍스트 DB에서 찾은 근거가 없습니다.</p>`;
}

function highlight(text, keys) {
  let html = esc(text);
  for (const k of keys || []) {
    const s = esc(k.text);
    const i = html.indexOf(s);
    if (i >= 0) html = html.slice(0, i) + `<mark>${s}</mark>` + html.slice(i + s.length);
  }
  return html;
}
function formatAnswer(text) {
  return esc(text)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/\[((?:[TI]\d+\s*,?\s*)+)\]/g, (_, g) => g.split(/[\s,]+/).filter(Boolean)
      .map((r) => `<button class="cite ${r[0].toLowerCase()}" data-cite="${r}">${r}</button>`).join(""))
    .replace(/\n/g, "<br>");
}

document.addEventListener("click", (e) => {
  const cite = e.target.closest("[data-cite]");
  if (cite) return jump(cite.dataset.cite);
  const gal = e.target.closest(".gal");
  if (gal) return openImage(S.result.images.find((h) => h.ref === gal.dataset.ref));
  const pg = e.target.closest("[data-page]");
  if (pg) return openPage(S.result.text.find((h) => h.ref === pg.dataset.page));
  const ex = e.target.closest("[data-expand]");
  if (ex) {
    const snip = ex.closest(".tcard").querySelector(".snip");
    snip.classList.toggle("clamp");
    ex.textContent = snip.classList.contains("clamp") ? "펼치기" : "접기";
  }
});
function jump(ref) {
  const el = document.getElementById("card-" + ref);
  if (!el) return toast(`${ref} 근거가 화면에 없습니다.`, true);
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.remove("flash"); void el.offsetWidth; el.classList.add("flash");
}

// ── 뷰어 ──────────────────────────────────────────────
const viewer = $("#viewer");
$("#viewer-close").addEventListener("click", () => viewer.close());
viewer.addEventListener("click", (e) => { if (e.target === viewer) viewer.close(); });

function whyTable(kind, signals) {
  const rows = contributions(kind, signals).map((p) => {
    const sig = signals[p.key];
    const raw = sig.score != null ? sig.score.toFixed(3) : sig.with ? `${sig.with}와 같은 페이지` : "–";
    return `<tr><td><span class="sw" style="background:${p.color}"></span> ${p.label}</td><td>${p.rank ? "#" + p.rank : "후보 밖"}</td><td>${raw}</td><td>${(p.value * 1000).toFixed(1)}</td></tr>`;
  }).join("");
  return `<div class="why"><b>왜 이 결과인가?</b>
    <table><tr><th>신호</th><th>순위</th><th>원점수</th><th>RRF 기여(×1000)</th></tr>${rows}</table></div>`;
}

function openImage(h) {
  $("#viewer-title").textContent = `${h.ref} · ${h.document} · p.${h.page}`;
  const body = $("#viewer-body");
  body.className = "viewer-body";
  body.innerHTML = `
    <figure><img src="/api/image?id=${encodeURIComponent(h.id)}" alt="${esc(h.caption || h.context)}">
      <figcaption>${esc(h.caption || h.context)} · ${h.width}×${h.height}</figcaption>
      ${whyTable("image", h.signals)}</figure>
    <figure>${h.kind === "pdf" ? `<img src="/api/page?id=${encodeURIComponent(h.id)}" alt="원본 페이지">
      <figcaption>원본 페이지 — 그림 위치를 표시했습니다.</figcaption>` : `<div class="loading">단독 이미지 자료</div>`}</figure>`;
  viewer.showModal();
}
function openPage(h) {
  $("#viewer-title").textContent = `${h.ref} · ${h.document} · p.${h.page}`;
  const keys = (h.key_sentences || []).map((k) => k.sent_index).join(",");
  const body = $("#viewer-body");
  body.className = "viewer-body";
  body.innerHTML = `
    <figure><img src="/api/page?id=${encodeURIComponent(h.id)}&keys=${keys}" alt="원본 페이지">
      <figcaption>노랑: 질의와 가장 가까운 핵심 문장 · 청록: 청크 범위</figcaption></figure>
    <div><div class="snip" style="font-size:14px;line-height:1.7">${highlight(h.text, h.key_sentences)}</div>
      <div style="margin-top:14px">${whyTable("text", h.signals)}</div></div>`;
  viewer.showModal();
}

// ── 보고서 ────────────────────────────────────────────
$("#make-report").addEventListener("click", async () => {
  if (!S.result) return;
  const btn = $("#make-report");
  btn.disabled = true;
  btn.textContent = "작성 중…";
  $("#report").innerHTML = `<div class="skeleton"></div><div class="skeleton" style="width:80%"></div><div class="skeleton" style="width:60%"></div>`;
  try {
    const rep = await api("/api/report", { search_id: S.result.search_id, pptx: $("#want-pptx").checked });
    renderReport(rep);
  } catch (err) {
    $("#report").innerHTML = `<p class="doc warn">${esc(err.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "보고서 다시 생성";
  }
});

function renderReport(rep) {
  const imgOf = Object.fromEntries(rep.evidence.images.map((i) => [i.ref, i]));
  const cites = (s) => formatAnswer(s);
  const fig = (ref) => {
    const i = imgOf[ref];
    return i ? `<figure><img src="/api/image?id=${encodeURIComponent(i.id)}" alt=""><figcaption>[${ref}] ${esc(i.caption)} — p.${i.page}</figcaption></figure>` : "";
  };
  $("#report").innerHTML = `
    <div class="rep-bar">
      <span class="mode">${rep.mode === "llm" ? `AI 작성 (${esc(S.status.gen_model)})` : "추출형 (AI 생성 없음)"} · ${esc(rep.created)}</span>
      ${rep.pptx ? `<a class="dl" href="${rep.pptx}" download>PowerPoint 내려받기 (.pptx)</a>`
        : `<button id="to-pptx">이 보고서를 PowerPoint로 만들기</button>`}
    </div>
    <article class="doc">
      ${rep.error ? `<div class="warn">AI 생성에 실패해 추출형으로 만들었습니다: ${esc(rep.error)}</div>` : ""}
      <h1>${esc(rep.title)}</h1><div class="sub">${esc(rep.subtitle || "")}</div>
      <div class="summary"><b>핵심 요약</b><ul>${(rep.summary || []).map((s) => `<li>${cites(s)}</li>`).join("")}</ul></div>
      ${(rep.sections || []).map((s) => `
        <h3>${esc(s.heading)}</h3>
        <div class="sec ${s.image ? "has-img" : ""}"><ul>${(s.bullets || []).map((b) => `<li>${cites(b)}</li>`).join("")}</ul>${s.image ? fig(s.image) : ""}</div>`).join("")}
      <h3>결론</h3><ul>${(rep.conclusion || []).map((s) => `<li>${cites(s)}</li>`).join("")}</ul>
      ${(rep.next_steps || []).length ? `<h3>추가 확인</h3><ul>${rep.next_steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}
      <h3>출처</h3><ul>${rep.evidence.text.map((e) => `<li><b>${e.ref}</b> ${esc(e.document)} p.${e.page} — “${esc(e.quote.slice(0, 140))}”</li>`).join("")}
        ${rep.evidence.images.map((e) => `<li><b>${e.ref}</b> ${esc(e.document)} p.${e.page} — 그림: ${esc(e.caption)}</li>`).join("")}</ul>
    </article>`;
  S.report = rep;
  const to = $("#to-pptx");
  if (to) to.addEventListener("click", async () => {
    to.disabled = true;
    to.textContent = "PPT 만드는 중…";
    try { renderReport(await api("/api/pptx", { report: S.report })); toast("PowerPoint 파일을 만들었습니다."); }
    catch (err) { toast(err.message, true); to.disabled = false; to.textContent = "이 보고서를 PowerPoint로 만들기"; }
  });
}

// ── 시작 ──────────────────────────────────────────────
(async () => {
  await refreshStatus().catch(() => toast("서버에 연결할 수 없습니다.", true));
  await refreshLibrary().catch(() => {});
  if (!S.status?.model_loaded) {
    const wait = setInterval(async () => { const st = await refreshStatus(); if (st.model_loaded) clearInterval(wait); }, 2000);
  }
  $("#q").focus();
})();
