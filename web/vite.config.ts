import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import legacy from "@vitejs/plugin-legacy";

// 개발: 서버(127.0.0.1:8000)로 /api를 넘긴다. 운영: Caddy가 /api를 서버로, 나머지는 정적 파일로.
export default defineConfig({
  plugins: [
    react(),
    // 구형 webOS(StanbyME) 브라우저 대비 (PLAN 1.1)
    legacy({ targets: ["defaults", "chrome >= 68", "not IE 11"] }),
  ],
  server: {
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
});
