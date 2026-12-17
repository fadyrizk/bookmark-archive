// Runs in the page (MAIN world). Copies X's own timeline API replies
// to the extension without changing what the page sees.
(() => {
  const MATCH = /\/i\/api\/graphql\/[^/]+\/(Bookmarks|BookmarkFolderTimeline)\b/;

  const emit = (url, text) => {
    try {
      window.postMessage(
        { __bookmarkArchive: true, url, body: JSON.parse(text) }, "*");
    } catch (_) { /* not JSON, ignore */ }
  };

  const origFetch = window.fetch;
  window.fetch = async function (...args) {
    const res = await origFetch.apply(this, args);
    try {
      const req = args[0];
      const url = typeof req === "string" ? req : req && req.url;
      if (url && MATCH.test(url)) {
        res.clone().text().then((t) => emit(url, t));
      }
    } catch (_) { /* never break the page */ }
    return res;
  };

  const open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    if (typeof url === "string" && MATCH.test(url)) {
      this.addEventListener("load", () => {
        try { emit(url, this.responseText); } catch (_) {}
      });
    }
    return open.call(this, method, url, ...rest);
  };
})();
