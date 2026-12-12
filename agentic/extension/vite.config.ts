// DESIGN §17.1 — MV3 multi-entry build: sidebar + options pages (React) and the
// module service worker. The content script is built separately as a classic IIFE
// (vite.content.config.ts) because chrome.scripting.executeScript injects classic scripts.
import { defineConfig, type Plugin } from "vite";
import { copyFileSync, mkdirSync } from "node:fs";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));

// Copies the MV3 manifest (kept at extension/manifest.json per DESIGN �17.1) into dist/.
function copyManifest(): Plugin {
  return {
    name: "claimtrace-copy-manifest",
    closeBundle() {
      mkdirSync(resolve(root, "dist"), { recursive: true });
      copyFileSync(resolve(root, "manifest.json"), resolve(root, "dist/manifest.json"));
    },
  };
}

export default defineConfig({
  plugins: [react(), copyManifest()],
  root: resolve(root, "src"),
  publicDir: false,
  envDir: root,
  build: {
    outDir: resolve(root, "dist"),
    emptyOutDir: true,
    target: "chrome110",
    sourcemap: false,
    rollupOptions: {
      input: {
        sidebar: resolve(root, "src/sidebar/index.html"),
        options: resolve(root, "src/options/index.html"),
        background: resolve(root, "src/background.ts"),
      },
      output: {
        entryFileNames: (chunk) =>
          chunk.name === "background" ? "background.js" : "assets/[name]-[hash].js",
        chunkFileNames: "assets/[name]-[hash].js",
        manualChunks: (id) => (id.includes("node_modules") ? "vendor" : undefined),
        assetFileNames: "assets/[name]-[hash][extname]",
      },
    },
  },
});
