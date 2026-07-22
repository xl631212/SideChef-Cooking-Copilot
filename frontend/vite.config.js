import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev server proxies API + video requests to the FastAPI backend on :8000,
// so the frontend can use same-origin relative URLs (/api/..., /videos/...).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://localhost:8000',
      '/videos': 'http://localhost:8000',
    },
  },
})
