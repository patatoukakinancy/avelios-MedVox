import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Same-origin in the browser, so the backend needs no CORS setup.
    proxy: {
      '/patients': 'http://127.0.0.1:8000',
      '/evaluate': 'http://127.0.0.1:8000',
      '/generate-case': 'http://127.0.0.1:8000',
      '/cases': 'http://127.0.0.1:8000',
      '/submissions': 'http://127.0.0.1:8000',
      '/ws': { target: 'ws://127.0.0.1:8000', ws: true },
    },
  },
})
