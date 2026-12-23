// Vite and Vitest configuration for the CreatorIQ React frontend.
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  // Enable React fast-refresh and JSX compilation.
  plugins: [react()],
  // Run the local development server on port 5173 and proxy /api requests to FastAPI.
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
      },
    },
  },
  // Configure Vitest to use a browser-like DOM environment and global test helpers.
  test: {
    environment: "jsdom",
    setupFiles: "./src/__tests__/setup.js",
    globals: true,
    exclude: ["node_modules/**", "e2e/**"],
  },
});
