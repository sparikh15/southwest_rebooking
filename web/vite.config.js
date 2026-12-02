import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// /api goes to the Python server, so the browser never talks to Supabase or OpenRouter
// and there is no CORS. 127.0.0.1 rather than "localhost": newer Node resolves localhost
// to IPv6 first, and the Python server listens on IPv4.
const apiPort = process.env.PORT || 8000

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { '/api': `http://127.0.0.1:${apiPort}` },
  },
  build: { outDir: 'dist' },
  test: { environment: 'jsdom' },
})
