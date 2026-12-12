// DESIGN §17.1 — sidebar entry point.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./styles.css";

const root = document.getElementById("root");
if (!root) throw new Error("ClaimTrace: #root element not found in sidebar.");
createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
