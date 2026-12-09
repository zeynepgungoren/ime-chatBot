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

const loaders = {
  summary: loadSummary, questions: loadQuestions, forwarded: loadForwarded,
  nightly: loadNightly,
};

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

function setForwardBadge(count) {
  const badge = $("fw-badge");
  badge.textContent = count;
  badge.hidden = !count;
}

async function loadSummary() {
  const s = await api("/summary?days=14");
  setForwardBadge(s.forwarded_pending);
  const q = s.questions;
  const rate = q.total ? Math.round((q.answered / q.total) * 100) : 0;
  const run = s.last_nightly_run;
  const stat = (label, value, sub = "", warn = false) =>
    `<div class="stat${warn ? " warn" : ""}"><div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;

  $("stats").innerHTML = [
    stat("Toplam soru", q.total),
    stat("Cevaplanan", `%${rate}`, `${q.answered} soru`),
    stat("Cevaplanamayan", q.unanswered, "Kaynakta karşılığı yok", q.unanswered > 0 && rate < 70),
    stat("Cevap bekleyen", s.forwarded_pending, "Komisyona iletilen soru", s.forwarded_pending > 0),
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
const COMMISSION_SOURCE = "İME Komisyonu cevabı"; // rag_service.COMMISSION_SOURCE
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
      ? `<span class="tag">SSS'de değil</span> Gece görevi bu soruyu bir başlığa ekler.`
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

function logStatusTag(log) {
  const fw = log.forward;
  if (log.faq?.sources.includes(COMMISSION_SOURCE)) return '<span class="tag ok">Danışman cevapladı</span>';
  if (log.is_answered) return '<span class="tag">Cevaplandı</span>';
  if (fw?.status === "cevaplandi" && fw.answer_channel === "eposta") {
    return '<span class="tag ok">Danışman e-postayla cevapladı</span>';
  }
  if (fw?.status === "bekliyor") return '<span class="tag">Cevaplanamadı · danışmana iletildi</span>';
  return '<span class="tag danger">Cevaplanamadı</span>';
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
          ${logStatusTag(log)}
        </div>
        <div class="log-q">${escapeHtml(log.question)}</div>
        <div class="log-a">${escapeHtml(log.answer)}</div>
        ${sourcesHtml(log.sources)}
        <div class="log-faq">
          <div class="meta">${faqStatusHtml(log)}</div>
          ${faqAnswerHtml(log)}
        </div>
        <form class="faq-edit" data-mode="answer" hidden>
          <div class="edit-question">
            <label for="question-${log.id}">SSS'de gösterilecek soru</label>
            <input id="question-${log.id}" type="text" maxlength="500">
            <p class="muted hint">Öğrencinin soru kaydı değişmez; yalnızca SSS'deki başlık değişir.</p>
          </div>
          <div class="edit-answer">
            <label for="answer-${log.id}">SSS'de gösterilecek cevap</label>
            <textarea id="answer-${log.id}" rows="6" maxlength="4000"></textarea>
          </div>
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
          <button type="button" role="menuitem" data-action="edit-question">Soruyu düzenle</button>
          ${f?.is_manual ? '<button type="button" role="menuitem" data-action="restore">Botun cevabına dön</button>' : ""}
          ${canToggle ? `<button type="button" role="menuitem" data-action="toggle">${hidden ? "SSS'de göster" : "SSS'de gizle"}</button>` : ""}
          <button type="button" role="menuitem" class="danger" data-action="delete">Soruyu sil</button>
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
  refreshFaqCards(faq, logId);
}

function refreshFaqCards(faq, alsoLogId = null) {
  for (const [id, log] of logsById) {
    if (id === alsoLogId || log.faq?.id === faq.id) {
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

  if (action === "edit" || action === "edit-question") {
    const mode = action === "edit" ? "answer" : "question";
    form.dataset.mode = mode;
    form.hidden = false;
    form.querySelector(".error-text").textContent = "";
    const input = form.querySelector(mode === "answer" ? "textarea" : "input");
    input.value = mode === "answer"
      // Cevaplanamayan sorunun "hüküm yok" cevabı yerine boş alan
      ? (log.faq ? log.faq.answer : (log.is_answered ? log.answer : ""))
      : (log.faq ? log.faq.question : log.question);
    input.focus();
    return;
  }
  if (action === "delete") {
    if (!confirm("Bu soru kaydı kalıcı olarak silinecek. Bu işlem geri alınamaz.\n\n" +
                 "İsim gibi kişisel veri içeren kayıtlar için kullanın; SSS'de görünmesini " +
                 "istemiyorsanız \"SSS'de gizle\" yeterlidir. Devam edilsin mi?")) return;
    btn.disabled = true;
    try {
      const { faq } = await api(`/questions/${id}`, { method: "DELETE" });
      logsById.delete(id);
      card.remove();
      if (faq) refreshFaqCards(faq);
      $("q-count").textContent = "Soru kaydı silindi.";
    } catch (err) {
      btn.disabled = false;
      if (err.message !== "401") alert(err.message);
    }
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
  const isQuestion = form.dataset.mode === "question";
  const value = form.querySelector(isQuestion ? "input" : "textarea").value.trim();
  const error = form.querySelector(".error-text");
  if (!value) { error.textContent = isQuestion ? "Soru boş olamaz." : "Cevap boş olamaz."; return; }
  const submit = form.querySelector("button[type=submit]");
  submit.disabled = true;
  try {
    applyFaq(id, await saveFaq(logsById.get(id), isQuestion ? { question: value } : { answer: value }));
  } catch (err) {
    submit.disabled = false;
    if (err.message !== "401") error.textContent = err.message;
  }
});

// ------------------------------------------------ danışmana iletilen sorular

const forwardsById = new Map();

function forwardEmailHtml(f) {
  if (f.status === "bekliyor") return f.email ? `E-posta: ${escapeHtml(f.email)}` : "E-posta bırakılmadı";
  if (f.email_sent_at) return `<span class="tag ok">E-posta gönderildi</span> ${fmtDate(f.email_sent_at)}`;
  if (f.email_error) {
    return `<span class="tag danger">E-posta gönderilemedi</span> ${escapeHtml(f.email_error)}
      ${f.email ? '<button type="button" class="btn btn-outline btn-small" data-act="resend">Yeniden gönder</button>' : ""}`;
  }
  return "";
}

function forwardAnswerHtml(f) {
  if (f.status !== "cevaplandi") return "";
  if (f.answer_channel === "eposta") {
    return `
      <div class="log-faq">
        <div class="meta"><span class="tag">Kişisel cevap</span> Yalnızca öğrenciye e-postayla gönderildi;
          SSS'de yayımlanmadı, bot kullanmaz ve metni saklanmaz.</div>
      </div>`;
  }
  const question = f.faq ? f.faq.question : "";
  const answer = f.faq ? f.faq.answer : (f.answer || "");
  return `
    <div class="log-faq">
      <div class="meta"><span class="tag ok">SSS'de yayımlandı</span>${question ? ` Soru: ${escapeHtml(question)}` : ""}</div>
      <p class="faq-a">${escapeHtml(answer)}</p>
    </div>`;
}

function forwardHtml(f) {
  const status = { bekliyor: "Cevap bekliyor", cevaplandi: "Cevaplandı", kapatildi: "Kapatıldı" }[f.status] || f.status;
  const pending = f.status === "bekliyor";
  return `
    <div class="log" data-id="${f.id}">
      <div class="log-body">
        <div class="meta"><span class="when">${fmtDate(f.created_at)}</span>
          <span class="tag${pending ? " danger" : f.status === "cevaplandi" ? " ok" : ""}">${status}</span>
          ${f.answered_at ? `cevap: ${fmtDate(f.answered_at)}` : ""}</div>
        <div class="log-q">${escapeHtml(f.question)}</div>
        <div class="meta fw-email">${forwardEmailHtml(f)}</div>
        ${forwardAnswerHtml(f)}
        <div class="fw-form-slot"></div>
      </div>
      <div class="forward-admin-actions">
        ${pending ? `
          <button type="button" class="btn btn-primary btn-small" data-act="answer">Cevapla</button>
          <button type="button" class="btn btn-outline btn-small" data-act="close">Kapat</button>` : ""}
        <button type="button" class="btn btn-outline btn-small btn-danger" data-act="delete">Sil</button>
      </div>
    </div>`;
}

function answerFormHtml(f) {
  const id = f.id;
  const emailNote = f.email
    ? `Öğrencinin e-postası: ${escapeHtml(f.email)}`
    : "Öğrenci e-posta bırakmadı: bu soru e-postayla cevaplanamaz.";
  return `
    <form class="faq-edit fw-answer">
      <label for="fwa-${id}">Cevap</label>
      <textarea id="fwa-${id}" rows="5" maxlength="4000" required></textarea>
      <label for="fwq-${id}">SSS'de görünecek soru <span class="muted">(yalnızca SSS'de yayımlarken)</span></label>
      <textarea id="fwq-${id}" rows="2" maxlength="500">${escapeHtml(f.question)}</textarea>
      <p class="muted hint">
        <strong>SSS'de yayımla:</strong> herkesin görebileceği genel cevaplar için. Bot aynı soruda bu cevabı kullanır;
        öğrenci e-posta bıraktıysa ona da gönderilir.<br>
        <strong>E-postayla cevapla:</strong> kişisel cevaplar için. Yalnızca öğrenciye gider; SSS'de yayımlanmaz, bot kullanmaz, metni saklanmaz.
        ${escapeHtml(emailNote)}
      </p>
      <div class="actions">
        <button type="submit" class="btn btn-primary btn-small" data-channel="sss">SSS'de yayımla</button>
        <button type="submit" class="btn btn-outline btn-small" data-channel="eposta">E-postayla cevapla</button>
        <button type="button" class="btn btn-outline btn-small" data-act="cancel">Vazgeç</button>
      </div>
      <p class="error-text" role="alert"></p>
    </form>`;
}

async function loadForwarded() {
  const status = $("fw-status").value;
  const items = await api(`/forwarded?status=${encodeURIComponent(status)}`);
  forwardsById.clear();
  items.forEach((f) => forwardsById.set(f.id, f));
  const empty = { bekliyor: "Cevap bekleyen soru yok.", cevaplandi: "Henüz cevaplanan soru yok.", kapatildi: "Kapatılan soru yok." };
  $("fw-list").innerHTML = items.length ? items.map(forwardHtml).join("") : `<p class="muted">${empty[status]}</p>`;
  if (status === "bekliyor") setForwardBadge(items.length);
}

function removeForwardRow(row, wasPending) {
  forwardsById.delete(Number(row.dataset.id));
  row.remove();
  if (wasPending) setForwardBadge(Math.max(0, Number($("fw-badge").textContent || 0) - 1));
}

$("fw-status").addEventListener("change", () => { $("fw-msg").textContent = ""; loadForwarded(); });

$("fw-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-act]");
  if (!btn) return;
  const row = btn.closest(".log");
  const id = Number(row.dataset.id);
  const f = forwardsById.get(id);
  const act = btn.dataset.act;
  $("fw-msg").textContent = "";

  if (act === "answer") {
    const slot = row.querySelector(".fw-form-slot");
    if (slot.innerHTML) { slot.innerHTML = ""; return; } // ikinci tıklama formu kapatır
    slot.innerHTML = answerFormHtml(f);
    slot.querySelector(`#fwa-${id}`).focus();
    return;
  }
  if (act === "cancel") { row.querySelector(".fw-form-slot").innerHTML = ""; return; }

  if (act === "close" && !confirm("Soru cevaplanmadan kapatılsın mı? Öğrenciye bilgi gönderilmez ve e-posta adresi silinir.")) return;
  if (act === "delete" && !confirm(f.faq
    ? "İletilen soru kaydı silinsin mi? SSS'de yayımlanan cevap silinmez; SSS'den kaldırmak için Soru-Cevap Kayıtları'nda \"SSS'de gizle\"yi kullanın."
    : "İletilen soru kalıcı olarak silinsin mi? Öğrenciye bilgi gönderilmez.")) return;

  btn.disabled = true;
  try {
    if (act === "delete") {
      await api(`/forwarded/${id}`, { method: "DELETE" });
      removeForwardRow(row, f.status === "bekliyor");
      $("fw-msg").textContent = "Soru silindi.";
      return;
    }
    const updated = await api(`/forwarded/${id}/${act === "close" ? "close" : "resend-email"}`, { method: "POST" });
    if (act === "close") {
      removeForwardRow(row, true);
      $("fw-msg").textContent = "Soru kapatıldı.";
    } else {
      forwardsById.set(id, updated);
      row.outerHTML = forwardHtml(updated);
    }
  } catch (err) {
    btn.disabled = false;
    if (err.message !== "401") $("fw-msg").textContent = err.message;
  }
});

$("fw-list").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target.closest("form.fw-answer");
  if (!form) return;
  const row = form.closest(".log");
  const id = Number(row.dataset.id);
  const f = forwardsById.get(id);
  const channel = e.submitter?.dataset.channel || "sss";
  const answer = form.querySelector(`#fwa-${id}`).value.trim();
  const question = form.querySelector(`#fwq-${id}`).value.trim();
  const error = form.querySelector(".error-text");
  error.textContent = "";
  if (!answer) { error.textContent = "Cevap boş olamaz."; return; }
  if (channel === "eposta" && !f.email) {
    error.textContent = "Öğrenci e-posta adresi bırakmadığı için cevap gönderilmedi. Cevabı SSS'de yayımlayabilir veya soruyu silebilirsiniz.";
    return;
  }
  if (channel === "sss" && !question) { error.textContent = "SSS'de görünecek soru boş olamaz."; return; }

  const buttons = form.querySelectorAll('[type="submit"]');
  buttons.forEach((b) => { b.disabled = true; });
  try {
    const updated = await api(`/forwarded/${id}/answer`, {
      method: "POST", body: JSON.stringify({ answer, question, channel }),
    });
    removeForwardRow(row, true);
    $("fw-msg").textContent = channel === "eposta"
      ? "Cevap öğrenciye e-postayla gönderildi (SSS'de yayımlanmadı)."
      : updated.email_sent_at
      ? "Cevap SSS'de yayımlandı ve öğrenciye e-postayla gönderildi."
      : !updated.email_error
      ? "Cevap SSS'de yayımlandı. (Öğrenci e-posta bırakmadığı için e-posta gönderilmedi.)"
      : `Cevap SSS'de yayımlandı. E-posta gönderilemedi: ${updated.email_error}. "Cevaplanan" listesinden yeniden deneyebilirsiniz.`;
  } catch (err) {
    buttons.forEach((b) => { b.disabled = false; });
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
