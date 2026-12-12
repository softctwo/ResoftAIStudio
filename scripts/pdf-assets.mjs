// PDF parsing runs in the user's browser. Bundle CJK maps, standard fonts and a same-origin worker.
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
const here = createRequire(import.meta.url)
const root = path.dirname(here.resolve('pdfjs-dist/package.json'))
const base = 'pdfjs/'
const files = new Map([
  ['pdf.worker.js', 'build/pdf.worker.min.mjs'],
  ['LICENSE.txt', 'LICENSE'],
])
for (const dir of ['cmaps', 'standard_fonts', 'wasm']) {
  for (const file of fs.readdirSync(path.join(root, dir))) {
    if (dir === 'wasm' && !/(_nowasm_fallback\.js$|^LICENSE)/.test(file)) continue
    const rel = dir + '/' + file
    if (fs.lstatSync(path.join(root, rel)).isFile()) files.set(rel, rel)
  }
}

export function pdfAssets() {
  return {
    name: 'regpilot-pdf-assets',
    generateBundle() {
      for (const [name, source] of files)
        this.emitFile({
          type: 'asset',
          fileName: base + name,
          source: fs.readFileSync(path.join(root, source)),
        })
    },
    configureServer(server) {
      server.middlewares.use('/' + base, (req, res, next) => {
        const name = req.url?.split('?')[0].replace(/^\//, '')
        const local = files.get(name)
        if (!local || req.method !== 'GET') return next()
        res.setHeader(
          'Content-Type',
          name.endsWith('.js')
            ? 'text/javascript'
            : name.includes('LICENSE')
              ? 'text/plain'
              : 'application/octet-stream',
        )
        res.end(fs.readFileSync(path.join(root, local)))
      })
    },
  }
}
