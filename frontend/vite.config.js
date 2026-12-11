import { fileURLToPath } from 'node:url'
import { defineConfig, searchForWorkspaceRoot } from 'vite'
import react from '@vitejs/plugin-react'
import { studioModuleBoundaries } from './check-module-boundaries.js'

export default defineConfig({
  plugins: [react(), studioModuleBoundaries()],
  server: {
    port: 5173,
    fs: {
      allow: [searchForWorkspaceRoot(process.cwd()),
        fileURLToPath(new URL('../assets/cover-styles.json', import.meta.url)),
        fileURLToPath(new URL('../assets/cover-presets.json', import.meta.url))],
    },
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8765',
        changeOrigin: true,
      },
    },
  },
})
