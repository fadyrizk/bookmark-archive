// Service worker: relays captured payloads to the local archive server.
const SERVER = "http://127.0.0.1:8787";

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type !== "ingest") return false;
  fetch(`${SERVER}/ingest`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source: "bookmarks", body: msg.body }),
  })
    .then((r) => r.json())
    .then(sendResponse)
    .catch((err) => sendResponse({ error: String(err) }));
  return true; // keep the channel open for the async reply
});

// Toolbar icon click: start or stop archiving on the current bookmarks tab.
chrome.action.onClicked.addListener((tab) => {
  if (tab.id != null) chrome.tabs.sendMessage(tab.id, { type: "toggle" }, () => {
    void chrome.runtime.lastError; // tab without the content script
  });
});
