import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The review API runs in the container on this machine's loopback address (ADR 0013).
// Proxying keeps the screen and the API on one origin, so the API grants no CORS.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
