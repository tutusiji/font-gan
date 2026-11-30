import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { localCaseFont } from './local-case-font.mjs'

export default defineConfig({
  plugins: [vue(), localCaseFont()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.FONTGEN_API_PROXY || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
