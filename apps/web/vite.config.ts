import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const apiTarget = process.env.DEV_API_TARGET ?? "http://127.0.0.1:8080";

export default defineConfig({
  plugins: [react()],
  build: { rollupOptions: { output: { manualChunks: { graph: ["cytoscape"] } } } },
  server: { proxy: {
    "/api": { target: apiTarget, changeOrigin: false },
    "/healthz": { target: apiTarget, changeOrigin: false },
  } },
});
