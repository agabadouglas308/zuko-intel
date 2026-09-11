import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      '/auth': 'http://localhost:8001',
      '/missions': {
        target: 'http://localhost:8001',
        changeOrigin: true,
        ws: true,
      },
      '/sim': {
        target: 'http://localhost:8001',
        changeOrigin: true,
        ws: true,
      },
      '/sandbox': 'http://localhost:8001',
      '/agent': 'http://localhost:8001',
      '/tools': 'http://localhost:8001',
      '/approval': 'http://localhost:8001',
      '/audit': 'http://localhost:8001',
      '/health': 'http://localhost:8001',
    },
  },
})
