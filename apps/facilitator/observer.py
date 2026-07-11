"""The observer dashboard served by the facilitator at ``GET /``.

A self-contained page (no external assets) that shows the marketplace directory
and a live feed of relay steps as buyers, the facilitator, and sellers transact.
It only observes — purchases are driven by the buyer party (the launcher or
``python -m apps.buyer``)."""

OBSERVER_HTML = """\
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ai-wallet · Facilitator Observer</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin: 0; font: 15px/1.5 ui-sans-serif, system-ui, sans-serif;
         background: #0d1117; color: #e6edf3; }
  header { padding: 18px 24px; border-bottom: 1px solid #21262d;
           display: flex; align-items: baseline; gap: 12px; }
  header h1 { margin: 0; font-size: 18px; }
  header .sub { color: #8b949e; font-size: 13px; }
  .wrap { display: grid; grid-template-columns: 340px 1fr; gap: 0; height: calc(100vh - 61px); }
  .panel { padding: 20px 24px; overflow-y: auto; }
  .directory { border-right: 1px solid #21262d; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .08em;
       color: #8b949e; margin: 0 0 12px; }
  .svc { background: #161b22; border: 1px solid #21262d; border-radius: 8px;
         padding: 12px 14px; margin-bottom: 10px; }
  .svc .name { font-weight: 600; }
  .svc .meta { color: #8b949e; font-size: 13px; margin-top: 2px; }
  .svc .price { color: #7ee787; font-variant-numeric: tabular-nums; }
  .svc code { color: #79c0ff; font-size: 12px; }
  .feed { display: flex; flex-direction: column-reverse; gap: 8px; }
  .evt { display: flex; gap: 10px; align-items: baseline;
         background: #161b22; border: 1px solid #21262d; border-radius: 8px;
         padding: 8px 12px; animation: in .25s ease; }
  @keyframes in { from { opacity: 0; transform: translateY(4px); } }
  .chip { flex: none; font-size: 11px; font-weight: 700; text-transform: uppercase;
          letter-spacing: .04em; padding: 2px 8px; border-radius: 999px; }
  .buyer { background: #1f3a5f; color: #79c0ff; }
  .facilitator { background: #4b2e57; color: #d2a8ff; }
  .seller { background: #143d2b; color: #7ee787; }
  .empty { color: #8b949e; }
  .dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%;
         background: #7ee787; margin-right: 6px; animation: pulse 1.6s infinite; }
  @keyframes pulse { 50% { opacity: .3; } }
</style>
</head>
<body>
<header>
  <h1>🪙 ai-wallet</h1>
  <span class="sub">Facilitator Observer — <span class="dot"></span>live relay of the three-party exchange</span>
</header>
<div class="wrap">
  <div class="panel directory">
    <h2>Marketplace directory</h2>
    <div id="services"><span class="empty">loading…</span></div>
  </div>
  <div class="panel">
    <h2>Activity</h2>
    <div id="feed" class="feed"><span class="empty">Waiting for a buyer to transact…</span></div>
  </div>
</div>
<script>
const EXPLORER = "__EXPLORER_URL__"; // injected by the gateway; "" disables links

// Any full tx hash in an event becomes an explorer link (shortened label).
function linkify(text) {
  return text.replace(/0x[0-9a-fA-F]{64}/g, (h) =>
    EXPLORER
      ? `<a href="${EXPLORER}/tx/${h}" target="_blank" rel="noopener">${h.slice(0, 10)}…${h.slice(-4)}</a>`
      : `${h.slice(0, 10)}…${h.slice(-4)}`);
}

async function loadDirectory() {
  try {
    const r = await fetch('/directory');
    const { services } = await r.json();
    const el = document.getElementById('services');
    if (!services.length) { el.innerHTML = '<span class="empty">no services</span>'; return; }
    el.innerHTML = services.map(s => {
      const price = s.kind === 'flat' && s.price_usd != null
        ? `<span class="price">$${s.price_usd}</span>`
        : '<span class="meta">price varies</span>';
      return `<div class="svc">
        <div class="name">${s.name} ${price}</div>
        <div class="meta">${s.seller_name || s.seller_id} · ${s.description || ''}</div>
        <div class="meta"><code>${s.buy_url}</code></div>
      </div>`;
    }).join('');
  } catch (e) { /* seller may be briefly down */ }
}

let after = 0;
async function poll() {
  try {
    const r = await fetch('/events?after=' + after);
    const { events } = await r.json();
    const feed = document.getElementById('feed');
    if (events.length && after === 0) feed.innerHTML = '';
    for (const e of events) {
      after = e.seq;
      const row = document.createElement('div');
      row.className = 'evt';
      row.innerHTML = `<span class="chip ${e.actor}">${e.actor}</span><span>${linkify(e.text)}</span>`;
      feed.appendChild(row);
    }
  } catch (e) { /* ignore transient errors */ }
}

loadDirectory();
setInterval(loadDirectory, 5000);
poll();
setInterval(poll, 1000);
</script>
</body>
</html>
"""
