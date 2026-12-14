import { notices, release } from './scripts/notices.mjs'
import { defineConfig } from 'vite'
import { pdfAssets } from './scripts/pdf-assets.mjs'
export default defineConfig({
  define: { __REGPILOT_BUILD__: JSON.stringify(release) },
  plugins: [pdfAssets(), notices()],
  build: { rollupOptions: { input: { workbench: 'index.html', references: 'references.html' } } },
  server: {
    proxy: { '/api': 'http://127.0.0.1:8765' },
    fs: {
      deny: [
        '.env',
        '.env.*',
        '*.{crt,pem}',
        '**/.git/**',
        '**/.data/**',
        '**/desktop/release/**',
        '**/*.sqlite3*',
      ],
    },
  },
})
