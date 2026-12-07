import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { App } from "./App.tsx";
import { initToken, startTokenSync } from "./api/token.ts";

// Before the router mounts: read the saved token, then take #token= out of the address bar and
// check it (also when a link is pasted into this tab later, and when other tabs change it).
initToken();
startTokenSync();

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}
