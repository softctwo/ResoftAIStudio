// Package a local, ad-hoc signed macOS build. Runtime databases, user uploads,
// secrets, incomplete downloads and tests stay out.
const fs = require('node:fs')
const path = require('node:path')
const { copyModel } = require('./bundled-model.cjs')
const { execFileSync } = require('node:child_process')
if (process.platform !== 'darwin') throw Error('此脚本只能在 macOS 上运行。')
const root = path.resolve(__dirname, '..')
const source = path.resolve(path.dirname(require('electron')), '../..')
const dest = path.join(__dirname, 'release')
const product = 'RegPilot'
const output = path.join(dest, product + '.app')
const version = require('../package.json').version || '1.0.0'
const run = (exe, ...args) => execFileSync(exe, args, { stdio: 'inherit' })

for (const file of ['dist/index.html', 'server/app.py']) {
  if (!fs.existsSync(path.join(root, file))) throw Error('缺少 ' + file)
}
fs.mkdirSync(dest, { recursive: true })
const stage = fs.mkdtempSync(path.join(dest, 'build-'))
const bundle = path.join(stage, product + '.app')
const contents = path.join(bundle, 'Contents')
const resources = path.join(contents, 'Resources')
const app = path.join(resources, 'app')
const plist = path.join(contents, 'Info.plist')

// Compile the same vector mark used by the workbench at native macOS icon sizes.
function buildIcon() {
  const icons = path.join(stage, 'RegPilot.iconset')
  fs.mkdirSync(icons)
  const mark = fs
    .readFileSync(path.join(root, 'public/mark.svg'), 'utf8')
    .replace('<svg ', '<svg x="233" y="258" width="558" height="508" ')
  const artwork = path.join(stage, 'icon.svg')
  fs.writeFileSync(
    artwork,
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">
    <rect x="99" y="99" width="826" height="826" rx="189" fill="#fff" stroke="#dde5ef" stroke-width="3"/>
    ${mark}
  </svg>`,
  )
  for (const size of [16, 32, 128, 256, 512]) {
    for (const scale of [1, 2]) {
      const icon = path.join(icons, `icon_${size}x${size}${scale === 2 ? '@2x' : ''}.png`)
      execFileSync('/usr/bin/sips', [
        '-s',
        'format',
        'png',
        '-Z',
        String(size * scale),
        artwork,
        '--out',
        icon,
      ])
    }
  }
  run('/usr/bin/iconutil', '-c', 'icns', icons, '-o', path.join(resources, product + '.icns'))
}
try {
  run('/usr/bin/ditto', source, bundle)
  fs.rmSync(path.join(resources, 'default_app.asar'), { force: true })
  buildIcon()
  const plistInfo = JSON.parse(execFileSync('/usr/bin/plutil', ['-convert', 'json', '-o', '-', plist]))
  if (plistInfo.ElectronAsarIntegrity) run('/usr/bin/plutil', '-remove', 'ElectronAsarIntegrity', plist)
  for (const [key, value] of Object.entries({
    CFBundleIdentifier: 'cn.resoft.regpilot',
    CFBundleName: product,
    CFBundleDisplayName: product,
    CFBundleIconFile: product + '.icns',
    CFBundleExecutable: product,
    CFBundleShortVersionString: version,
    CFBundleVersion: version,
    LSApplicationCategoryType: 'public.app-category.business',
  }))
    run('/usr/bin/plutil', '-replace', key, '-string', value, plist)
  fs.renameSync(path.join(contents, 'MacOS', 'Electron'), path.join(contents, 'MacOS', product))
  fs.mkdirSync(path.join(app, 'desktop'), { recursive: true })
  for (const name of [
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
    'ocr.cjs',
    'vault.cjs',
    'workspaces.cjs',
  ]) {
    fs.copyFileSync(path.join(__dirname, name), path.join(app, 'desktop', name))
  }
  fs.writeFileSync(
    path.join(app, 'package.json'),
    JSON.stringify({
      name: 'regpilot',
      productName: product,
      version,
      main: 'desktop/main.cjs',
    }),
  )
  fs.cpSync(path.join(root, 'dist'), path.join(app, 'dist'), { recursive: true })
  fs.cpSync(path.join(root, 'server'), path.join(app, 'server'), {
    recursive: true,
    filter(file) {
      const rel = path.relative(path.join(root, 'server'), file)
      if (fs.lstatSync(file).isSymbolicLink()) return false
      return (
        !rel ||
        rel === 'samples' ||
        /^samples\/[^/]+\.(csv|sql|json|txt|md)$/.test(rel) ||
        /^(?!test_)[^/]+\.py$/.test(rel)
      )
    },
  })
  for (const file of ['LICENSE', 'LICENSES.chromium.html']) {
    const from = path.join(path.dirname(source), file)
    if (fs.existsSync(from)) fs.copyFileSync(from, path.join(resources, file))
  }
  const reader = path.join(contents, 'MacOS', 'RegPilotOCR')
  run('/usr/bin/xcrun', 'swiftc', '-O', path.join(__dirname, 'RegPilotOCR.swift'), '-o', reader)
  run('/usr/bin/codesign', '--force', '--sign', '-', '--timestamp=none', reader)
  const model = copyModel(path.join(root, '.data/models'), path.join(resources, 'models'))
  if (model) {
    fs.copyFileSync(model.license, path.join(resources, 'Qwen3-LICENSE.txt'))
    console.log('已校验并打包 Qwen3 0.6B 和模型许可。')
  } else {
    console.log('未检测到内置模型，本次仅打包客户端及实施工具。')
  }
  run('/usr/bin/codesign', '--force', '--deep', '--sign', '-', '--timestamp=none', bundle)
  run('/usr/bin/codesign', '--verify', '--deep', '--strict', bundle)
  if (fs.existsSync(output)) {
    if (!fs.existsSync(path.join(output, 'Contents/Resources/app/desktop/main.cjs'))) {
      throw Error('输出目录中已有其他应用，为防止覆盖请先将它移走。')
    }
    fs.rmSync(output, { recursive: true })
  }
  fs.renameSync(bundle, output)
  console.log('已生成本机版本 ' + output)
} finally {
  fs.rmSync(stage, { recursive: true, force: true })
}
