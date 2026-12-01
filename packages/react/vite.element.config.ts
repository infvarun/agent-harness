import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Standalone <agent-panel> build: bundles React so any page can use it.
export default defineConfig({
  plugins: [react()],
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
  build: {
    outDir: "dist/element",
    lib: { entry: "src/element.tsx", formats: ["es"], fileName: "agent-panel" },
    emptyOutDir: true,
  },
});
