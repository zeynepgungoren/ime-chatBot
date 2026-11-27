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

const loaders = { summary: loadSummary, unanswered: loadUnanswered, faq: loadFaq, nightly: loadNightly };

function initialTab() {
  const name = location.hash.slice(1);
  return name in loaders ? name : "summary";
}

function showTab(name) {
  history.replaceState(null, "", `#${name}`);
  document.querySelectorAll("[role=tab]").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.tab === name)));
  document.querySelectorAll(".tab").forEach((s) => { s.hidden = s.id !== `tab-${name}`; });
  loaders[name]().catch((err) => {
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

async function loadFaq() {
  const items = await api("/faq");
  $("faq-admin").innerHTML = items.length ? items.map((f) => `
    <div class="faq-row${f.is_approved ? "" : " hidden-item"}">
      <div>
        <div class="faq-q">${escapeHtml(f.question)}</div>
        <div class="meta">
          <span class="tag">${escapeHtml(f.category)}</span>
          ${f.is_approved ? "" : '<span class="tag danger">Gizli</span>'}
          ${f.is_stale ? '<span class="tag danger">Bayat</span>' : ""}
          ${f.ask_count} kez soruldu · cevap güncellendi: ${fmtDate(f.updated_at)}
        </div>
        <details><summary>Cevabı göster</summary><p>${escapeHtml(f.answer)}</p></details>
      </div>
      <button class="btn btn-outline btn-small" type="button" data-id="${f.id}" data-approved="${f.is_approved}">
        ${f.is_approved ? "Gizle" : "Göster"}
      </button>
    </div>`).join("") : '<p class="muted">Henüz SSS başlığı yok. Gece görevi sorulardan oluşturur.</p>';
}

$("faq-admin").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-id]");
  if (!btn) return;
  btn.disabled = true;
  try {
    await api(`/faq/${btn.dataset.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_approved: btn.dataset.approved !== "true" }),
    });
    await loadFaq();
  } catch (err) {
    btn.disabled = false;
    if (err.message !== "401") alert(err.message);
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
