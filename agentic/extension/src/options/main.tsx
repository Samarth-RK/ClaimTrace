// DESIGN §17.1 — options page entry.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { OptionsPage } from "./OptionsPage";
import "./options.css";

const root = document.getElementById("root");
if (!root) throw new Error("ClaimTrace: #root element not found in options page.");
createRoot(root).render(
  <StrictMode>
    <OptionsPage />
  </StrictMode>,
);
