import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, forward API calls to the gateway started by docker compose (port 8080).
const api = "http://localhost:8080";
const prefixes = ["/auth", "/tx", "/budgets", "/benchmark", "/assistant", "/admin"];

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: Object.fromEntries(prefixes.map((p) => [p, api])),
  },
});
