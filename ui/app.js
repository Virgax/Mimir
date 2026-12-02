"use strict";
// Mimir web UI. No business logic: it shows what the service says and sends the user's
// decisions back. All text is English or French. Content is always inserted as text,
// never as HTML, because it can come from email.

const STRINGS = {
  en: {
    "tab.chat": "Chat", "tab.approvals": "Approvals", "tab.agents": "Agents",
    "tab.activity": "Activity", "tab.audit": "Audit log",
    "chat.placeholder": "Ask Mimir…", "chat.send": "Send",
    "chat.forget": "Forget this conversation", "chat.forgotten": "Conversation forgotten.",
    "chat.thinking": "Mimir is working…",
    "approvals.title": "Waiting for your approval", "approvals.none": "Nothing is waiting.",
    "trust.title": "What Mimir may do without asking",
    "trust.help": "Mimir asks to be trusted with an action after you have approved it 3 times. Deleting and overwriting always need your approval.",
    "trust.yes": "Yes, don't ask again", "trust.no": "Keep asking me",
    "trust.revoke": "Ask me again", "trust.trusted": "No approval needed",
    "trust.asking": "Asks every time", "trust.count": "approved {n}×",
    "plan.risks": "Things to know", "approve": "Approve", "deny": "Deny",
    "approved": "Approved", "denied": "Denied", "tier3": "This cannot be undone.",
    "agents.title": "Your agents",
    "agents.help": "Ask Mimir in the chat to create an agent, for example: \"Every Friday at 9, summarise supplier invoices.\"",
    "agents.enable": "Turn on", "agents.disable": "Turn off", "agents.run": "Run now",
    "agents.delete": "Delete", "agents.next": "Next run", "agents.builtin": "built-in",
    "agents.off": "off", "agents.confirmDelete": "Delete this agent?",
    "skills.title": "Skills",
    "skills.help": "Reusable instructions Mimir and your agents follow, such as your email style or a memo template. Ask Mimir to create one: \"Save a skill for how I reply to suppliers.\"",
    "skills.bundled": "included", "skills.user": "yours", "skills.extra": "installed",
    "skills.scripts": "has scripts (not run yet)", "skills.invalid": "Could not load",
    "requests.title": "Your requests to the developers",
    "requests.help": "When you ask for something Mimir cannot do yet, it can send a request to its developers. You approve every request first, and personal details are removed.",
    "requests.none": "No requests yet. Ask Mimir for something it can't do and it will offer to send one.",
    "requests.sent": "Sent", "requests.in_progress": "Being built", "requests.released": "Available",
    "requests.closed": "Closed", "requests.new": "new", "requests.in": "in {v}",
    "activity.title": "Recent runs", "audit.title": "Audit log", "audit.time": "Time",
    "audit.actor": "Who", "audit.action": "Action", "audit.target": "Target",
    "audit.outcome": "Outcome", "audit.ok": "The audit log is intact.",
    "audit.bad": "WARNING: the audit log has been altered at entry {n}.",
    "error.auth": "Open Mimir from its Start menu shortcut to sign in.",
    "error.generic": "Something went wrong: {msg}",
  },
  fr: {
    "tab.chat": "Discussion", "tab.approvals": "Validations", "tab.agents": "Agents",
    "tab.activity": "Activité", "tab.audit": "Journal d'audit",
    "chat.placeholder": "Demandez à Mimir…", "chat.send": "Envoyer",
    "chat.forget": "Oublier cette conversation", "chat.forgotten": "Conversation oubliée.",
    "chat.thinking": "Mimir travaille…",
    "approvals.title": "En attente de votre accord", "approvals.none": "Rien en attente.",
    "trust.title": "Ce que Mimir peut faire sans demander",
    "trust.help": "Mimir demande votre confiance pour une action après que vous l'avez approuvée 3 fois. Supprimer et écraser demandent toujours votre accord.",
    "trust.yes": "Oui, ne plus demander", "trust.no": "Continuer à me demander",
    "trust.revoke": "Me redemander", "trust.trusted": "Sans validation",
    "trust.asking": "Demande à chaque fois", "trust.count": "approuvé {n}×",
    "plan.risks": "À savoir", "approve": "Approuver", "deny": "Refuser",
    "approved": "Approuvé", "denied": "Refusé", "tier3": "Cette action est irréversible.",
    "agents.title": "Vos agents",
    "agents.help": "Demandez à Mimir de créer un agent, par exemple : « Chaque vendredi à 9 h, résume les factures fournisseurs. »",
    "agents.enable": "Activer", "agents.disable": "Désactiver", "agents.run": "Lancer",
    "agents.delete": "Supprimer", "agents.next": "Prochaine exécution", "agents.builtin": "intégré",
    "agents.off": "désactivé", "agents.confirmDelete": "Supprimer cet agent ?",
    "skills.title": "Compétences",
    "skills.help": "Des consignes réutilisables que Mimir et vos agents suivent, comme votre style de courriel ou un modèle de note. Demandez à Mimir d'en créer une : « Enregistre une compétence pour mes réponses aux fournisseurs. »",
    "skills.bundled": "incluse", "skills.user": "la vôtre", "skills.extra": "installée",
    "skills.scripts": "contient des scripts (pas encore exécutés)", "skills.invalid": "Chargement impossible",
    "requests.title": "Vos demandes aux développeurs",
    "requests.help": "Quand vous demandez quelque chose que Mimir ne sait pas encore faire, il peut envoyer une demande à ses développeurs. Vous validez chaque demande, et les informations personnelles sont retirées.",
    "requests.none": "Aucune demande pour l'instant. Demandez à Mimir quelque chose qu'il ne sait pas faire et il proposera d'en envoyer une.",
    "requests.sent": "Envoyée", "requests.in_progress": "En cours", "requests.released": "Disponible",
    "requests.closed": "Fermée", "requests.new": "nouveau", "requests.in": "dans {v}",
    "activity.title": "Exécutions récentes", "audit.title": "Journal d'audit",
    "audit.time": "Heure", "audit.actor": "Qui", "audit.action": "Action",
    "audit.target": "Cible", "audit.outcome": "Résultat",
    "audit.ok": "Le journal d'audit est intact.",
    "audit.bad": "ATTENTION : le journal d'audit a été modifié à l'entrée {n}.",
    "error.auth": "Ouvrez Mimir depuis son raccourci du menu Démarrer pour vous connecter.",
    "error.generic": "Une erreur s'est produite : {msg}",
  },
};

const state = {
  token: null,
  lang: "en",
  conversation: null,
};

function t(key, vars = {}) {
  const s = (STRINGS[state.lang] || STRINGS.en)[key] || STRINGS.en[key] || key;
  return s.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? ""));
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "onclick") node.addEventListener("click", v);
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined) continue;
    node.append(typeof c === "string" ? document.createTextNode(c) : c);
  }
  return node;
}

function storage(op, key, value) {
  try {
    if (op === "get") return sessionStorage.getItem(key);
    sessionStorage.setItem(key, value);
  } catch (_) { /* private mode: keep in memory only */ }
  return null;
}

function toast(msg) {
  const box = document.getElementById("toast");
  box.textContent = msg;
  box.classList.remove("hidden");
  setTimeout(() => box.classList.add("hidden"), 3500);
}

async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: { "Authorization": `Bearer ${state.token}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401) { toast(t("error.auth")); throw new Error("unauthorized"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

// ---- language ------------------------------------------------------------------------

function applyLanguage(lang) {
  state.lang = lang === "fr" ? "fr" : "en";
  storage("set", "mimir.lang", state.lang);
  document.documentElement.lang = state.lang;
  document.querySelectorAll("[data-i18n]").forEach((n) => { n.textContent = t(n.dataset.i18n); });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((n) => {
    n.placeholder = t(n.dataset.i18nPlaceholder);
  });
  document.querySelectorAll("[data-lang]").forEach((b) =>
    b.classList.toggle("active", b.dataset.lang === state.lang));
}

// ---- chat ----------------------------------------------------------------------------

function addMessage(role, text) {
  const box = document.getElementById("messages");
  const node = el("div", { class: `msg ${role}` }, text);
  box.append(node);
  node.scrollIntoView({ block: "end" });
  return node;
}

function planCard(data) {
  const steps = (data.steps || []).map((s) => el("li", {}, s));
  const risks = (data.risks || []).map((r) => el("li", {}, r));
  return el("div", { class: "card plan" },
    el("h3", {}, data.text || ""),
    el("div", {}, data.summary || ""),
    steps.length ? el("ol", {}, steps) : null,
    risks.length ? el("div", { class: "warning" }, el("strong", {}, t("plan.risks")),
      el("ul", {}, risks)) : null);
}

function approvalCard(a, onDone) {
  // Works for both chat events and the /api/approvals list.
  const id = a.approval_id || a.id;
  const payload = a.payload || {};
  const tier = a.tier ?? 2;
  const warnings = a.warnings || [];
  const status = el("div", { class: "muted" });
  const approve = el("button", { class: tier >= 3 ? "danger" : "primary" }, t("approve"));
  const deny = el("button", { class: "secondary" }, t("deny"));
  async function decide(yes) {
    approve.disabled = deny.disabled = true;
    try {
      const out = await api("POST", `/api/approvals/${id}`, { approve: yes });
      status.textContent = yes ? t("approved") : t("denied");
      if (onDone) onDone(out);
    } catch (e) {
      approve.disabled = deny.disabled = false;
      toast(t("error.generic", { msg: e.message }));
    }
    refreshApprovals();
  }
  approve.addEventListener("click", () => decide(true));
  deny.addEventListener("click", () => decide(false));
  return el("div", { class: `card approval${tier >= 3 ? " tier3" : ""}` },
    el("h3", {}, a.text || a.tool),
    el("div", {}, a.summary || a.tool),
    tier >= 3 ? el("div", { class: "warning" }, t("tier3")) : null,
    warnings.map((w) => el("div", { class: "warning" }, "⚠ " + w)),
    el("pre", { class: "payload" }, JSON.stringify(payload, null, 2)),
    el("div", { class: "actions" }, approve, deny), status);
}

function trustCard(data) {
  const yes = el("button", { class: "primary" }, t("trust.yes"));
  const no = el("button", { class: "secondary" }, t("trust.no"));
  const card = el("div", { class: "card trust" }, el("div", {}, data.text ||
    `${data.category}`), el("div", { class: "actions" }, yes, no));
  yes.addEventListener("click", async () => {
    await api("POST", `/api/trust/${encodeURIComponent(data.category)}`, { trusted: true });
    card.remove(); refreshTrust();
  });
  no.addEventListener("click", async () => {
    await api("POST", `/api/trust/${encodeURIComponent(data.category)}/decline`);
    card.remove(); refreshTrust();
  });
  return card;
}

function renderEvents(outcome) {
  const box = document.getElementById("messages");
  for (const ev of outcome.events || []) {
    if (ev.type === "plan") box.append(planCard(ev.data));
    else if (ev.type === "approval") box.append(approvalCard(ev.data, renderEvents));
    else if (ev.type === "trust") box.append(trustCard(ev.data));
    else if (ev.type === "message" || ev.type === "stopped") addMessage("assistant", ev.data.text);
  }
  box.lastElementChild?.scrollIntoView({ block: "end" });
}

async function send(text) {
  addMessage("user", text);
  const thinking = addMessage("assistant", t("chat.thinking"));
  thinking.classList.add("thinking");
  const button = document.getElementById("send");
  button.disabled = true;
  try {
    const out = await api("POST", "/api/chat", { message: text,
      conversation_id: state.conversation });
    state.conversation = out.conversation_id;
    storage("set", "mimir.conversation", state.conversation);
    thinking.remove();
    renderEvents(out);
  } catch (e) {
    thinking.textContent = t("error.generic", { msg: e.message });
  } finally {
    button.disabled = false;
    refreshApprovals();
  }
}

// ---- other tabs ----------------------------------------------------------------------

async function refreshApprovals() {
  const list = document.getElementById("approval-list");
  const items = await api("GET", "/api/approvals").catch(() => []);
  const badge = document.getElementById("approval-count");
  badge.textContent = String(items.length);
  badge.classList.toggle("hidden", items.length === 0);
  list.replaceChildren(...(items.length ? items.map((a) => approvalCard(
    { ...a, summary: a.tool, text: a.category })) : [el("p", { class: "muted" },
    t("approvals.none"))]));
}

async function refreshTrust() {
  const data = await api("GET", "/api/trust").catch(() => ({ categories: [], prompts: [] }));
  const list = document.getElementById("trust-list");
  list.replaceChildren(...data.categories.map((c) => {
    const button = el("button", { class: "secondary" },
      c.trusted ? t("trust.revoke") : t("trust.yes"));
    button.addEventListener("click", async () => {
      try {
        await api("POST", `/api/trust/${encodeURIComponent(c.category)}`, { trusted: !c.trusted });
      } catch (e) { toast(e.message); }
      refreshTrust();
    });
    return el("div", { class: "card row" }, el("div", {}, el("strong", {}, c.category), " ",
      el("span", { class: "pill" }, c.trusted ? t("trust.trusted") : t("trust.asking")), " ",
      el("span", { class: "muted" }, t("trust.count", { n: c.approved_count }))), button);
  }));
  const prompts = document.getElementById("trust-prompts");
  prompts.replaceChildren(...data.prompts.map((p) => trustCard({ category: p.category,
    text: `${p.category} — ${t("trust.count", { n: p.approved_count })}` })));
}

async function refreshAgents() {
  const agents = await api("GET", "/api/agents").catch(() => []);
  const list = document.getElementById("agent-list");
  list.replaceChildren(...agents.filter((a) => a.id !== "mimir").map((a) => {
    const toggle = el("button", { class: "secondary" },
      a.enabled ? t("agents.disable") : t("agents.enable"));
    toggle.addEventListener("click", async () => {
      await api("POST", `/api/agents/${a.id}/enabled`, { enabled: !a.enabled });
      refreshAgents();
    });
    const run = el("button", { class: "secondary" }, t("agents.run"));
    run.addEventListener("click", async () => {
      run.disabled = true;
      try {
        const out = await api("POST", `/api/agents/${a.id}/run`, {});
        activate("chat"); renderEvents(out);
      } catch (e) { toast(e.message); }
      run.disabled = false;
    });
    const del = a.builtin ? null : el("button", { class: "ghost" }, t("agents.delete"));
    del?.addEventListener("click", async () => {
      if (!confirm(t("agents.confirmDelete"))) return;
      await api("DELETE", `/api/agents/${a.id}`);
      refreshAgents();
    });
    return el("div", { class: "card" },
      el("div", { class: "row" }, el("strong", {}, a.name),
        el("span", {}, a.builtin ? el("span", { class: "pill" }, t("agents.builtin")) : null,
          a.enabled ? null : el("span", { class: "pill" }, t("agents.off")))),
      el("div", { class: "muted" }, a.goal),
      a.schedule ? el("div", { class: "muted" }, `⏱ ${a.schedule.cron}` +
        (a.next_run ? ` · ${t("agents.next")}: ${a.next_run}` : "")) : null,
      el("div", { class: "actions" }, toggle, run, del));
  }));
}

async function refreshSkills() {
  const data = await api("GET", "/api/skills").catch(() => ({ skills: [], errors: {} }));
  const cards = data.skills.map((s) => el("div", { class: "card" },
    el("div", { class: "row" }, el("strong", {}, s.name),
      el("span", {}, el("span", { class: "pill" }, t(`skills.${s.source}`)),
        s.has_scripts ? el("span", { class: "pill" }, t("skills.scripts")) : null)),
    el("div", { class: "muted" }, s.description)));
  const errors = Object.entries(data.errors || {}).map(([k, v]) =>
    el("div", { class: "warning" }, `${t("skills.invalid")}: ${k} — ${v}`));
  document.getElementById("skill-list").replaceChildren(...cards, ...errors);
}

async function refreshRequests() {
  const data = await api("GET", "/api/requests").catch(() => ({ enabled: false, requests: [] }));
  const section = document.getElementById("requests-section");
  section.classList.toggle("hidden", !data.enabled);
  if (!data.enabled) return;
  const items = data.requests.map((r) => el("div", { class: "card" },
    el("div", { class: "row" }, el("strong", {}, r.title),
      el("span", {},
        r.seen ? null : el("span", { class: "pill" }, t("requests.new")),
        el("span", { class: "pill" }, t(`requests.${r.status}`) +
          (r.released_in ? " " + t("requests.in", { v: r.released_in }) : "")))),
    el("div", { class: "muted" }, r.updated_at)));
  document.getElementById("request-list").replaceChildren(...(items.length ? items
    : [el("p", { class: "muted" }, t("requests.none"))]));
  if (data.requests.some((r) => !r.seen)) api("POST", "/api/requests/seen").catch(() => {});
}

async function refreshRuns() {
  const runs = await api("GET", "/api/runs").catch(() => []);
  document.getElementById("run-list").replaceChildren(...runs.map((r) => el("div",
    { class: "card" }, el("div", { class: "row" }, el("strong", {}, r.agent_id),
      el("span", { class: "pill" }, r.status)), el("div", { class: "muted" },
      `${r.started_at} · ${r.trigger}`), r.result ? el("div", {}, r.result) : null,
    r.stopped_at ? el("div", { class: "warning" }, r.stopped_at) : null)));
}

async function refreshAudit() {
  const data = await api("GET", "/api/audit").catch(() => null);
  if (!data) return;
  document.getElementById("chain-status").textContent = data.chain_ok ? t("audit.ok")
    : t("audit.bad", { n: data.first_bad_seq });
  document.getElementById("audit-rows").replaceChildren(...data.entries.map((e) => el("tr", {},
    el("td", {}, String(e.seq)), el("td", {}, e.ts), el("td", {}, e.actor),
    el("td", {}, e.action), el("td", {}, e.target || ""), el("td", {}, e.outcome))));
}

const loaders = { approvals: () => { refreshApprovals(); refreshTrust(); },
  agents: () => { refreshAgents(); refreshSkills(); refreshRequests(); },
  activity: refreshRuns,
  audit: refreshAudit };

function activate(tab) {
  document.querySelectorAll(".tabs button").forEach((b) =>
    b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab").forEach((s) =>
    s.classList.toggle("active", s.id === `tab-${tab}`));
  loaders[tab]?.();
}

// ---- start ----------------------------------------------------------------------------

function init() {
  const fromHash = new URLSearchParams(location.hash.slice(1)).get("token");
  if (fromHash) {
    storage("set", "mimir.token", fromHash);
    history.replaceState(null, "", location.pathname);  // take the token out of the URL
  }
  state.token = fromHash || storage("get", "mimir.token");
  state.conversation = storage("get", "mimir.conversation");
  applyLanguage(storage("get", "mimir.lang") || (navigator.language || "en").slice(0, 2));
  if (!state.token) toast(t("error.auth"));

  document.querySelectorAll(".tabs button").forEach((b) =>
    b.addEventListener("click", () => activate(b.dataset.tab)));
  document.querySelectorAll("[data-lang]").forEach((b) =>
    b.addEventListener("click", () => applyLanguage(b.dataset.lang)));
  const input = document.getElementById("input");
  document.getElementById("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (text) { input.value = ""; send(text); }
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      document.getElementById("composer").requestSubmit();
    }
  });
  document.getElementById("forget").addEventListener("click", async () => {
    if (!state.conversation) return;
    await api("DELETE", `/api/conversations/${state.conversation}`);
    state.conversation = null;
    storage("set", "mimir.conversation", "");
    document.getElementById("messages").replaceChildren();
    toast(t("chat.forgotten"));
  });
  if (state.token) { refreshApprovals(); refreshTrust(); }
  setInterval(() => { if (state.token) refreshApprovals(); }, 30000);
}

document.addEventListener("DOMContentLoaded", init);
