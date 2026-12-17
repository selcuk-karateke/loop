import path from "node:path";
import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// API listens on LOOP_API_PORT from .env (this project: 4317).
// Vite UI stays on 5173 so it does not collide with the API / OAuth callback host.
const apiTarget = process.env.LOOP_API_URL || "http://127.0.0.1:4317";
const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const wizardConfigPath = path.resolve(rootDir, "config", "wizard.json");

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      // Shared with pipeline — keep outside web/; alias so Vite always resolves it
      "@loop/wizard.json": wizardConfigPath,
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: false,
    fs: {
      // Shared wizard config lives at repo config/wizard.json
      allow: [rootDir],
    },
    proxy: {
      "/api": {
        target: apiTarget,
        changeOrigin: true,
        // Higgsfield / OpenRouter / FFmpeg can run for many minutes
        timeout: 0,
        proxyTimeout: 0,
      },
    },
  },
  preview: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: false,
    proxy: {
      "/api": {
        target: apiTarget,
        changeOrigin: true,
        timeout: 0,
        proxyTimeout: 0,
      },
    },
  },
});
