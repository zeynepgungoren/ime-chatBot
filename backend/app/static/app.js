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
  faqList: document.getElementById("faq-list"),
  faqStatus: document.getElementById("faq-status"),
};

const history = []; // [{question, answer}]
let busy = false; // Cevap beklenirken yeni soru gönderilmez

// Tarayıcıyı tanıtan kimlik: bütün sekmelerde ortak (localStorage). Sunucu, bir
// sorusu cevaplanırken aynı kimlikten gelen yeni soruyu reddeder (ör. ikinci sekme).
function clientId() {
  const KEY = "ime-client-id";
  try {
    let id = localStorage.getItem(KEY);
    if (!id) {
      id = crypto.randomUUID();
      localStorage.setItem(KEY, id);
    }
    return id;
  } catch {
    return ""; // Depolama kapalıysa sunucu IP'ye göre karar verir
  }
}
const CLIENT_ID = clientId();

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
 *  önce her şey kaçırılır, sonra yalnızca **kalın**, bağlantı, madde işaretli
 *  ("- ", "• ", "● ") ve numaralı ("1. ", "2) ") listeler işlenir. */
function renderRichText(text) {
  const inline = (line) =>
    escapeHtml(line)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/https?:\/\/[^\s<)"']+[^\s<)"'.,;:!?]/g,
        (url) => `<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`);

  const html = [];
  let list = null; // {tag: "ul" | "ol", start, items}
  const closeList = () => {
    if (!list) return;
    const start = list.tag === "ol" && list.start !== 1 ? ` start="${list.start}"` : "";
    html.push(`<${list.tag}${start}>${list.items.join("")}</${list.tag}>`);
    list = null;
  };
  for (const raw of text.trim().split(/\n/)) {
    const line = raw.trim();
    const bullet = line.match(/^[-•●*]\s+(.*)$/);
    const numbered = line.match(/^(\d{1,2})[.)]\s+(.*)$/);
    if (bullet || numbered) {
      const tag = bullet ? "ul" : "ol";
      if (list && list.tag !== tag) closeList();
      list = list || { tag, start: numbered ? Number(numbered[1]) : 1, items: [] };
      list.items.push(`<li>${inline(bullet ? bullet[1] : numbered[2])}</li>`);
      continue;
    }
    if (!line) continue; // maddeler arasındaki boş satır listeyi bölmesin
    closeList();
    html.push(`<p>${inline(line)}</p>`);
  }
  closeList();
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
  return `<div class="suggestions" aria-label="Benzer sıkça sorulan sorular">${items}</div>`;
}

function errorText(status) {
  if (status === 409) return "Önceki sorunuz hâlâ cevaplanıyor. Cevap geldikten sonra yeni soru sorabilirsiniz.";
  if (status === 429) return "Çok sık soru gönderildi. Lütfen biraz bekleyip tekrar deneyin.";
  if (status === 503) return "Asistan şu anda yoğun. Lütfen birkaç dakika sonra tekrar deneyin.";
  if (status === 422 || status === 400) return "Soru gönderilemedi. Lütfen sorunuzu kontrol edin (en fazla 500 karakter).";
  return "Bir hata oluştu. Lütfen daha sonra tekrar deneyin.";
}

async function ask(question) {
  if (busy) return;
  setBusy(true);
  expireForwardPrompts();
  addMessage("user", `<p>${escapeHtml(question)}</p>`);
  const pending = addMessage("bot", '<span class="typing" aria-label="Yanıt hazırlanıyor"><span></span><span></span><span></span></span>');

  try {
    const res = await fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(CLIENT_ID && { "X-Client-Id": CLIENT_ID }) },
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
    const bubble = pending.querySelector(".bubble");
    bubble.innerHTML = renderRichText(data.answer) + templatesHtml(data.templates);
    if (data.forward) bubble.appendChild(forwardBox(data.forward));
    history.push({ question, answer: data.answer });
  } catch {
    pending.classList.add("error");
    pending.querySelector(".bubble").innerHTML = "<p>Sunucuya ulaşılamadı. İnternet bağlantınızı kontrol edin.</p>";
  } finally {
    setBusy(false);
    scrollToBottom();
  }
}

function setBusy(value) {
  busy = value;
  els.send.disabled = value;
  els.input.disabled = value;
  document.querySelectorAll(".examples .chip").forEach((chip) => { chip.disabled = value; });
  if (!value) els.input.focus();
}

function autoResize() {
  els.input.style.height = "auto";
  els.input.style.height = `${Math.min(els.input.scrollHeight, 160)}px`;
  els.counter.textContent = `${els.input.value.length}/500`;
}

els.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const question = els.input.value.trim();
  if (!question || busy) return;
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
  chip.addEventListener("click", () => ask(chip.textContent.trim())));

// ------------------------------------------------------- Danışmana iletme

/** POST yardımcısı: {ok, body}; ağ hatasında ok=false ve bağlantı mesajı. */
async function postJson(url, data) {
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    let body = {};
    try { body = await res.json(); } catch { /* yoksay */ }
    return { ok: res.ok, body };
  } catch {
    return { ok: false, body: { detail: "Sunucuya ulaşılamadı. İnternet bağlantınızı kontrol edin." } };
  }
}

const NOT_FORWARDED = '<p class="forward-done muted">Soru iletilmedi.</p>';

/** Botun cevaplayamadığı soruda gösterilir: "danışmana iletilsin mi?". Evet denirse
 *  önce (isteğe bağlı) e-posta sorulur; soru ancak bu adımda gönder denince iletilir.
 *  forward = {question, token} (sunucunun imzaladığı soru). */
function forwardBox(forward) {
  const box = document.createElement("div");
  box.className = "forward";
  box.dataset.state = "ask"; // ask: iletilsin mi; email: e-posta adımı; sending; done
  box.innerHTML = `
    <p class="forward-ask">Bu soruyu İME danışmanına iletmemizi ister misiniz?</p>
    <div class="forward-actions">
      <button type="button" class="btn btn-primary btn-small" data-act="yes">Evet, ilet</button>
      <button type="button" class="btn btn-outline btn-small" data-act="no">Hayır</button>
    </div>`;

  box.querySelector('[data-act="no"]').addEventListener("click", () => {
    box.dataset.state = "done";
    box.innerHTML = NOT_FORWARDED;
  });
  box.querySelector('[data-act="yes"]').addEventListener("click", () => {
    if (box.dataset.state === "ask") showEmailStep(box, forward);
  });
  return box;
}

/** "Evet, ilet"ten sonra: cevabın gönderileceği e-posta (isteğe bağlı), ardından iletme. */
function showEmailStep(box, forward) {
  box.dataset.state = "email";
  const inputId = `fw-${Date.now()}`;
  box.innerHTML = `
    <form class="forward-form" novalidate>
      <label for="${inputId}">Cevap geldiğinde e-postayla haber almak ister misiniz? <span class="muted">(isteğe bağlı)</span></label>
      <input id="${inputId}" type="email" maxlength="254" autocomplete="email" placeholder="ornek@ogr.balikesir.edu.tr">
      <p class="forward-note">E-posta adresiniz yalnızca bu sorunun cevabını size iletmek için
        kullanılır ve cevap gönderildikten sonra silinir.</p>
      <div class="forward-actions">
        <button type="submit" class="btn btn-primary btn-small">Soruyu ilet</button>
        <button type="button" class="btn btn-outline btn-small" data-act="no-email">E-posta vermeden ilet</button>
        <button type="button" class="btn btn-outline btn-small" data-act="cancel">Vazgeç</button>
      </div>
      <p class="forward-error" role="alert"></p>
    </form>`;
  const form = box.querySelector("form");
  const input = form.querySelector("input");
  const error = form.querySelector(".forward-error");
  const buttons = form.querySelectorAll("button");

  async function send(email) {
    if (box.dataset.state !== "email") return;
    box.dataset.state = "sending";
    buttons.forEach((b) => { b.disabled = true; });
    error.textContent = "";
    const { ok, body } = await postJson("/chat/forward", {
      question: forward.question, token: forward.token, email,
    });
    if (!ok) {
      box.dataset.state = "email";
      buttons.forEach((b) => { b.disabled = false; });
      error.textContent = typeof body.detail === "string" ? body.detail : "Soru iletilemedi. Lütfen tekrar deneyin.";
      return;
    }
    box.dataset.state = "done";
    box.innerHTML = `<p class="forward-done">✓ ${escapeHtml(body.detail || "Sorunuz iletildi.")}</p>`;
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const email = input.value.trim();
    if (!email) {
      error.textContent = "E-posta adresi yazın ya da \"E-posta vermeden ilet\"i seçin.";
      input.focus();
      return;
    }
    if (!input.checkValidity()) {
      error.textContent = "Lütfen geçerli bir e-posta adresi girin.";
      input.focus();
      return;
    }
    send(email);
  });
  form.querySelector('[data-act="no-email"]').addEventListener("click", () => send(null));
  form.querySelector('[data-act="cancel"]').addEventListener("click", () => {
    box.dataset.state = "done";
    box.innerHTML = NOT_FORWARDED;
  });
  input.focus();
}

/** Yeni soru sorulunca henüz gönderilmemiş "iletilsin mi?" kutuları (karar veya
 *  e-posta adımında) kapanır: soru yalnızca gönder denince iletilir; yarım kalan
 *  eski bir kutu sonradan yanlışlıkla gönderilemez. */
function expireForwardPrompts() {
  document.querySelectorAll('.forward[data-state="ask"], .forward[data-state="email"]').forEach((box) => {
    box.dataset.state = "done";
    box.innerHTML = NOT_FORWARDED;
  });
}

// --------------------------------------------------------------------- SSS

// Konular, öğrencinin İME sürecindeki sırasıyla (sunucudaki faq_service.CATEGORIES ile
// aynı); listede olmayan bir kategori gelirse sona eklenir.
const ALL = "Tümü";
const CATEGORIES = [
  "Genel Bilgiler", "Başvuru ve Kontenjan", "Takvim ve Tarihler", "İşletme",
  "Devam ve İzin", "Sigorta ve Ücret", "Rapor, Sunum ve Değerlendirme", "Belgeler ve Formlar",
];
let faqItems = [];
let faqCategory = ALL;
let lastFocus = null;

function normalize(text) {
  return text.toLocaleLowerCase("tr-TR").normalize("NFD").replace(/[̀-ͯ]/g, "");
}

function categoryOrder() {
  const extra = [...new Set(faqItems.map((f) => f.category))].filter((c) => !CATEGORIES.includes(c));
  return [...CATEGORIES, ...extra];
}

function faqItemHtml(f) {
  return `
    <details class="faq-item">
      <summary>
        <span class="faq-q">${escapeHtml(f.question)}</span>
        <span class="faq-meta">${f.ask_count} kez soruldu</span>
      </summary>
      <div class="faq-a">
        ${f.is_manual ? '<span class="badge">Yetkili cevabı</span>' : ""}
        ${renderRichText(f.answer)}
      </div>
    </details>`;
}

function renderFaq() {
  const query = normalize(els.faqSearch.value.trim());
  const visible = faqItems.filter((f) =>
    (faqCategory === ALL || f.category === faqCategory) &&
    (!query || normalize(`${f.question} ${f.answer}`).includes(query)));

  if (!faqItems.length) {
    els.faqStatus.textContent = "Henüz sıkça sorulan soru yok. Liste, sorulan sorulardan her gece güncellenir.";
  } else if (!visible.length) {
    els.faqStatus.textContent = "Aramanızla eşleşen soru bulunamadı. Sorunuzu asistana sorabilirsiniz.";
  } else {
    els.faqStatus.textContent = `${visible.length} soru`;
  }

  // "Tümü"nde sorular konu başlıkları altında; tek konu seçiliyken düz liste
  if (faqCategory !== ALL) {
    els.faqList.innerHTML = visible.map(faqItemHtml).join("");
    return;
  }
  els.faqList.innerHTML = categoryOrder()
    .map((c) => [c, visible.filter((f) => f.category === c)])
    .filter(([, items]) => items.length)
    .map(([c, items]) => `
      <section class="faq-group">
        <h3 class="faq-group-title">${escapeHtml(c)}</h3>
        ${items.map(faqItemHtml).join("")}
      </section>`)
    .join("");
}

function renderFilters() {
  const counts = new Map();
  faqItems.forEach((f) => counts.set(f.category, (counts.get(f.category) || 0) + 1));
  const chip = (c, n) => `<button type="button" class="chip" aria-pressed="${c === faqCategory}" data-cat="${escapeHtml(c)}">${escapeHtml(c)} <span class="chip-count">${n}</span></button>`;
  els.faqFilters.innerHTML = [
    chip(ALL, faqItems.length),
    ...categoryOrder().filter((c) => counts.has(c)).map((c) => chip(c, counts.get(c))),
  ].join("");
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
    if (faqCategory !== ALL && !faqItems.some((f) => f.category === faqCategory)) faqCategory = ALL;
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
els.faqFilters.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-cat]");
  if (!btn) return;
  faqCategory = btn.dataset.cat;
  renderFilters();
  renderFaq();
});
