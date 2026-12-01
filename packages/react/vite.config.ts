import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Library build for React apps: React stays a peer dependency.
export default defineConfig({
  plugins: [react()],
  build: {
    lib: { entry: "src/index.ts", formats: ["es"], fileName: "index", cssFileName: "agent-harness" },
    rollupOptions: { external: [/^react($|\/)/, /^react-dom($|\/)/, "marked", "dompurify", "@agent-harness/client"] },
    emptyOutDir: true,
  },
});
