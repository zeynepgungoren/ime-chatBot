import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Derlenen arayüzü FastAPI sunar: backend/app/static/web -> /static/web/
// Geliştirmede (npm run dev) API istekleri yerel FastAPI sunucusuna yönlendirilir.
const API = 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: '/static/web/',
  build: {
    outDir: '../backend/app/static/web',
    emptyOutDir: true,
    // İki sayfa: öğrenci arayüzü (index.html) ve yönetici paneli (admin.html)
    rollupOptions: { input: { main: 'index.html', admin: 'admin.html' } },
  },
  server: {
    proxy: {
      '/chat': API,
      '/faq': API,
      '/templates': API,
      '/health': API,
      '/calendar': API,
      '/admin/api': API,
    },
  },
})
