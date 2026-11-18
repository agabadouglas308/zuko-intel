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
  'policy',
  'effector',
  'admin',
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
          const url = req.url || ''
          // SSO endpoints return server-side 302 redirects (to the
          // IdP, then back). They MUST reach the backend even for
          // HTML navigations, or the OIDC flow never starts.
          const SSO_ALWAYS_PROXY = ['/auth/sso/start', '/auth/sso/callback']
          if (SSO_ALWAYS_PROXY.some((p) => url.startsWith(p))) {
            return undefined
          }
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
