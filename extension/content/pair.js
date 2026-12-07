// Runs on http://127.0.0.1/* and http://localhost/* pages. The Downloady UI adds
// <meta name="downloady-token"> to its own <head> once the server has accepted its token
// (the server never sends it in HTML), which can be long after load when the user pastes the
// code on the connect screen. The UI removes the tag on a 401 and adds a new one when the user
// reconnects in the same tab, so keep watching <head> and hand every new value to the
// background, which only accepts it from the configured server origin after verifying it
// against the server. Watching <head> alone, and skipping repeated values, keeps this cheap.
// Classic script (content scripts cannot be modules): keep everything inside this block.
{
  const META_SELECTOR = 'meta[name="downloady-token"]';
  /** Last value handed to the background; reset when the tag goes away. */
  let lastSent = "";

  /** @returns {string} */
  const readToken = () =>
    document.querySelector(META_SELECTOR)?.getAttribute("content")?.trim() ?? "";

  /** @param {string} token */
  const send = async (token) => {
    try {
      await chrome.runtime.sendMessage({ type: "downloady:pair", token });
    } catch (error) {
      // The extension may be reloading; pairing is retried on the next visit.
      console.debug("Downloady: pairing message not delivered", error);
    }
  };

  const check = () => {
    const token = readToken();
    if (token === lastSent) return;
    lastSent = token;
    if (token) void send(token);
  };

  check();
  new MutationObserver(check).observe(document.head ?? document.documentElement, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["content"],
  });
}
