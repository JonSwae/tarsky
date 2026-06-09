import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  optimizeDeps: {
    include: ["react", "react-dom/client"],
  },
  server: {
    port: 8801,
    proxy: {
      "/api": "http://127.0.0.1:8800",
    },
    warmup: {
      clientFiles: ["./src/main.jsx"],
    },
  },
  preview: {
    port: 8801,
    proxy: {
      "/api": "http://127.0.0.1:8800",
    },
  },
  test: {
    environment: "node",
  },
  plugins: [react()],
});
