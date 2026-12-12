// DESIGN §17.1 — content script: a self-contained classic IIFE (no ESM imports at
// runtime), injected on demand by background.ts via chrome.scripting.executeScript.
import { defineConfig } from "vite";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  envDir: root,
  publicDir: false,
  build: {
    outDir: resolve(root, "dist"),
    emptyOutDir: false,
    target: "chrome110",
    lib: {
      entry: resolve(root, "src/content.ts"),
      formats: ["iife"],
      name: "ClaimTraceContent",
      fileName: () => "content.js",
    },
  },
});
