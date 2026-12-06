import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// US-049: the web test rig. Kept in its own file so vite.config.js (and
// the production build it drives) stays untouched — vitest prefers this
// file over vite.config.js when it exists.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
  },
});
