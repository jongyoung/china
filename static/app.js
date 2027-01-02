"use strict";
(() => {
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const HZ = /[\u3400-\u4dbf\u4e00-\u9fff]/, esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const num = n => Number(n).toLocaleString("ko");
const keep = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch { return null; } };
const root = document.documentElement, card = $("#card");
const frag = h => { const t = document.createElement("template"); t.innerHTML = h; return t.content; };

async function api(url, body) {
  const r = await fetch(url, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || r.status);
  return d;
}

// 글자 크기
const setFs = v => { v = Math.min(36, Math.max(13, v)); root.style.setProperty("--fs", v + "px"); keep("zh-fs", v); };
if (keep("zh-fs")) setFs(+keep("zh-fs"));
$$("[data-fs]").forEach(b => b.onclick = () => setFs(parseFloat(getComputedStyle(root).fontSize) + +b.dataset.fs));

// 중국어 글자를 하나씩 누를 수 있게
function split(el) {
  const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), ts = [];
  while (w.nextNode()) ts.push(w.currentNode);
  for (const t of ts) {
    if (!HZ.test(t.data)) continue;
    const f = document.createDocumentFragment();
    for (const c of t.data) {
      if (!HZ.test(c)) { f.append(c); continue; }
      const i = document.createElement("i");
      i.textContent = c; f.append(i);
    }
    t.replaceWith(f);
  }
}
$$(".zh").forEach(split);
const zh = (s, w) => `<span class="zh" lang="zh-CN"${w ? ` data-w="${esc(w)}"` : ""}>${[...s].map(c => HZ.test(c) ? `<i>${c}</i>` : esc(c)).join("")}</span>`;

// 아는 단어
const kbtn = on => `<button class="k${on ? " on" : ""}" data-k aria-pressed="${!!on}">${on ? "✓ 아는 단어" : "알아요"}</button>`;
const badge = x => x.kr && [...x.w].length > 1 ? '<span class="kr" title="한국어에서도 쓰는 한자어">韓</span>' : "";
const level = v => `<div class="lv"><b class="t${v.t}">${v.name}</b> ${v.text}</div>`;
function mark(w, on) {
  for (const r of $$("[data-word],[data-kw]")) {
    if ((r.dataset.word || r.dataset.kw) !== w) continue;
    if (r.dataset.word) r.classList.toggle("known", on);
    $("[data-k]", r)?.replaceWith(frag(kbtn(on)));
  }
  hidebar();
}
function hidebar() {
  const b = $("#hidebar"), n = $$("tr.known").length;
  if (!b) return;
  const show = document.body.classList.contains("showknown");
  b.innerHTML = n ? `이미 아는 것 ${n}개를 ${show ? "보이는 중입니다" : "숨겼습니다"}. <button data-show>${show ? "숨기기" : "보기"}</button>`
    : "‘알아요’를 누른 단어는 모든 편에서 숨깁니다. 글자를 누르면 설명이 나옵니다.";
}
$$("table.words tbody tr").forEach(r => { r.insertCell().append(frag(kbtn(r.classList.contains("known")))); });
$$("table.words thead tr").forEach(r => r.append(document.createElement("th")));

// 학습 노트의 단어 표에 수준·한자음·전체 횟수·‘알아요’를 붙인다 (corpus.py 의 clean 과 같은 규칙)
const wordOf = s => [...s.replace(/[（(].*?[）)]/g, "").split(/[/／、,，]/)[0]].filter(c => HZ.test(c)).join("");
async function notes() {
  const rows = [];
  for (const t of $$(".notes table")) {
    const h = $$("th", t).map(x => x.textContent.trim());
    if (!["한자", "단어", "표현"].includes(h[0])) continue;
    const sino = h.includes("한자음"), hk = h.findIndex(x => x.startsWith("HSK"));   // 노트의 HSK 는 추정치라 공식 급수로 바꾼다
    if (hk >= 0) $$("th", t)[hk].textContent = "HSK";
    $("thead tr", t).append(frag(`${sino ? "" : "<th>한자음</th>"}<th>전체 횟수</th><th></th>`));
    for (const r of $$("tbody tr", t)) {
      const w = wordOf(r.cells[0].textContent);
      if (w) { $$("[data-w]", r.cells[0]).forEach(x => { x.dataset.w = w; }); r.dataset.word = w; }
      rows.push([r, w, sino, hk]);
    }
  }
  hidebar();
  if (!rows.length) return;
  const d = await api("/api/counts", { words: [...new Set(rows.map(r => r[1]).filter(Boolean))] });
  for (const [r, w, sino, hk] of rows) {
    const x = d[w];
    if (x && hk >= 0 && r.cells[hk]) r.cells[hk].textContent = x.lv.hsk;
    r.append(frag((sino ? "" : `<td>${x ? esc(x.sino) + badge(x) : ""}</td>`)
      + (x ? `<td class="num">${num(x.n)}<div class="sub">${x.works}편</div></td><td>${kbtn(x.known)}</td>` : "<td></td><td></td>")));
    if (x && (x.lv.t < 5 || !r.closest("table").querySelector("th")?.textContent.includes("표현"))) r.cells[0].append(frag(level(x.lv)));
    r.classList.toggle("known", !!x?.known);
  }
  hidebar();
}
notes().catch(e => console.error(e));

// 글자 카드
const ago = t => { const d = Math.floor((Date.now() / 1000 - t) / 86400); return d < 1 ? "하루 안" : `${d}일 전`; };
const aiBtn = (kind, k) => `<p><button data-ai="${kind}" data-key="${esc(k)}">한국어 풀이 만들기 (AI)</button></p>`;
function wordHtml(d) {
  const ai = d.ai ? (d.ai.ko && d.src !== "AI" ? `<p>${esc(d.ai.ko)}</p>` : "") + (d.ai.note ? `<p class="sub">${esc(d.ai.note)}</p>` : "") : aiBtn("word", d.w);
  const ex = d.examples.map(x => `<li data-work="${x.work}" data-n="${x.n}">${zh(x.zh)}<br>${esc(x.ko)} <a class="t" href="/w/${x.work}?tab=script&n=${x.n}#n${x.n}">${esc(x.name)} ${x.t}</a></li>`).join("");
  return `<section class="w" data-kw="${esc(d.w)}">${zh(d.w, d.w)} <span class="hg">${esc(d.hg)}</span> <span class="py">${esc(d.py)}</span> ${kbtn(d.known)}
  ${level(d.lv)}
  <p><b>${esc(d.sino)}</b>${d.trad !== d.w ? ` <span class="sub">${esc(d.trad)}</span>` : ""}${badge(d)} — ${esc(d.ko)}${d.src && d.src !== "영어 사전" ? ` <span class="sub">(${esc(d.src)})</span>` : ""}</p>
  ${ai}<p class="sub">${d.chars.map(c => `${c.c} ${esc(c.ko)} (${c.lv})`).join(" + ")}</p>
  <p class="seen">이 단어는 전체 자막에 <b>${num(d.n)}번</b>, ${d.works}편에 나옵니다.${d.rank ? ` 단어 빈도 ${num(d.rank)}위.` : ""}${d.raw ? `<br><span class="sub">다른 말 속에 든 것까지 ${num(d.raw)}번</span>` : ""}</p>
  ${ex ? `<details><summary>다른 예문</summary><ul>${ex}</ul><a href="/search?q=${encodeURIComponent(d.w)}">모두 보기</a></details>` : ""}</section>`;
}
function charHtml(d) {
  const trad = d.trad !== d.c ? `<span class="trad" title="한국에서 쓰는 정자">${esc(d.trad)}</span>` : "";
  const hun = d.forms.flatMap(f => f.readings.map(r => `<li>${d.forms.length > 1 ? `<b>${f.h}</b> ` : ""}${esc(r.hun || r.eum)}</li>`)).join("");
  const aiHun = d.ai?.hun && !d.forms.some(f => f.readings.some(r => r.hun)) ? `<li>${esc(d.ai.hun)} <span class="sub">(AI)</span></li>` : "";
  const n = d.nth, s = d.seen, kw = d.ai?.kw || [];
  const more = kw.length ? [] : d.kr_words.slice(0, 8);   // 사전에서 기계로 뽑은 목록은 풀이가 없을 때만
  const etym = [d.radical && `부수 ${esc(d.radical)}${d.radical_ko ? ` (${esc(d.radical_ko)})` : ""}`, `${d.strokes}획`, d.etype].filter(Boolean).join(" · ");
  return `<section><span class="big" lang="zh-CN">${d.c}</span>${trad} ${d.prons.map(([h, p]) => `<span class="hg">${esc(h)}</span> <span class="py">${esc(p)}</span>`).join(", ")}
  ${level(d.lv)}
  <p class="seen">이 글자를 찾아본 것은 <b>${s.times}번째</b>${s.prev ? ` (지난번 ${ago(s.prev)})` : ""}
  ${n ? `<br>이 작품에서 <b>${num(n.here)}번째</b> 등장 (모두 ${num(n.in_work)}번)${n.cum !== n.here ? `<br>봤음 표시한 작품까지 합쳐 <b>${num(n.cum)}번째</b> 만남` : ""}` : ""}
  <br>전체 자막에 ${num(d.n)}번, ${d.works}편${d.rank ? ` · 글자 빈도 ${num(d.rank)}위` : ""}</p>
  <h3>한국식 훈음</h3><ul>${hun}${aiHun}</ul>
  <h3>설명</h3>${d.ai ? `<p>${esc(d.ai.ko)}</p><p class="sub">AI 풀이</p>` : aiBtn("char", d.c)}
  <h3>짜임</h3><p>${etym}</p>
  <ul class="chips">${d.parts.map(p => `<li>${zh(p.c)} ${esc(p.ko)}${p.role ? ` <span class="sub">${p.role} 부분</span>` : ""}</li>`).join("")}</ul>
  <h3>한국어에서 쓰는 한자어</h3><ul>${kw.map(x => `<li><b>${esc(x[1])}</b> ${esc(x[0])} <span class="sub">${esc(x[2])}</span></li>`).join("")}</ul>
  <ul class="chips">${more.map(x => `<li>${esc(x.r)} <span class="sub">${esc(x.h)}</span></li>`).join("")}</ul>${kw.length || more.length ? "" : '<p class="sub">자주 쓰는 한자어가 없습니다.</p>'}
  <h3>드라마에 나온 단어</h3><ul>${d.zh_words.map(w => `<li>${zh(w.w, w.w)} <span class="hg">${esc(w.hg)}</span> <b>${esc(w.sino)}</b>${badge(w)} ${esc(w.ko.slice(0, 60))} <span class="sub">${num(w.n)}번</span></li>`).join("")}</ul>
  ${d.en ? `<p class="sub">영어 뜻: ${esc(d.en)}</p>` : ""}</section>`;
}
let req = 0, last;
async function showCard(c, w, ctx) {
  const my = ++req, q = new URLSearchParams(ctx);
  last = [c, w, ctx];
  card.hidden = false; document.body.classList.add("open");
  if (!card.innerHTML) card.innerHTML = "<p>찾는 중…</p>";
  try {
    const [cd, wd] = await Promise.all([api(`/api/char?c=${encodeURIComponent(c)}&${q}`), api(`/api/word?w=${encodeURIComponent(w || c)}&${q}`)]);
    if (my !== req) return;
    card.innerHTML = `<button class="x" data-x>닫기</button>${wordHtml(wd)}${charHtml(cd)}`;
    card.scrollTop = 0;
  } catch (e) {
    if (my === req) card.innerHTML = `<button class="x" data-x>닫기</button><p>불러오지 못했습니다: ${esc(e.message)}</p>`;
  }
}
function hideCard() {
  req++; card.hidden = true; card.innerHTML = ""; document.body.classList.remove("open"); $(".sel")?.classList.remove("sel");
}
document.addEventListener("keydown", e => { if (e.key === "Escape") hideCard(); });

function clickChar(i) {
  const line = i.closest("[data-n]"), box = i.closest("[data-work]"), ctx = {};
  if (box) ctx.work = box.dataset.work;
  if (line) {
    const r = document.createRange();
    r.setStart(i.closest(".zh"), 0); r.setEndBefore(i);
    ctx.n = line.dataset.n; ctx.i = [...r.toString()].length;
  } else {
    const tc = i.closest("li,tr")?.querySelector("[data-tc]");
    if (tc) ctx.n = tc.dataset.tc;
  }
  $(".sel")?.classList.remove("sel"); i.classList.add("sel");
  return showCard(i.textContent, i.closest("[data-w]")?.dataset.w, ctx);
}

// 영상 지우기: 링크를 확인하고 한 번 더 물은 뒤 지운다
const gb = n => (n / 1e9).toFixed(1) + "GB";
async function videoCheck(b, box, msg) {
  b.disabled = true; msg.textContent = "링크가 살아 있는지 확인하는 중…";
  let d;
  try { d = await api("/api/video/check?path=" + encodeURIComponent(box.dataset.video)); } finally { b.disabled = false; msg.textContent = ""; }
  const why = [];
  if (d.edited) why.push("직접 편집한 영상이라 링크로는 자막과 맞는 영상을 다시 받을 수 없습니다.");
  if (d.online === "gone") why.push("링크의 영상이 없어져 다시 받을 수 없습니다.");
  if (d.online === "unknown") why.push("링크를 확인하지 못했습니다. 나중에 못 받을 수도 있습니다.");
  msg.innerHTML = `<p>${why.length ? `<b class="warn">${why.join(" ")}</b>` : "링크가 살아 있어 나중에 다시 받을 수 있습니다."}
    ${d.watched ? "" : "아직 ‘봤음’ 표시가 없는 편입니다."}</p>${d.why ? `<p class="sub">${esc(d.why)}</p>` : ""}
    <p><button data-vdelete="${d.safe ? "" : "force"}">${d.safe ? "" : "그래도 "}지우기</button> <button data-vcancel>취소</button></p>`;
}
// 시리즈 전체 지우기: 편마다 확인해서 다시 받을 수 있는 것과 없는 것을 나눠 묻는다
const vname = b => $("a[href^='/w/']:not(.th)", b.closest("li"))?.textContent || b.dataset.video;
function deleted(box, d) {
  $$("[data-vcheck],[data-vplay]", box).forEach(x => x.remove());
  $(".th", box.closest("li") || box)?.remove();
  $(".vmsg", box).textContent = `지웠습니다. ${gb(d.freed)} 확보, 남은 공간 ${gb(d.free)}.`;
}
async function seriesCheck(b, msg) {
  const boxes = $$("[data-video]", b.closest(".show")).filter(x => $("[data-vcheck]", x)), res = new Map(), todo = [...boxes];
  b.disabled = true;
  const show = () => { msg.textContent = `링크가 살아 있는지 확인하는 중… ${res.size}/${boxes.length}`; };
  show();
  await Promise.all([1, 2, 3].map(async () => {
    for (let x; (x = todo.shift());) {
      res.set(x, await api("/api/video/check?path=" + encodeURIComponent(x.dataset.video)).catch(e => ({ error: e.message })));
      show();
    }
  }));
  b.disabled = false;
  const all = boxes.map(x => [x, res.get(x)]), ok = all.filter(([, d]) => d.safe), risky = all.filter(([, d]) => !d.error && !d.safe), skip = all.filter(([, d]) => d.error);
  const total = l => gb(l.reduce((s, [, d]) => s + d.size, 0)), names = l => l.map(([x]) => esc(vname(x))).join(", ");
  const why = d => d.edited ? "편집본" : d.online === "gone" ? "링크 없어짐" : "링크 확인 못 함";
  const unseen = all.filter(([, d]) => !d.error && !d.watched);
  msg.innerHTML = (ok.length ? `<p>나중에 다시 받을 수 있음: ${names(ok)}</p>` : "")
    + (risky.length ? `<p><b class="warn">다시 못 받을 수 있음: ${risky.map(([x, d]) => `${esc(vname(x))} (${why(d)})`).join(", ")}</b></p>` : "")
    + (skip.length ? `<p>지금은 못 지움: ${skip.map(([x, d]) => `${esc(vname(x))} (${esc(d.error)})`).join(", ")}</p>` : "")
    + (unseen.length ? `<p>아직 ‘봤음’ 표시가 없음: ${names(unseen)}</p>` : "")
    + `<p>${ok.length ? `<button data-sdelete="ok">${risky.length ? "다시 받을 수 있는 " : ""}${ok.length}편 지우기 (${total(ok)})</button> ` : ""}`
    + `${risky.length ? `<button data-sdelete="all">그래도 ${ok.length + risky.length}편 모두 지우기 (${total([...ok, ...risky])})</button> ` : ""}<button data-vcancel>취소</button></p>`;
  msg.plan = { ok, all: [...ok, ...risky] };
}
async function seriesDelete(b, box, msg) {
  const list = msg.plan[b.dataset.sdelete], fails = [], btn = $("[data-scheck]", box);
  let n = 0, freed = 0, free;
  btn.disabled = true;
  for (const [i, [x, d]] of list.entries()) {
    msg.textContent = `지우는 중… ${i + 1}/${list.length}`;
    try {
      const r = await api("/api/video/delete", { path: x.dataset.video, force: !d.safe });
      deleted(x, r); n++; freed += r.freed; free = r.free;
    } catch (e) { fails.push(`${vname(x)}: ${e.message}`); }
  }
  msg.textContent = (n ? `${n}편을 지웠습니다. ${gb(freed)} 확보, 남은 공간 ${gb(free)}.` : "지운 것이 없습니다.") + (fails.length ? ` 못 지운 것: ${fails.join(" / ")}` : "");
  const left = $$("[data-vcheck]", box.closest(".show")).length;
  if (left) { btn.textContent = `남은 영상 ${left}편 지우기`; btn.disabled = false; } else btn.remove();
}
async function videoJobs() {
  const boxes = $$("[data-job]").map(x => [x, x.closest("[data-video]")]);
  if (!boxes.length) return;
  const d = await api("/api/video/jobs").catch(() => null);
  for (const [x, box] of d ? boxes : []) {
    const j = d[box.dataset.video];
    if (j?.state === "wait") x.textContent = "앞의 영상을 다 받으면 시작합니다";
    else if (j?.state === "run") x.textContent = `받는 중 ${gb(j.got)}${j.want ? ` / ${gb(j.want)} (${Math.min(99, Math.floor(j.got / j.want * 100))}%)` : ""}`;
    else if (j?.state === "done") x.replaceWith(frag("<button data-vplay>▶ 영상 보기</button>"), " 다 받았습니다");
    else {
      x.replaceWith(frag("<button data-vfetch>다시 받기</button>"));
      $(".vmsg", box).textContent = "받지 못했습니다: " + (j?.error || "서버가 다시 켜졌습니다. 다시 누르면 이어서 받습니다");
    }
  }
  setTimeout(videoJobs, 3000);
}
videoJobs();

// 링크로 새 작품 만들기
let addTimer;
async function addList() {
  const ul = $("#adds");
  clearTimeout(addTimer);
  if (!ul) return;
  const d = await api("/api/add/list").catch(() => null);
  if (d) ul.innerHTML = d.map(x => `<li data-vid="${esc(x.vid)}"><span>${x.work ? `<a href="/w/${x.work}">${esc(x.name)}</a>` : `<a href="${esc(x.url)}" rel="noreferrer" target="_blank">${esc(x.name)}</a>`}</span>
    <span class="${x.state === "stop" || x.state === "ask" ? "warn" : "sub"}">${esc(x.text)}</span> <button data-aopen>세션 열기</button></li>`).join("");
  clearTimeout(addTimer);
  if (!d || d.some(x => x.state === "run" || x.state === "ask")) addTimer = setTimeout(addList, 10000);
}
addList();
$("#add")?.addEventListener("submit", async e => {
  e.preventDefault();
  const b = $("button", e.target), box = $("#links"), msg = $("[data-add] .vmsg");
  if (!box.value.trim()) return box.focus();
  b.disabled = true; msg.textContent = "Claude Code 세션을 여는 중…";
  try {
    const d = await api("/api/add/start", { text: box.value });
    msg.innerHTML = [d.started && `${d.started}편을 시작했습니다.`,
      d.have.length && `이미 있는 작품: ${d.have.map(x => x.work ? `<a href="/w/${x.work}">${esc(x.name)}</a>` : esc(x.name)).join(", ")}`,
      d.busy.length && `이미 만드는 중: ${esc(d.busy.join(", "))}`,
      d.bad.length && `<span class="warn">쓸 수 없는 링크: ${esc(d.bad.join(" "))}</span>`].filter(Boolean).map(x => `<p>${x}</p>`).join("");
    box.value = "";
    addList();
  } catch (err) { msg.textContent = "안 됐습니다: " + err.message; }
  b.disabled = false;
});

document.addEventListener("click", async e => {
  const t = e.target, i = t.closest(".zh i");
  if (i) {
    if (i.closest("summary")) e.preventDefault();   // 제목의 글자를 눌러도 접히지 않게
    return clickChar(i);
  }
  const label = t.textContent;
  try {
    if (t.matches("[data-x]")) hideCard();
    else if (t.matches("[data-k]")) {
      const h = t.closest("[data-word],[data-kw]"), w = h.dataset.word || h.dataset.kw, on = t.getAttribute("aria-pressed") !== "true";
      await api("/api/known", { w, on, work: $("#work")?.textContent });
      mark(w, on);
    } else if (t.matches("[data-show]")) { document.body.classList.toggle("showknown"); hidebar(); }
    else if (t.matches("[data-seed]")) { await api("/api/seed", {}); location.reload(); }
    else if (t.matches("[data-watched]")) await api("/api/watched", { path: t.dataset.watched, on: t.checked });
    else if (t.matches("[data-vplay]")) {
      const box = t.closest("[data-video]"), msg = $(".vmsg", box);
      t.disabled = true; msg.textContent = "IINA 로 여는 중…";
      const d = await api("/api/video/play", { path: box.dataset.video });
      t.disabled = false; msg.textContent = d.sub ? "" : "학습 자막(study.ass)이 아직 없어 영상만 열었습니다.";
    } else if (t.matches("[data-vcheck]")) await videoCheck(t, t.closest("[data-video]"), $(".vmsg", t.closest("[data-video]")));
    else if (t.matches("[data-vcancel]")) t.closest(".vmsg").textContent = "";
    else if (t.matches("[data-vdelete]")) {
      const box = t.closest("[data-video]");
      t.disabled = true;
      deleted(box, await api("/api/video/delete", { path: box.dataset.video, force: t.dataset.vdelete === "force" }));
    } else if (t.matches("[data-scheck]")) await seriesCheck(t, $(".vmsg", t.closest("[data-series]")));
    else if (t.matches("[data-sdelete]")) await seriesDelete(t, t.closest("[data-series]"), t.closest(".vmsg"));
    else if (t.matches("[data-vfetch]")) {
      const box = t.closest("[data-video]");
      t.disabled = true;
      await api("/api/video/fetch", { path: box.dataset.video });
      $(".vmsg", box).textContent = "";
      const idle = !$("[data-job]");
      t.replaceWith(frag("<span data-job>받는 중…</span>"));
      if (idle) videoJobs();
    } else if (t.matches("[data-nfind]")) {
      const box = t.closest("[data-next]"), msg = $(".vmsg", box);
      t.disabled = true; msg.textContent = "작업했던 세션을 찾아 여는 중…";
      const d = await api("/api/next/find", { path: box.dataset.next });
      msg.textContent = { resume: "작업했던 세션에서 이어서 찾고 있습니다.", new: "작업했던 세션이 없어 새 세션에서 찾고 있습니다.",
        handover: `작업했던 세션이 커서(${Math.round(d.tokens / 1000)}k) 새 세션으로 넘기는 중입니다. 새 세션 이름은 ‘세션 열기’에서 볼 수 있습니다.` }[d.mode];
      if (!$("[data-nattach]", box)) t.after(" ", frag("<button data-nattach>세션 열기</button>"));
    } else if (t.matches("[data-nattach]")) await api("/api/next/open", { path: t.closest("[data-next]").dataset.next });
    else if (t.matches("[data-aopen]")) await api("/api/add/open", { vid: t.closest("[data-vid]").dataset.vid });
    else if (t.matches("[data-ai]")) {
      t.disabled = true; t.textContent = "만드는 중…";
      await api("/api/explain", { kind: t.dataset.ai, k: t.dataset.key });
      if (document.contains(t)) await showCard(...last);
    }
  } catch (err) {
    if (t.matches("[data-watched]")) t.checked = !t.checked;
    if (t.matches("[data-ai]")) { t.disabled = false; t.textContent = label; }
    const box = t.closest("[data-video],[data-series],[data-next]");
    if (box) { t.disabled = false; $(".vmsg", box).textContent = "안 됐습니다: " + err.message; return; }
    alert("안 됐습니다: " + err.message);
  }
});
})();
