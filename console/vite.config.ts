import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 新前端控制台。与旧 frontend(5173) 隔离,端口 5273。
// 真实联调时 /api 代理到后端(默认 9590);当前页面用 mock 数据,不依赖后端在线。
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5273,
    host: true,
    proxy: {
      '/api': {
        target: 'http://localhost:9590',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
});
