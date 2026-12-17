// Isolated world: forwards captured replies to the background worker and
// provides a small "Archive" button that auto-scrolls the bookmarks page.
let total = { seen: 0, new: 0 };
let lastNewAt = Date.now();
let running = false;

// The button lives in a shadow root on a host element pinned to the top of
// the stacking order, so X's own CSS and overlays can't hide or cover it.
const host = document.createElement("div");
host.id = "bookmark-archive-host";
host.style.cssText =
  "all:initial;position:fixed;bottom:16px;left:50%;transform:translateX(-50%);" +
  "z-index:2147483647;display:none";
const btn = document.createElement("button");
btn.style.cssText =
  "padding:10px 14px;border-radius:999px;border:0;background:#1d9bf0;" +
  "color:#fff;font:600 13px system-ui,sans-serif;box-shadow:0 2px 10px #0006;" +
  "cursor:pointer";
host.attachShadow({ mode: "open" }).appendChild(btn);
const mount = () => (document.body || document.documentElement).appendChild(host);
mount();

const label = () => {
  btn.textContent = running
    ? `Archiving... ${total.seen} seen, ${total.new} new (click to stop)`
    : `Archive bookmarks (${total.seen} seen, ${total.new} new)`;
};

const onBookmarksPage = () => /^\/i\/(bookmarks|history)/.test(location.pathname);
const syncVisibility = () => {
  if (!host.isConnected || host.parentNode !== document.body) mount();
  host.style.display = onBookmarksPage() ? "block" : "none";
  label();
};
setInterval(syncVisibility, 1000);

window.addEventListener("message", (e) => {
  if (e.source !== window || !e.data || !e.data.__bookmarkArchive) return;
  chrome.runtime.sendMessage({ type: "ingest", body: e.data.body }, (res) => {
    if (!res || res.error) return;
    total.seen += res.seen;
    total.new += res.new;
    if (res.new > 0) lastNewAt = Date.now();
    label();
  });
});

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function autoScroll() {
  running = true;
  lastNewAt = Date.now();
  while (running) {
    // X's virtualized timeline loads more only as cells near the bottom come
    // into view, so step down a screen at a time and bring the last cell in.
    for (let i = 0; i < 4 && running; i++) {
      window.scrollBy(0, Math.round(window.innerHeight * 0.8));
      window.dispatchEvent(new Event("scroll"));
      await sleep(250);
    }
    const cells = document.querySelectorAll('[data-testid="cellInnerDiv"]');
    if (cells.length) cells[cells.length - 1].scrollIntoView({ block: "end" });
    // Human-ish pacing to stay under rate limits.
    await sleep(1400 + Math.random() * 1200);
    label();
    // Stop after 40s without any new post (reached the end, or stalled).
    if (Date.now() - lastNewAt > 40000) break;
  }
  running = false;
  label();
}

const toggle = () => {
  if (running) { running = false; return; }
  autoScroll();
};
btn.addEventListener("click", toggle);

// Fallback: clicking the extension's toolbar icon also starts or stops it.
chrome.runtime.onMessage.addListener((msg) => {
  if (msg && msg.type === "toggle" && onBookmarksPage()) toggle();
});
