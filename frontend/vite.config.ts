/// <reference types="vitest/config" />
import { svelte } from '@sveltejs/vite-plugin-svelte'
import { resolve } from 'node:path'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [svelte()],
  build: {
    // livekit-client is most of the Listener bundle; it comes from the local server only
    chunkSizeWarningLimit: 700,
    rollupOptions: {
      // The Listener page (/) and the QR page (/qr), PROJ-4; the Operator view (/operator), PROJ-5
      input: {
        listener: resolve(import.meta.dirname, 'index.html'),
        qr: resolve(import.meta.dirname, 'qr.html'),
        operator: resolve(import.meta.dirname, 'operator.html'),
      },
    },
  },
  server: {
    // Dev server forwards API calls to the FastAPI backend.
    proxy: { '/health': 'http://localhost:8000', '/api': 'http://localhost:8000' },
  },
  test: {
    include: ['src/**/*.test.ts'],
  },
})
