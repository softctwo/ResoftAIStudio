import { defineConfig } from 'vite'
export default defineConfig({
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
