// Runs on http://127.0.0.1/* and http://localhost/* pages. When the page is the Downloady UI
// (it carries <meta name="downloady-token">), hand the token to the background, which only
// accepts it from the configured server origin after verifying it against the server.
// Classic script (content scripts cannot be modules): keep everything inside this block.
{
  const meta = document.querySelector('meta[name="downloady-token"]');
  const token = meta?.getAttribute("content")?.trim() ?? "";
  if (token) {
    const send = async () => {
      try {
        await chrome.runtime.sendMessage({ type: "downloady:pair", token });
      } catch (error) {
        // The extension may be reloading; pairing is retried on the next visit.
        console.debug("Downloady: pairing message not delivered", error);
      }
    };
    void send();
  }
}
