// §20, §15.5 — MV3 multi-entry Vite build

import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "path";
import { fileURLToPath } from "url";

const __dirname = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig(({ mode }) => {
  // Load extension/.env (and .env.local etc.) so VITE_BACKEND_URL is available
  // at build time. loadEnv also picks up a matching shell/process.env value.
  const env = loadEnv(mode, __dirname, "");
  const backendUrl = env.VITE_BACKEND_URL || process.env.VITE_BACKEND_URL || "";

  return {
    plugins: [react()],
    build: {
      outDir: "dist",
      emptyOutDir: true,
      rollupOptions: {
        input: {
          // Content script and background must be IIFE bundles (no ESM imports
          // at runtime in MV3 content script context)
          content: resolve(__dirname, "content.ts"),
          background: resolve(__dirname, "background.ts"),
          // Sidebar is a full React SPA — HTML entry for Vite's HTML plugin
          sidebar: resolve(__dirname, "sidebar/index.html"),
        },
        output: {
          // Flat output for content.js and background.js (manifest references
          // them as top-level paths in dist/)
          entryFileNames: (chunk) => {
            if (chunk.name === "content" || chunk.name === "background") {
              return "[name].js";
            }
            return "sidebar/[name]-[hash].js";
          },
          chunkFileNames: "chunks/[name]-[hash].js",
          assetFileNames: "assets/[name]-[hash].[ext]",
        },
      },
    },
    define: {
      // Injected at build time from extension/.env (VITE_BACKEND_URL)
      "import.meta.env.VITE_BACKEND_URL": JSON.stringify(backendUrl),
    },
  };
});
