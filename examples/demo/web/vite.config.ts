import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  resolve: {
    // Use the workspace sources directly so edits show up without a library build.
    alias: {
      "@agent-harness/react": new URL("../../../packages/react/src/index.ts", import.meta.url).pathname,
      "@agent-harness/client": new URL("../../../packages/client/src/index.ts", import.meta.url).pathname,
    },
  },
  server: {
    proxy: { "/api": { target: process.env.HARNESS_SERVER ?? "http://localhost:8000", changeOrigin: true } },
  },
});
