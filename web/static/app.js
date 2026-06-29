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
  $("#svc-resource").textContent = appState.seller.resource;
  $("#svc-desc").textContent = appState.seller.description;
  $("#svc-price").textContent = `${snek(appState.seller.price)} SNEK`;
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

  // wire buttons to this agent
  $("#fund-btn").onclick = () => fund(agent.id);
  $("#policy-btn").onclick = () => savePolicy(agent.id);
  $("#buy-btn").onclick = () => buy(agent.id);
  $("#replay-btn").onclick = () => replay(agent.id);
  $("#goal-btn").onclick = () => runGoal(agent.id);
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
  const allowed = $("#p-allowlist").checked ? [appState.seller.address] : [];
  const agent = await api("PUT", `/api/agents/${id}/policy`, {
    max_per_payment: parseFloat($("#p-max").value || "0"),
    daily_cap: parseFloat($("#p-cap").value || "0"),
    allowed_sellers: allowed,
    validity_seconds: parseInt($("#p-validity").value || "600", 10),
  });
  renderAgent(agent);
  toast("Mandate saved", "ok");
}

async function buy(id) {
  const btn = $("#buy-btn");
  btn.disabled = true;
  btn.textContent = "Working…";
  try {
    const res = await api("POST", `/api/agents/${id}/pay`, { path: appState.seller.resource });
    renderAgent(res.agent);
    if (res.status === "settled") {
      toast(`Settled ${snek(res.paid_amount)} SNEK`, "ok");
    } else if (res.status === "denied") {
      toast("Payment refused by mandate", "err");
    } else {
      toast(`Not settled: ${res.reason}`, "err");
    }
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "Have agent buy";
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
    const res = await api("POST", `/api/agents/${id}/replay`, { path: appState.seller.resource });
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
