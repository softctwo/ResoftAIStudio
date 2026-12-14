import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const read = (file) => readFileSync(fileURLToPath(new URL('../' + file, import.meta.url)), 'utf8')
const { version } = JSON.parse(read('package.json'))
const source =
  process.env.RESOFT_SOURCE_URL ||
  'https://github.com/softctwo/ResoftAIStudio/archive/refs/tags/v' + version + '.zip'
const address = new URL(source)
if (address.protocol !== 'https:' || address.username || address.password || address.search || address.hash) {
  throw new Error('请为当前构建提供不含凭证、查询参数或锚点的 HTTPS 源码地址')
}
export const release = { version, source: address.href }
export function notices() {
  const name = 'RegPilot-LICENSE.txt'
  const dependencies = ['react', 'react-dom', 'scheduler', 'lucide-react', 'pdfjs-dist']
  function contents() {
    const parts = dependencies.flatMap((dep) => {
      const folder = 'node_modules/' + dep + '/'
      return [dep + ' ' + JSON.parse(read(folder + 'package.json')).version, read(folder + 'LICENSE')]
    })
    return ['RegPilot ' + version, release.source, read('NOTICE'), read('LICENSE'), ...parts].join('\n\n')
  }
  return {
    name: 'regpilot-licenses',
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: name, source: contents() })
    },
    configureServer(server) {
      server.middlewares.use('/' + name, (req, res, next) => {
        if (req.method !== 'GET') return next()
        res.setHeader('Content-Type', 'text/plain; charset=utf-8')
        res.end(contents())
      })
    },
  }
}
