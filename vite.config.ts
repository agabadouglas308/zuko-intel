import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// Keep this list in sync with the route prefixes registered in
// backend/main.py. tests/test_route_proxy_coverage.py fails if a backend
// prefix is missing here or in the nginx configs.
const BACKEND = 'http://localhost:8001'

const API_PREFIXES = [
  '/auth',
  '/missions',
  '/mission',
  '/sim',
  '/sandbox',
  '/agent',
  '/tools',
  '/tool',
  '/approval',
  '/audit',
  '/health',
  '/perception',
  '/decision-audit',
  '/reactive',
  '/reaction-policy',
  '/fleet',
  '/tracks',
  '/compliance',
  '/system',
  '/nations',
  '/i18n',
  '/policy',
  '/effector',
  '/admin',
]

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: Object.fromEntries(
      API_PREFIXES.map((prefix) => [
        prefix,
        { target: BACKEND, changeOrigin: true, ws: true },
      ]),
    ),
  },
})
