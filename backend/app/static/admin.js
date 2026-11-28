"use strict";

const TOKEN_KEY = "ime-admin-token"; // Yalnızca bu sekme için (sessionStorage)
const $ = (id) => document.getElementById(id);

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function fmtDate(iso) {
  if (!iso) return "—";
  // Sunucu UTC kaydeder (saat dilimi bilgisi olmadan)
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  return d.toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" });
}

async function api(path, options = {}) {
  const res = await fetch(`/admin/api${path}`, {
    ...options,
    headers: {
      Authorization: `Bearer ${sessionStorage.getItem(TOKEN_KEY) || ""}`,
      ...(options.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (res.status === 401) { logout("Oturum geçersiz, tekrar giriş yapın."); throw new Error("401"); }
  if (!res.ok) {
    let detail = `Hata ${res.status}`;
    try { detail = (await res.json()).detail || detail; } catch { /* yoksay */ }
    throw new Error(detail);
  }
  return res.json();
}

// ------------------------------------------------------------------- giriş

function logout(message = "") {
  sessionStorage.removeItem(TOKEN_KEY);
  $("app").hidden = true;
  $("logout").hidden = true;
  $("login").hidden = false;
  $("login-error").textContent = message;
}

$("login").addEventListener("submit", async (e) => {
  e.preventDefault();
  sessionStorage.setItem(TOKEN_KEY, $("token").value.trim());
  $("login-error").textContent = "";
  try {
    await api("/summary");
    $("token").value = "";
    $("login").hidden = true;
    $("app").hidden = false;
    $("logout").hidden = false;
    showTab(initialTab());
  } catch (err) {
    if (err.message !== "401") $("login-error").textContent = err.message;
  }
});

$("logout").addEventListener("click", () => logout());

// ------------------------------------------------------------------ sekmeler

const loaders = { summary: loadSummary, questions: loadQuestions, unanswered: loadUnanswered, faq: loadFaq, nightly: loadNightly };

function initialTab() {
  const name = location.hash.slice(1);
  return name in loaders ? name : "summary";
}

function showTab(name) {
  history.replaceState(null, "", `#${name}`);
  document.querySelectorAll("[role=tab]").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.tab === name)));
  document.querySelectorAll(".tab").forEach((s) => { s.hidden = s.id !== `tab-${name}`; });
  return loaders[name]().catch((err) => {
    if (err.message !== "401") document.querySelector(`#tab-${name}`).insertAdjacentHTML(
      "afterbegin", `<p class="error-text">${escapeHtml(err.message)}</p>`);
  });
}

document.querySelectorAll("[role=tab]").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));

// -------------------------------------------------------------------- özet

async function loadSummary() {
  const s = await api("/summary?days=14");
  const q = s.questions;
  const rate = q.total ? Math.round((q.answered / q.total) * 100) : 0;
  const run = s.last_nightly_run;
  const stat = (label, value, sub = "", warn = false) =>
    `<div class="stat${warn ? " warn" : ""}"><div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;

  $("stats").innerHTML = [
    stat("Toplam soru", q.total),
    stat("Cevaplanan", `%${rate}`, `${q.answered} soru`),
    stat("Cevaplanamayan", q.unanswered, "Kaynakta karşılığı yok", q.unanswered > 0 && rate < 70),
    stat("SSS başlığı", s.faq.total, s.faq.hidden ? `${s.faq.hidden} gizli` : "hepsi görünür"),
    stat("Son gece görevi", run ? (run.has_error ? "Hatalı" : "Başarılı") : "—",
      run ? fmtDate(run.started_at) : "henüz çalışmadı", run?.has_error),
  ].join("");

  $("daily").innerHTML = `
    <thead><tr><th>Tarih</th><th class="num">Toplam</th><th class="num">Cevaplanan</th><th class="num">Cevaplanamayan</th></tr></thead>
    <tbody>${s.daily.slice().reverse().map((d) => `
      <tr><td>${new Date(d.date).toLocaleDateString("tr-TR", { weekday: "short", day: "numeric", month: "short" })}</td>
      <td class="num">${d.total}</td><td class="num">${d.answered}</td><td class="num">${d.unanswered}</td></tr>`).join("")}
    </tbody>`;
}

// ------------------------------------------------------- soru-cevap kayıtları

const Q_PAGE = 50;
let qOffset = 0;

function sourcesHtml(sources) {
  return sources.length
    ? `<div class="sources">Kaynak: ${sources.map(escapeHtml).join(" · ")}</div>`
    : "";
}

function logHtml(log) {
  const faq = log.faq;
  const faqLine = faq
    ? `<div class="meta">SSS başlığı: ${escapeHtml(faq.question)}
         ${faq.is_manual ? '<span class="tag ok">Yönetici cevabı</span>' : ""}
         <button class="link-btn" type="button" data-faq="${faq.id}">${faq.is_manual ? "Başlığa git" : "Başlıkta düzelt"}</button></div>`
    : "";
  return `
    <article class="log">
      <div class="meta">
        <span class="when">${fmtDate(log.created_at)}</span>
        ${log.is_answered ? '<span class="tag">Cevaplandı</span>' : '<span class="tag danger">Cevaplanamadı</span>'}
      </div>
      <div class="log-q">${escapeHtml(log.question)}</div>
      <div class="log-a">${escapeHtml(log.answer)}</div>
      ${sourcesHtml(log.sources)}
      ${faqLine}
    </article>`;
}

async function loadQuestions(append = false) {
  if (!append) qOffset = 0;
  const params = new URLSearchParams({
    days: $("q-days").value,
    status: $("q-status").value,
    search: $("q-search").value.trim(),
    limit: String(Q_PAGE),
    offset: String(qOffset),
  });
  const data = await api(`/questions?${params}`);
  const html = data.items.map(logHtml).join("");
  if (append) $("q-list").insertAdjacentHTML("beforeend", html);
  else $("q-list").innerHTML = html || '<p class="muted">Bu filtreye uyan soru yok.</p>';
  qOffset += data.items.length;
  $("q-count").textContent = data.total ? `${data.total} sorudan ${qOffset} tanesi gösteriliyor.` : "";
  $("q-more").hidden = qOffset >= data.total;
}

function showQuestionsError(err) {
  if (err.message !== "401") $("q-count").textContent = err.message;
}

$("q-filters").addEventListener("submit", (e) => {
  e.preventDefault();
  loadQuestions().catch(showQuestionsError);
});

$("q-more").addEventListener("click", () => loadQuestions(true).catch(showQuestionsError));

$("q-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-faq]");
  if (!btn) return;
  await showTab("faq");
  const row = $(`faq-${btn.dataset.faq}`);
  if (!row) return;
  row.scrollIntoView({ behavior: "smooth", block: "center" });
  row.classList.add("highlight");
  setTimeout(() => row.classList.remove("highlight"), 2000);
});

// ------------------------------------------------------- cevaplanamayanlar

async function loadUnanswered() {
  const rows = await api("/unanswered?days=30");
  $("unanswered").innerHTML = rows.length ? `
    <thead><tr><th>Soru</th><th class="num">Sayı</th><th>Son sorulma</th></tr></thead>
    <tbody>${rows.map((r) => `
      <tr><td>${escapeHtml(r.question)}</td><td class="num">${r.count}</td><td class="when">${fmtDate(r.last_asked_at)}</td></tr>`).join("")}
    </tbody>` : '<tbody><tr><td class="muted">Son 30 günde cevaplanamayan soru yok.</td></tr></tbody>';
}

// ---------------------------------------------------------------------- SSS

let faqById = new Map();

function faqRowHtml(f) {
  return `
    <div class="faq-row${f.is_approved ? "" : " hidden-item"}" id="faq-${f.id}">
      <div class="faq-body">
        <div class="faq-q">${escapeHtml(f.question)}</div>
        <div class="meta">
          <span class="tag">${escapeHtml(f.category)}</span>
          ${f.is_approved ? "" : '<span class="tag danger">Gizli</span>'}
          ${f.is_stale ? '<span class="tag danger">Bayat</span>' : ""}
          ${f.is_manual ? '<span class="tag ok">Yönetici cevabı</span>' : ""}
          ${f.needs_review ? '<span class="tag danger">Gözden geçirin: belge değişti</span>' : ""}
          ${f.ask_count} kez soruldu ·
          ${f.is_manual ? `yönetici düzenledi: ${fmtDate(f.edited_at)}` : `cevap güncellendi: ${fmtDate(f.updated_at)}`}
        </div>
        <details><summary>Cevabı göster</summary><p class="faq-a">${escapeHtml(f.answer)}</p>${sourcesHtml(f.sources)}</details>
        <form class="faq-edit" data-id="${f.id}" hidden>
          <label for="answer-${f.id}">Yönetici cevabı</label>
          <textarea id="answer-${f.id}" rows="6" maxlength="4000" required></textarea>
          <div class="actions">
            <button class="btn btn-primary btn-small" type="submit">Kaydet</button>
            <button class="btn btn-outline btn-small" type="button" data-action="cancel">Vazgeç</button>
          </div>
          <p class="error-text" role="alert"></p>
        </form>
      </div>
      <div class="faq-actions">
        <button class="btn btn-outline btn-small" type="button" data-action="edit">
          ${f.needs_review ? "Gözden geçir" : "Cevabı düzenle"}
        </button>
        ${f.is_manual ? '<button class="btn btn-outline btn-small" type="button" data-action="restore">Botun cevabına dön</button>' : ""}
        <button class="btn btn-outline btn-small" type="button" data-action="toggle">
          ${f.is_approved ? "Gizle" : "Göster"}
        </button>
      </div>
    </div>`;
}

async function loadFaq() {
  const items = await api("/faq");
  faqById = new Map(items.map((f) => [String(f.id), f]));
  $("faq-admin").innerHTML = items.length ? items.map(faqRowHtml).join("")
    : '<p class="muted">Henüz SSS başlığı yok. Gece görevi sorulardan oluşturur.</p>';
}

function replaceFaqRow(item) {
  faqById.set(String(item.id), item);
  $(`faq-${item.id}`).outerHTML = faqRowHtml(item);
}

$("faq-admin").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-action]");
  if (!btn) return;
  const row = btn.closest(".faq-row");
  const form = row.querySelector(".faq-edit");
  const id = row.id.slice("faq-".length);
  const item = faqById.get(id);
  const action = btn.dataset.action;

  if (action === "edit") {
    form.hidden = false;
    form.querySelector("textarea").value = item.answer;
    form.querySelector("textarea").focus();
    return;
  }
  if (action === "cancel") {
    form.hidden = true;
    form.querySelector(".error-text").textContent = "";
    return;
  }
  if (action === "restore" &&
      !confirm("Yönetici cevabı silinecek ve cevap güncel belgelerden yeniden üretilecek. Devam edilsin mi?")) {
    return;
  }

  btn.disabled = true;
  try {
    const updated = action === "restore"
      ? await api(`/faq/${id}/restore-bot-answer`, { method: "POST" })
      : await api(`/faq/${id}`, { method: "PATCH", body: JSON.stringify({ is_approved: !item.is_approved }) });
    replaceFaqRow(updated);
  } catch (err) {
    btn.disabled = false;
    if (err.message !== "401") alert(err.message);
  }
});

$("faq-admin").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target.closest(".faq-edit");
  const answer = form.querySelector("textarea").value.trim();
  const error = form.querySelector(".error-text");
  if (!answer) { error.textContent = "Cevap boş olamaz."; return; }
  const submit = form.querySelector("button[type=submit]");
  submit.disabled = true;
  try {
    replaceFaqRow(await api(`/faq/${form.dataset.id}`, { method: "PATCH", body: JSON.stringify({ answer }) }));
  } catch (err) {
    submit.disabled = false;
    if (err.message !== "401") error.textContent = err.message;
  }
});

// -------------------------------------------------------------- gece görevi

const STEP_NAMES = { yonerge: "Yönerge", takvim_ve_sablonlar: "Takvim ve şablonlar", sss: "SSS" };

function describeStep(value) {
  if (value && typeof value === "object") {
    return Object.entries(value).map(([k, v]) => `${k}: ${v}`).join(", ");
  }
  return String(value);
}

async function loadNightly() {
  const runs = await api("/nightly-runs?limit=20");
  $("runs").innerHTML = runs.length ? runs.map((r) => `
    <div class="run${r.has_error ? " error" : ""}">
      <strong>${fmtDate(r.started_at)}</strong>
      <span class="tag${r.has_error ? " danger" : ""}">${r.has_error ? "Hatalı" : "Başarılı"}</span>
      <span class="tag">${r.trigger === "elle" ? "Elle" : "Zamanlayıcı"}</span>
      <pre>${escapeHtml(Object.entries(r.report || {}).map(([k, v]) => `${STEP_NAMES[k] || k}: ${describeStep(v)}`).join("\n"))}</pre>
    </div>`).join("") : '<p class="muted">Gece görevi henüz hiç çalışmadı.</p>';
}

$("run-nightly").addEventListener("click", async () => {
  const btn = $("run-nightly");
  btn.disabled = true;
  $("nightly-msg").textContent = "";
  try {
    await api("/nightly/run", { method: "POST" });
    $("nightly-msg").textContent = "Görev başlatıldı. Birkaç dakika sonra bu sayfayı yenileyin.";
  } catch (err) {
    if (err.message !== "401") $("nightly-msg").textContent = err.message;
  } finally {
    setTimeout(() => { btn.disabled = false; }, 5000);
  }
});

// Aynı sekmede daha önce giriş yapıldıysa doğrudan aç
if (sessionStorage.getItem(TOKEN_KEY)) {
  api("/summary").then(() => {
    $("login").hidden = true; $("app").hidden = false; $("logout").hidden = false; showTab(initialTab());
  }).catch(() => {});
}
