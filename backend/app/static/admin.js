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

const loaders = { summary: loadSummary, questions: loadQuestions, unanswered: loadUnanswered, nightly: loadNightly };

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

// ------------------------------------------------- soru-cevap kayıtları ve SSS

const Q_PAGE = 50;
let qOffset = 0;
const logsById = new Map();

function sourcesHtml(sources) {
  return sources.length
    ? `<div class="sources">Kaynak: ${sources.map(escapeHtml).join(" · ")}</div>`
    : "";
}

function faqStatusHtml(log) {
  const f = log.faq;
  if (!f) {
    return log.is_answered
      ? `<span class="tag">SSS'de değil</span> Henüz işlenmedi (ör. Groq kotası doluydu); gece görevi ekleyecek.`
      : `<span class="tag">SSS'de değil</span> Cevaplanamadığı için SSS'de gösterilmez; cevap yazarsanız eklenir.`;
  }
  const others = f.ask_count > 1 ? ` · bu başlığa ${f.ask_count} soru bağlı` : "";
  const edited = f.is_manual ? ` · yönetici düzenledi: ${fmtDate(f.edited_at)}` : "";
  return `
    ${f.is_approved ? `<span class="tag ok">SSS'de görünüyor</span>` : `<span class="tag danger">SSS'de gizli</span>`}
    ${f.is_manual ? '<span class="tag ok">Yönetici cevabı</span>' : ""}
    ${f.needs_review ? '<span class="tag danger">Gözden geçirin: belge değişti</span>' : ""}
    ${f.is_stale ? '<span class="tag danger">Bayat: gece görevi yenileyecek</span>' : ""}
    ${others}${edited}`;
}

function faqAnswerHtml(log) {
  const f = log.faq;
  if (!f) return "";
  // Başlık sorudan farklı yazılmışsa veya SSS'deki cevap bu kayıttaki cevaptan farklıysa göster
  const title = f.question !== log.question
    ? `<div class="meta">SSS başlığı: ${escapeHtml(f.question)}</div>` : "";
  const answer = f.answer !== log.answer
    ? `<details><summary>SSS'deki cevap${f.is_manual ? " (yönetici)" : ""}</summary><p class="faq-a">${escapeHtml(f.answer)}</p>${sourcesHtml(f.sources)}</details>`
    : "";
  return title + answer;
}

function logHtml(log) {
  const f = log.faq;
  const canToggle = f || log.is_answered; // cevaplanamayan ve başlığı olmayan soru zaten SSS'de yok
  const hidden = f && !f.is_approved;
  const editLabel = f?.needs_review ? "Gözden geçir" : (!f && !log.is_answered ? "Cevap yaz" : "Cevabı düzenle");
  return `
    <article class="log${hidden ? " hidden-item" : ""}" id="log-${log.id}">
      <div class="log-body">
        <div class="meta">
          <span class="when">${fmtDate(log.created_at)}</span>
          ${log.is_answered ? '<span class="tag">Cevaplandı</span>' : '<span class="tag danger">Cevaplanamadı</span>'}
        </div>
        <div class="log-q">${escapeHtml(log.question)}</div>
        <div class="log-a">${escapeHtml(log.answer)}</div>
        ${sourcesHtml(log.sources)}
        <div class="log-faq">
          <div class="meta">${faqStatusHtml(log)}</div>
          ${faqAnswerHtml(log)}
        </div>
        <form class="faq-edit" hidden>
          <label for="answer-${log.id}">SSS'de gösterilecek cevap</label>
          <textarea id="answer-${log.id}" rows="6" maxlength="4000" required></textarea>
          <div class="actions">
            <button class="btn btn-primary btn-small" type="submit">Kaydet</button>
            <button class="btn btn-outline btn-small" type="button" data-action="cancel">Vazgeç</button>
          </div>
          <p class="error-text" role="alert"></p>
        </form>
      </div>
      <details class="action-menu">
        <summary class="btn btn-outline btn-small">İşlemler</summary>
        <div class="menu" role="menu">
          <button type="button" role="menuitem" data-action="edit">${editLabel}</button>
          ${f?.is_manual ? '<button type="button" role="menuitem" data-action="restore">Botun cevabına dön</button>' : ""}
          ${canToggle ? `<button type="button" role="menuitem" data-action="toggle">${hidden ? "SSS'de göster" : "SSS'de gizle"}</button>` : ""}
        </div>
      </details>
    </article>`;
}

async function loadQuestions(append = false) {
  if (!append) { qOffset = 0; logsById.clear(); }
  const params = new URLSearchParams({
    days: $("q-days").value,
    status: $("q-status").value,
    faq: $("q-faq").value,
    search: $("q-search").value.trim(),
    limit: String(Q_PAGE),
    offset: String(qOffset),
  });
  const data = await api(`/questions?${params}`);
  data.items.forEach((log) => logsById.set(String(log.id), log));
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

// Başlık değişince ona bağlı, ekranda olan bütün soruları yenile
function applyFaq(logId, faq) {
  logsById.get(logId).faq = faq;
  for (const [id, log] of logsById) {
    if (id === logId || log.faq?.id === faq.id) {
      log.faq = faq;
      const el = $(`log-${id}`);
      if (el) el.outerHTML = logHtml(log);
    }
  }
}

// Başlığı varsa onu, yoksa sorudan açılacak başlığı günceller
function saveFaq(log, body) {
  return log.faq
    ? api(`/faq/${log.faq.id}`, { method: "PATCH", body: JSON.stringify(body) })
    : api(`/questions/${log.id}/faq`, { method: "POST", body: JSON.stringify(body) });
}

$("q-filters").addEventListener("submit", (e) => {
  e.preventDefault();
  loadQuestions().catch(showQuestionsError);
});

$("q-more").addEventListener("click", () => loadQuestions(true).catch(showQuestionsError));

$("q-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-action]");
  if (!btn) return;
  const card = btn.closest(".log");
  const id = card.id.slice("log-".length);
  const log = logsById.get(id);
  const form = card.querySelector(".faq-edit");
  const action = btn.dataset.action;
  const menu = btn.closest(".action-menu");
  if (menu) menu.open = false; // seçimden sonra menü kapanır

  if (action === "edit") {
    form.hidden = false;
    // Cevaplanamayan sorunun "hüküm yok" cevabı yerine boş alan
    form.querySelector("textarea").value = log.faq ? log.faq.answer : (log.is_answered ? log.answer : "");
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
    const faq = action === "restore"
      ? await api(`/faq/${log.faq.id}/restore-bot-answer`, { method: "POST" })
      : await saveFaq(log, { is_approved: log.faq ? !log.faq.is_approved : false });
    applyFaq(id, faq);
  } catch (err) {
    btn.disabled = false;
    if (err.message !== "401") alert(err.message);
  }
});

// Aynı anda tek menü açık kalsın; menü dışına tıklayınca kapansın
document.addEventListener("click", (e) => {
  document.querySelectorAll(".action-menu[open]").forEach((m) => {
    if (!m.contains(e.target)) m.open = false;
  });
});

$("q-list").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target.closest(".faq-edit");
  const id = form.closest(".log").id.slice("log-".length);
  const answer = form.querySelector("textarea").value.trim();
  const error = form.querySelector(".error-text");
  if (!answer) { error.textContent = "Cevap boş olamaz."; return; }
  const submit = form.querySelector("button[type=submit]");
  submit.disabled = true;
  try {
    applyFaq(id, await saveFaq(logsById.get(id), { answer }));
  } catch (err) {
    submit.disabled = false;
    if (err.message !== "401") error.textContent = err.message;
  }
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

// -------------------------------------------------------------- gece görevi

const STEP_NAMES = {
  yonerge: "Yönerge", takvim_ve_sablonlar: "Takvim ve şablonlar", sss: "SSS", uyari_epostasi: "Uyarı e-postası",
};

function describeStep(value) {
  if (value && typeof value === "object") {
    return Object.entries(value).map(([k, v]) => `${k}: ${v}`).join(", ");
  }
  return String(value);
}

async function loadEmailStatus() {
  const s = await api("/email-alerts");
  $("email-status").textContent = s.configured
    ? `Gece görevi bir adımda hata verirse uyarı şu adrese gönderilir: ${s.to}`
    : "Kapalı. Hata olursa yalnızca bu ekranda görünür. Açmak için sunucudaki .env dosyasına "
      + "SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD ve ALERT_EMAIL_TO yazıp sunucuyu yeniden başlatın.";
  $("test-email").disabled = !s.configured;
}

$("test-email").addEventListener("click", async () => {
  const btn = $("test-email");
  btn.disabled = true;
  $("email-msg").textContent = "Gönderiliyor…";
  try {
    const r = await api("/email-alerts/test", { method: "POST" });
    $("email-msg").textContent = `Test e-postası gönderildi: ${r.sent_to}. Gelen kutusunu (ve gereksiz klasörünü) kontrol edin.`;
  } catch (err) {
    if (err.message !== "401") $("email-msg").textContent = err.message;
  } finally {
    btn.disabled = false;
  }
});

async function loadNightly() {
  loadEmailStatus().catch((err) => { if (err.message !== "401") $("email-status").textContent = err.message; });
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
