import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The built app (dist/) is served by the API process on one origin: that is the run and test path.
// `npm run dev` is a convenience only: Vite on 5183, API calls proxied to the server on 8010.
const API = "http://127.0.0.1:8010";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false },
  server: {
    port: 5183,
    strictPort: true,
    proxy: { "/api": API, "/health": API, "/auth": API, "/mcp": API },
  },
});
