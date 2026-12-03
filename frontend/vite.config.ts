import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the dashboard talks to the backend through this proxy, so no CORS setup is needed.
const backend = process.env.VITE_BACKEND_URL ?? "http://localhost:8000";

const proxy = { "/api": { target: backend, changeOrigin: true }, "/health": { target: backend, changeOrigin: true } };

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, host: true, proxy },
  preview: { port: 5173, host: true, proxy },
});
