"use strict";

let appState = null; // /api/state
let selectedId = null;

const $ = (sel) => document.querySelector(sel);
const usd = (n) => `$${Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
const short = (addr) => (addr ? `${addr.slice(0, 6)}…${addr.slice(-4)}` : "");

async function api(method, path, body) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (body !== undefined) opts.body = JSON.stringify(body);
  const resp = await fetch(path, opts);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
  return data;
}

let toastTimer = null;
function toast(msg, kind = "") {
  const t = $("#toast");
  t.textContent = msg;
  t.className = `toast ${kind}`;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), 2600);
}

/* ---------- global state ---------- */
async function loadState() {
  appState = await api("GET", "/api/state");
  $("#net-badges").innerHTML = `
    <span class="badge">mode <b>${appState.mode}</b></span>
    <span class="badge">network <b>${appState.network}</b></span>
    <span class="badge">${appState.asset_symbol} <b>${short(appState.seller)}</b></span>`;
}

/* ---------- agents list ---------- */
async function loadAgents() {
  const agents = await api("GET", "/api/agents");
  const list = $("#agent-list");
  list.innerHTML = "";
  for (const a of agents) {
    const li = document.createElement("li");
    if (a.id === selectedId) li.className = "active";
    const nameEl = document.createElement("div");
    nameEl.className = "a-name";
    nameEl.textContent = a.name;
    const addrEl = document.createElement("div");
    addrEl.className = "a-addr";
    addrEl.textContent = short(a.address);
    li.append(nameEl, addrEl);
    li.onclick = () => selectAgent(a.id);
    list.appendChild(li);
  }
}

async function createAgent(e) {
  e.preventDefault();
  const name = $("#agent-name").value.trim();
  const address = $("#agent-address").value.trim();
  const agent = await api("POST", "/api/agents", { name, address });
  $("#agent-name").value = "";
  $("#agent-address").value = "";
  selectedId = agent.id;
  await loadAgents();
  renderAgent(agent);
  toast(agent.external
    ? "External agent registered — mandate governed here, keys stay with the agent"
    : "Agent registered — wallet created", "ok");
}

/* ---------- selected agent ---------- */
async function selectAgent(id) {
  selectedId = id;
  const agent = await api("GET", `/api/agents/${id}`);
  await loadAgents();
  renderAgent(agent);
}

function renderAgent(agent) {
  $("#empty-state").classList.add("hidden");
  $("#agent-detail").classList.remove("hidden");

  $("#d-name").textContent = agent.name;
  const addrEl = $("#d-address");
  addrEl.textContent = agent.address;
  addrEl.onclick = () => { navigator.clipboard?.writeText(agent.address); toast("Address copied"); };

  // external agents: keys live with the agent; the console only governs
  const pill = $("#gasless-pill");
  pill.textContent = agent.external
    ? "external — keys with the agent, mandate governed here"
    : "gasless for the agent";
  $("#services").closest(".card")?.classList.toggle("hidden", !!agent.external);
  $("#goal-btn").closest(".card")?.classList.toggle("hidden", !!agent.external);

  // mandate fields (USD)
  $("#p-max").value = agent.policy.max_per_payment_usd ?? "";
  $("#p-cap").value = agent.policy.daily_cap_usd ?? "";
  $("#p-allowlist").checked = agent.policy.allowed_sellers.length > 0;
  $("#p-intent").value = agent.policy.intent ?? "";
  $("#p-expiry").value = agent.policy.expires_at
    ? Math.max(0, Math.round((agent.policy.expires_at * 1000 - Date.now()) / 3.6e6))
    : "";

  // spend bar (spent vs daily cap)
  const cap = agent.policy.daily_cap_usd || 0;
  const pct = cap ? Math.min(100, (agent.spent_usd / cap) * 100) : 0;
  $("#spent-fill").style.width = `${pct}%`;
  $("#spent-label").textContent = cap
    ? `Spent ${usd(agent.spent_usd)} of ${usd(cap)} daily cap`
    : `Spent ${usd(agent.spent_usd)} (no daily cap set)`;

  renderActivity(agent.activity);
  renderServices(agent.id);

  $("#policy-btn").onclick = () => savePolicy(agent.id);
  $("#goal-btn").onclick = () => runGoal(agent.id);
  $("#revoke-btn").onclick = () => revokeAgent(agent.id);
}

async function revokeAgent(id) {
  await api("DELETE", `/api/agents/${id}`);
  selectedId = null;
  $("#agent-detail").classList.add("hidden");
  $("#empty-state").classList.remove("hidden");
  await loadAgents();
  toast("Agent revoked — its mandate is void", "ok");
}

/* ---------- marketplace ---------- */
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function labelled(text, input) {
  const l = el("label", null, text + " ");
  l.appendChild(input);
  return l;
}

function nextFriday() {
  const d = new Date();
  d.setDate(d.getDate() + ((5 - d.getDay() + 7) % 7 || 7));
  return d.toISOString().slice(0, 10);
}

function renderServices(agentId) {
  const root = $("#services");
  root.innerHTML = "";
  for (const svc of appState.services || []) {
    const block = el("div", "svc-block");
    const head = el("div", "service");
    const left = el("div");
    left.appendChild(el("strong", null, svc.name));
    left.appendChild(el("p", "muted", svc.description || svc.resource));
    head.appendChild(left);
    if (svc.kind !== "parameterized") {
      head.appendChild(el("span", "price", usd(svc.price_usd)));
    }
    block.appendChild(head);

    if (svc.kind === "parameterized") {
      const date = el("input"); date.type = "date"; date.value = nextFriday();
      const time = el("input"); time.type = "time"; time.value = "19:00";
      const party = el("input"); party.type = "number"; party.min = 1; party.max = 12; party.value = 2;
      const form = el("div", "resv");
      form.append(labelled("Date", date), labelled("Time", time), labelled("Party", party));
      block.appendChild(form);

      const priceTag = el("span", "price");
      const quoteBtn = el("button", "btn", "Quote");
      const bookBtn = el("button", "btn btn-primary", "Have agent book");
      const row = el("div", "row");
      row.append(quoteBtn, priceTag, bookBtn);
      block.appendChild(row);

      const params = () => ({ date: date.value, time: time.value, party: parseInt(party.value || "2", 10) });
      quoteBtn.onclick = async () => {
        try {
          const q = await api("POST", "/api/quote", { resource: svc.resource, params: params() });
          priceTag.textContent = usd(q.price_usd);
        } catch (e) { priceTag.textContent = ""; toast(e.message, "err"); }
      };
      bookBtn.onclick = () => buyService(agentId, svc.resource, params(), bookBtn, "Have agent book");
    } else {
      const buyBtn = el("button", "btn btn-primary", "Have agent buy");
      block.appendChild(buyBtn);
      buyBtn.onclick = () => buyService(agentId, svc.resource, {}, buyBtn, "Have agent buy");
    }
    root.appendChild(block);
  }
}

function renderActivity(activity) {
  const ol = $("#activity");
  ol.innerHTML = "";
  for (const ev of activity) {
    const li = document.createElement("li");
    const deny = /denied|rejected|exceed|not on|not yet|expired/i.test(ev.text);
    const actorEl = document.createElement("span");
    actorEl.className = `actor actor-${ev.actor}`;
    actorEl.textContent = ev.actor;
    const textEl = document.createElement("span");
    textEl.className = `ev-text ${deny ? "ev-deny" : ""}`;
    appendLinkified(textEl, ev.text);
    li.append(actorEl, textEl);
    ol.appendChild(li);
  }
  ol.scrollTop = ol.scrollHeight;
}

// Render text with any 66-char tx hash as an explorer link (shortened label).
function appendLinkified(el, text) {
  const explorer = appState && appState.explorer_url;
  const parts = text.split(/(0x[0-9a-fA-F]{64})/g);
  for (const part of parts) {
    if (explorer && /^0x[0-9a-fA-F]{64}$/.test(part)) {
      const a = document.createElement("a");
      a.href = `${explorer}/tx/${part}`;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = `${part.slice(0, 10)}…${part.slice(-4)}`;
      el.appendChild(a);
    } else if (part) {
      el.appendChild(document.createTextNode(part));
    }
  }
}

/* ---------- actions ---------- */
async function savePolicy(id) {
  const allowed = $("#p-allowlist").checked ? [appState.seller] : [];
  const num = (v) => (v === "" ? null : parseFloat(v));
  const agent = await api("PUT", `/api/agents/${id}/policy`, {
    max_per_payment_usd: num($("#p-max").value),
    daily_cap_usd: num($("#p-cap").value),
    expires_in_hours: num($("#p-expiry").value),
    intent: $("#p-intent").value.trim() || null,
    allowed_sellers: allowed,
  });
  renderAgent(agent);
  toast("Mandate saved", "ok");
}

async function buyService(id, resource, params, btn, label) {
  btn.disabled = true;
  btn.textContent = "Working…";
  try {
    const res = await api("POST", `/api/agents/${id}/pay`, { resource, params });
    renderAgent(res.agent);
    if (res.status === "settled") {
      const conf = res.resource && res.resource.confirmation ? ` · ${res.resource.confirmation}` : "";
      toast(`Settled ${usd(res.paid_usd)}${conf}`, "ok");
    } else if (res.status === "denied") {
      toast(`Refused by mandate: ${res.reason}`, "err");
    } else {
      toast(`Not settled: ${res.reason}`, "err");
    }
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
}

async function runGoal(id) {
  const btn = $("#goal-btn");
  const goal = $("#goal-input").value.trim();
  if (!goal) return;
  btn.disabled = true;
  btn.textContent = "Agent is working…";
  try {
    const res = await api("POST", `/api/agents/${id}/run-goal`, { goal });
    renderAgent(res.agent);
    const r = res.result || {};
    toast(r.status === "completed" ? "Agent finished the goal" : "Agent stopped",
          r.status === "completed" ? "ok" : "err");
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "Run agent autonomously";
  }
}

/* ---------- boot ---------- */
$("#create-form").addEventListener("submit", createAgent);
loadState().then(loadAgents).catch((e) => toast(e.message, "err"));
