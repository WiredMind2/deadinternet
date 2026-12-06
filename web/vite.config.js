import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const api = process.env.DEADINTERNET_API || "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/experiments": { target: api },
      "/results": { target: api },
      "/starter": { target: api },
      "/suggest": { target: api },
      "/publications": { target: api },
      "/snapshots": { target: api },
      "/media": { target: api },
      "/catalog": { target: api },
      "/themes": { target: api },
      "/niches": { target: api },
      "/offers": { target: api },
      "/tracking-code-renames": { target: api },
      "/settings": { target: api },
      "/r": { target: api },
    },
  },
});
