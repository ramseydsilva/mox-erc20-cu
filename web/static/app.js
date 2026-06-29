"use strict";

const ONE = 1e18;
let appState = null; // /api/state
let selectedId = null;

const $ = (sel) => document.querySelector(sel);
const snek = (wei) => `${(Number(wei) / ONE).toLocaleString(undefined, { maximumFractionDigits: 4 })}`;
const short = (addr) => addr ? `${addr.slice(0, 6)}…${addr.slice(-4)}` : "";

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
  // Cancel any pending hide so a rapid burst of toasts doesn't hide the newest early.
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), 2600);
}

/* ---------- load global state ---------- */
async function loadState() {
  appState = await api("GET", "/api/state");
  $("#net-badges").innerHTML = `
    <span class="badge">network <b>${appState.network}</b></span>
    <span class="badge">chain <b>${appState.chain_id}</b></span>
    <span class="badge">SNEK <b>${short(appState.token)}</b></span>`;
}

/* ---------- agents list ---------- */
async function loadAgents() {
  const agents = await api("GET", "/api/agents");
  const list = $("#agent-list");
  list.innerHTML = "";
  for (const a of agents) {
    const li = document.createElement("li");
    if (a.id === selectedId) li.className = "active";
    // Build with textContent — agent names are user input, so never innerHTML.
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
  const agent = await api("POST", "/api/agents", { name });
  $("#agent-name").value = "";
  selectedId = agent.id;
  await loadAgents();
  renderAgent(agent);
  toast("Agent registered — wallet created", "ok");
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

  $("#d-snek").textContent = snek(agent.balances.snek);
  $("#d-eth").textContent = snek(agent.balances.eth);
  const gasless = Number(agent.balances.eth) === 0;
  $("#gasless-pill").style.display = gasless ? "" : "none";

  // policy fields
  $("#p-max").value = agent.policy.max_per_payment / ONE;
  $("#p-cap").value = agent.policy.daily_cap / ONE;
  $("#p-validity").value = agent.policy.validity_seconds;
  $("#p-allowlist").checked = agent.policy.allowed_sellers.length > 0;

  // spend bar
  const cap = agent.policy.daily_cap || 1;
  const pct = Math.min(100, (agent.spent / cap) * 100);
  $("#spent-fill").style.width = `${pct}%`;
  $("#spent-label").textContent = `Spent ${snek(agent.spent)} of ${snek(agent.policy.daily_cap)} SNEK daily cap`;

  renderActivity(agent.activity);

  renderServices(agent.id);

  // wire buttons to this agent
  $("#fund-btn").onclick = () => fund(agent.id);
  $("#policy-btn").onclick = () => savePolicy(agent.id);
  $("#replay-btn").onclick = () => replay(agent.id);
  $("#goal-btn").onclick = () => runGoal(agent.id);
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
    left.appendChild(el("p", "muted",
      svc.kind === "restaurant"
        ? "Reserve a table — price varies by date, time and party size."
        : svc.description || svc.resource));
    head.appendChild(left);
    if (svc.kind !== "restaurant") {
      head.appendChild(el("span", "price", `${svc.price_snek} SNEK`));
    }
    block.appendChild(head);

    if (svc.kind === "restaurant") {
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
          priceTag.textContent = `${q.price_snek} SNEK`;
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
    // Build with textContent — event text/actor come from the backend; never innerHTML.
    const actorEl = document.createElement("span");
    actorEl.className = `actor actor-${ev.actor}`;
    actorEl.textContent = ev.actor;
    const textEl = document.createElement("span");
    textEl.className = `ev-text ${deny ? "ev-deny" : ""}`;
    textEl.textContent = ev.text;
    li.append(actorEl, textEl);
    ol.appendChild(li);
  }
  ol.scrollTop = ol.scrollHeight;
}

/* ---------- actions ---------- */
async function fund(id) {
  const amount = parseFloat($("#fund-amount").value || "0");
  const agent = await api("POST", `/api/agents/${id}/fund`, { amount });
  renderAgent(agent);
  toast(`Funded ${amount} SNEK`, "ok");
}

async function savePolicy(id) {
  const allowed = $("#p-allowlist").checked ? [appState.seller] : [];
  const agent = await api("PUT", `/api/agents/${id}/policy`, {
    max_per_payment: parseFloat($("#p-max").value || "0"),
    daily_cap: parseFloat($("#p-cap").value || "0"),
    allowed_sellers: allowed,
    validity_seconds: parseInt($("#p-validity").value || "600", 10),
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
      toast(`Settled ${snek(res.paid_amount)} SNEK${conf}`, "ok");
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

async function replay(id) {
  try {
    const res = await api("POST", `/api/agents/${id}/replay`, {});
    renderAgent(res.agent);
    toast(res.status === "rejected" ? "Replay rejected on-chain" : "Replay accepted (!)",
          res.status === "rejected" ? "ok" : "err");
  } catch (err) {
    toast(err.message, "err");
  }
}

/* ---------- boot ---------- */
$("#create-form").addEventListener("submit", createAgent);
loadState().then(loadAgents).catch((e) => toast(e.message, "err"));
