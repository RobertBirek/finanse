import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath, URL } from "node:url";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  server: {
    port: 5173,
    ...(process.env.FINANSE_LIVE_VITE === "1" && {
      allowedHosts: ["finanse.birek.online"],
      hmr: { protocol: "wss", clientPort: 443 },
      fs: { strict: true, deny: [".env", ".env.*", "*.{crt,pem}", "**/.git/**"] },
    }),
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
      },
    },
  },
  ...(process.env.FINANSE_LIVE_VITE === "1" && {
    cacheDir: "/tmp/finanse-vite-cache",
    envDir: "/tmp/finanse-vite-no-env",
  }),
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    exclude: ["**/node_modules/**", "**/dist/**", "**/e2e/**"],
  },
  build: {
    sourcemap: true,
  },
});
