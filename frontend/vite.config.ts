/// <reference types="vitest" />
import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const backend = process.env.VITE_BACKEND_URL ?? "http://127.0.0.1:8000";

// Алиас объявлен в двух местах: здесь (резолв сборки и тестов) и в tsconfig.json
// (проверка типов) — TypeScript не меняет пути в эмите, поэтому одного `paths` мало.
// Vitest читает `resolve.alias` из этого же конфига (ADR-0029).
const src = fileURLToPath(new URL("./src", import.meta.url));

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": src },
  },
  server: {
    port: 5173,
    proxy: {
      // Версия в пути — основной адрес; прежние пути оставлены, пока они устаревшие, а не удалённые.
      "/v1": backend,
      "/check": backend,
      "/orders": backend,
      "/accounts": backend,
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: true,
  },
});
