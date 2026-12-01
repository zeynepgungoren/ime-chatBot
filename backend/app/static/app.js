"use strict";

const MAX_HISTORY_TURNS = 3; // Takip soruları için sunucuya gönderilen son soru-cevap sayısı

const els = {
  messages: document.getElementById("messages"),
  chat: document.querySelector(".chat"),
  form: document.getElementById("ask-form"),
  input: document.getElementById("question"),
  send: document.getElementById("send"),
  counter: document.getElementById("counter"),
  faqOpen: document.getElementById("faq-open"),
  faqPanel: document.getElementById("faq-panel"),
  faqClose: document.getElementById("faq-close"),
  faqSearch: document.getElementById("faq-search"),
  faqFilters: document.getElementById("faq-filters"),
  faqSort: document.getElementById("faq-sort"),
  faqList: document.getElementById("faq-list"),
  faqStatus: document.getElementById("faq-status"),
};

const history = []; // [{question, answer}]

// ------------------------------------------------------------ metin işleme

function escapeHtml(text) {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/** Dil modelinin ve öğrencilerin metnini güvenle HTML'e çevirir:
 *  önce her şey kaçırılır, sonra yalnızca **kalın**, bağlantı ve "- " listeleri işlenir. */
function renderRichText(text) {
  const inline = (line) =>
    escapeHtml(line)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/https?:\/\/[^\s<)"']+[^\s<)"'.,;:!?]/g,
        (url) => `<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`);

  const html = [];
  let list = null;
  for (const raw of text.trim().split(/\n/)) {
    const line = raw.trim();
    const bullet = line.match(/^[-•*]\s+(.*)$/);
    if (bullet) {
      list = list || [];
      list.push(`<li>${inline(bullet[1])}</li>`);
      continue;
    }
    if (list) { html.push(`<ul>${list.join("")}</ul>`); list = null; }
    if (line) html.push(`<p>${inline(line)}</p>`);
  }
  if (list) html.push(`<ul>${list.join("")}</ul>`);
  return html.join("");
}

// ------------------------------------------------------------------ sohbet

function scrollToBottom() {
  els.chat.scrollTop = els.chat.scrollHeight;
}

function addMessage(role, html) {
  const li = document.createElement("li");
  li.className = `msg ${role}`;
  li.innerHTML = `<div class="bubble">${html}</div>`;
  els.messages.appendChild(li);
  scrollToBottom();
  return li;
}

function templatesHtml(templates) {
  if (!templates || !templates.length) return "";
  const items = templates.map((t) => `
    <a class="template" href="${escapeHtml(t.file_path)}" target="_blank" rel="noopener noreferrer">
      <span class="fmt">${escapeHtml(t.file_format)}</span>
      <span>${escapeHtml(t.name)}</span>
    </a>`).join("");
  return `<div class="templates" aria-label="İlgili belgeler">${items}</div>`;
}

/** Asistan yanıt veremediğinde gösterilen benzer SSS başlıkları (açılır soru-cevap). */
function suggestionsHtml(suggestions) {
  if (!suggestions.length) return "";
  const items = suggestions.map((f) => `
    <details class="faq-item">
      <summary><span class="faq-q">${escapeHtml(f.question)}</span></summary>
      <div class="faq-a">
        ${f.is_manual ? '<span class="badge">Yetkili cevabı</span>' : ""}
        ${renderRichText(f.answer)}
      </div>
    </details>`).join("");
  return `<div class="suggestions" aria-label="Benzer, daha önce sorulmuş sorular">${items}</div>`;
}

function errorText(status) {
  if (status === 429) return "Çok sık soru gönderildi. Lütfen biraz bekleyip tekrar deneyin.";
  if (status === 503) return "Asistan şu anda yoğun. Lütfen birkaç dakika sonra tekrar deneyin.";
  if (status === 422 || status === 400) return "Soru gönderilemedi. Lütfen sorunuzu kontrol edin (en fazla 500 karakter).";
  return "Bir hata oluştu. Lütfen daha sonra tekrar deneyin.";
}

async function ask(question) {
  addMessage("user", `<p>${escapeHtml(question)}</p>`);
  const pending = addMessage("bot", '<span class="typing" aria-label="Yanıt hazırlanıyor"><span></span><span></span><span></span></span>');
  setBusy(true);

  try {
    const res = await fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, history: history.slice(-MAX_HISTORY_TURNS) }),
    });
    if (!res.ok) {
      let body = {};
      try { body = await res.json(); } catch { /* yoksay */ }
      const detail = typeof body.detail === "string" && body.detail ? body.detail : errorText(res.status);
      const suggestions = Array.isArray(body.suggestions) ? body.suggestions : [];
      // Öneriler varsa hata gibi değil, yardımcı bir mesaj gibi gösterilir
      if (!suggestions.length) pending.classList.add("error");
      pending.querySelector(".bubble").innerHTML =
        `<p class="${suggestions.length ? "notice" : ""}">${escapeHtml(detail)}</p>` + suggestionsHtml(suggestions);
      return;
    }
    const data = await res.json();
    pending.querySelector(".bubble").innerHTML = renderRichText(data.answer) + templatesHtml(data.templates);
    history.push({ question, answer: data.answer });
  } catch {
    pending.classList.add("error");
    pending.querySelector(".bubble").innerHTML = "<p>Sunucuya ulaşılamadı. İnternet bağlantınızı kontrol edin.</p>";
  } finally {
    setBusy(false);
    scrollToBottom();
  }
}

function setBusy(busy) {
  els.send.disabled = busy;
  els.input.disabled = busy;
  if (!busy) els.input.focus();
}

function autoResize() {
  els.input.style.height = "auto";
  els.input.style.height = `${Math.min(els.input.scrollHeight, 160)}px`;
  els.counter.textContent = `${els.input.value.length}/500`;
}

els.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const question = els.input.value.trim();
  if (!question || els.send.disabled) return;
  els.input.value = "";
  autoResize();
  ask(question);
});

els.input.addEventListener("input", autoResize);
els.input.addEventListener("keydown", (e) => {
  // Enter gönderir, Shift+Enter yeni satır
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    els.form.requestSubmit();
  }
});

// Cevap beklenirken örnek sorular ikinci bir istek göndermesin
document.querySelectorAll(".examples .chip").forEach((chip) =>
  chip.addEventListener("click", () => { if (!els.send.disabled) ask(chip.textContent.trim()); }));

// --------------------------------------------------------------------- SSS

// Konu grupları (sunucudaki faq_service.TOPICS ile aynı sırada); listede olmayan
// bir konu gelirse sona eklenir
const CATEGORIES = [
  "Tümü", "Başvuru ve Kontenjan", "Takvim ve Tarihler", "İşletme", "Devamsızlık", "Raporlar ve Belgeler", "Diğer",
];
let faqItems = [];
let faqCategory = "Tümü";
let faqSort = "count"; // "count": en çok sorulan, "recent": en son sorulan
let lastFocus = null;

function normalize(text) {
  return text.toLocaleLowerCase("tr-TR").normalize("NFD").replace(/[̀-ͯ]/g, "");
}

// Sunucu tarihleri UTC olarak, saat dilimi bilgisi olmadan gönderir
const askedAt = (f) => (f.last_asked_at ? Date.parse(`${f.last_asked_at}Z`) : 0);

const SORTS = {
  count: (a, b) => b.ask_count - a.ask_count || askedAt(b) - askedAt(a),
  recent: (a, b) => askedAt(b) - askedAt(a),
};

function askedLabel(f) {
  if (!f.last_asked_at) return "";
  const date = new Date(askedAt(f));
  const days = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(date).setHours(0, 0, 0, 0)) / 86400000);
  if (days <= 0) return "bugün soruldu";
  if (days === 1) return "dün soruldu";
  return `${date.toLocaleDateString("tr-TR", { day: "numeric", month: "long" })} soruldu`;
}

function renderSort() {
  els.faqSort.querySelectorAll("[data-sort]").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.sort === faqSort)));
}

function renderFaq() {
  const query = normalize(els.faqSearch.value.trim());
  const visible = faqItems.filter((f) =>
    (faqCategory === "Tümü" || f.category === faqCategory) &&
    (!query || normalize(`${f.question} ${f.answer}`).includes(query)))
    .sort(SORTS[faqSort]);

  els.faqStatus.textContent = faqItems.length
    ? `${visible.length} soru gösteriliyor`
    : "Henüz sorulmuş soru yok. Cevaplanan sorular sorulduktan hemen sonra burada görünür.";

  els.faqList.innerHTML = visible.map((f) => `
    <details class="faq-item">
      <summary>
        <span class="faq-q">${escapeHtml(f.question)}</span>
        <span class="faq-meta">${faqSort === "recent" ? askedLabel(f) : `${f.ask_count} kez soruldu`}</span>
      </summary>
      <div class="faq-a">
        <span class="badge">${escapeHtml(f.category)}</span>
        ${f.is_manual ? '<span class="badge">Yetkili cevabı</span>' : ""}
        ${renderRichText(f.answer)}
      </div>
    </details>`).join("");
}

function renderFilters() {
  const present = new Set(faqItems.map((f) => f.category));
  const extra = [...present].filter((c) => !CATEGORIES.includes(c));
  els.faqFilters.innerHTML = [...CATEGORIES, ...extra]
    .filter((c) => c === "Tümü" || present.has(c))
    .map((c) => `<button type="button" class="chip" aria-pressed="${c === faqCategory}" data-cat="${escapeHtml(c)}">${escapeHtml(c)}</button>`)
    .join("");
}

async function openFaq() {
  lastFocus = document.activeElement;
  els.faqPanel.hidden = false;
  els.faqClose.focus();
  els.faqStatus.textContent = "Yükleniyor…";
  els.faqList.innerHTML = "";
  try {
    const res = await fetch("/faq");
    if (!res.ok) throw new Error(String(res.status));
    faqItems = await res.json();
    renderFilters();
    renderFaq();
  } catch {
    els.faqStatus.textContent = "Sorular yüklenemedi. Lütfen daha sonra tekrar deneyin.";
  }
}

function closeFaq() {
  els.faqPanel.hidden = true;
  if (lastFocus) lastFocus.focus();
}

els.faqOpen.addEventListener("click", openFaq);
els.faqClose.addEventListener("click", closeFaq);
els.faqPanel.addEventListener("click", (e) => { if (e.target === els.faqPanel) closeFaq(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !els.faqPanel.hidden) closeFaq(); });
els.faqSearch.addEventListener("input", renderFaq);
els.faqSort.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-sort]");
  if (!btn) return;
  faqSort = btn.dataset.sort;
  renderSort();
  renderFaq();
});
els.faqFilters.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-cat]");
  if (!btn) return;
  faqCategory = btn.dataset.cat;
  renderFilters();
  renderFaq();
});
