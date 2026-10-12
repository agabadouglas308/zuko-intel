import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// All backend API route prefixes. Any request under these paths is
// proxied to the FastAPI backend. Everything else is served by the
// SPA. Add a new prefix here when a new backend module is introduced.
const API_PREFIXES = [
  'auth',
  'missions',
  'mission',
  'sim',
  'sandbox',
  'agent',
  'tools',
  'tool',
  'approval',
  'audit',
  'health',
  'perception',
  'decision-audit',
  'reactive',
  'reaction-policy',
  'fleet',
  'tracks',
  'compliance',
  'system',
  'nations',
  'i18n',
]

// Regex: /(auth|missions|...)/...
const API_PATTERN = new RegExp(`^/(${API_PREFIXES.join('|')})(/|$)`)

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      [API_PATTERN.source]: {
        target: 'http://localhost:8001',
        changeOrigin: true,
        ws: true,
        // Serve index.html for HTML navigations (e.g. F5 on /missions/:id/debrief).
        // Only proxy XHR/fetch requests to the backend.
        bypass: (req) => {
          const accept = req.headers.accept || ''
          if (accept.includes('text/html')) {
            return req.url
          }
          return undefined
        },
      },
    },
  },
})
