// Both packaging targets use the same allowlist. A checkout can also contain real
// working directories, credentials and test evidence, none of which are application files.
const fs = require('node:fs')
const { execFileSync } = require('node:child_process')
const path = require('node:path')
const { copyModel } = require('./bundled-model.cjs')
const root = path.resolve(__dirname, '..')
const version = require('../package.json').version
const product = 'RegPilot'
const desktop = [
  'main.cjs',
  'endpoints.cjs',
  'hub.cjs',
  'hub-preload.cjs',
  'hub.css',
  'hub.html',
  'connection.cjs',
  'bundled-model.cjs',
  'preferences.cjs',
  'preload.cjs',
  'reference-window.cjs',
  'reference-preload.cjs',
  'ocr.cjs',
  'vault.cjs',
  'workspaces.cjs',
]
const samples = [
  'README.md',
  'compliance.csv',
  'dictionary.csv',
  'east.csv',
  'history.csv',
  'initial.csv',
  'mapping.csv',
  'policy.txt',
  'test.csv',
]

function selected(rel) {
  return (
    [
      /^(LICENSE|NOTICE|dist\/RegPilot-LICENSE\.txt)$/,
      /^server\/(?!test_)[a-zA-Z0-9_]+\.py$/,
      /^dist\/(index\.html|references\.html|mark\.svg|hero\.png|agents\.png)$/,
      /^dist\/assets\/[A-Za-z0-9_.-]+\.(css|js)$/,
      /^dist\/pdfjs\/(LICENSE\.txt|pdf\.worker\.js)$/,
      /^dist\/pdfjs\/(cmaps|standard_fonts|wasm)\/(?:LICENSE[A-Z0-9_]*|[A-Za-z0-9_.-]+\.(bcmap|pfb|ttf|wasm|js))$/,
    ].some((test) => test.test(rel)) ||
    desktop.some((name) => rel === 'desktop/' + name) ||
    samples.some((name) => rel === 'server/samples/' + name)
  )
}

function packageApp(resources, target, includeModel = true) {
  const app = path.join(resources, 'app')
  const copy = (rel) => {
    const source = path.join(root, rel)
    const dest = path.join(app, rel)
    if (!selected(rel) || !fs.lstatSync(source).isFile()) throw Error('未登记的发行文件 ' + rel)
    fs.mkdirSync(path.dirname(dest), { recursive: true })
    fs.copyFileSync(source, dest)
  }
  copy('NOTICE')
  copy('LICENSE')
  for (const name of desktop) copy('desktop/' + name)
  for (const name of samples) copy('server/samples/' + name)
  for (const name of fs.readdirSync(path.join(root, 'server'))) {
    if (selected('server/' + name)) copy('server/' + name)
  }
  for (const dir of [
    'dist',
    'dist/assets',
    'dist/pdfjs',
    'dist/pdfjs/cmaps',
    'dist/pdfjs/standard_fonts',
    'dist/pdfjs/wasm',
  ]) {
    const base = path.join(root, dir)
    if (!fs.lstatSync(base).isDirectory()) throw Error('无效构建目录 ' + dir)
    for (const name of fs.readdirSync(base)) {
      const rel = dir + '/' + name
      if (selected(rel)) copy(rel)
      else if (!fs.lstatSync(path.join(base, name)).isDirectory()) throw Error('前端产物来源待核实 ' + rel)
    }
  }
  for (const name of [
    'server/app.py',
    'dist/RegPilot-LICENSE.txt',
    'dist/index.html',
    'dist/references.html',
    'dist/pdfjs/pdf.worker.js',
    'dist/mark.svg',
    'dist/pdfjs/cmaps/UniGB-UCS2-H.bcmap',
  ]) {
    if (!fs.existsSync(path.join(app, name))) throw Error('缺少发行文件 ' + name)
  }
  fs.writeFileSync(
    path.join(app, 'package.json'),
    JSON.stringify({
      name: 'regpilot',
      productName: product,
      version,
      license: 'AGPL-3.0-only',
      author: '张彦龙',
      main: 'desktop/main.cjs',
    }),
  )
  const python = process.env.RESOFT_BUILD_PYTHON || (process.platform === 'win32' ? 'python' : 'python3')
  execFileSync(
    python,
    [
      '-X',
      'utf8',
      path.join(root, 'scripts/fetch-pageindex.py'),
      '--target',
      target,
      '--stage',
      path.join(app, 'index-wheels'),
      ...(process.env.RESOFT_INDEX_OFFLINE === '1' ? ['--offline'] : []),
    ],
    { stdio: 'inherit', windowsHide: true },
  )
  const model = includeModel && copyModel(path.join(root, '.data/models'), path.join(resources, 'models'))
  if (model) {
    fs.copyFileSync(model.license, path.join(resources, 'Qwen3-LICENSE.txt'))
    console.log('已校验并打包 Qwen3 0.6B 和模型许可。')
  } else console.log('本次打包客户端及实施工具，未附带本地模型。')
  return !!model
}
module.exports = { selected, packageApp, product, version, root }
