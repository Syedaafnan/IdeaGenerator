import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const gateway = process.env.GATEWAY_URL || "http://127.0.0.1:18080";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": gateway } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./tests/setup.js"],
    css: false,
  },
});
