// Cross-build with the exact Electron release that is locked in package-lock.json.
const fs = require('node:fs')
const path = require('node:path')
const { execFileSync } = require('node:child_process')
const { downloadArtifact } = require('@electron/get')
const { packageApp, root } = require('./package-shared.cjs')
const version = require('electron/package.json').version
const checksums = require('electron/checksums.json')
const checksum = checksums['electron-v' + version + '-win32-x64.zip']

async function build() {
  if (typeof checksum !== 'string' || !/^[0-9a-f]{64}$/.test(checksum))
    throw Error('未找到 Windows x64 Electron 锁定摘要。')
  const zip = await downloadArtifact({
    version,
    artifactName: 'electron',
    platform: 'win32',
    arch: 'x64',
    checksums,
  })
  const release = path.join(root, 'release')
  fs.mkdirSync(release, { recursive: true })
  const build = fs.mkdtempSync(path.join(release, 'work-'))
  try {
    const bundle = path.join(build, 'RegPilot')
    packageApp(path.join(bundle, 'resources'), 'windows', !process.argv.includes('--lite'))
    const python = process.env.RESOFT_BUILD_PYTHON || (process.platform === 'win32' ? 'python' : 'python3')
    execFileSync(
      python,
      ['-X', 'utf8', path.join(root, 'scripts/windows-runtime.py'), bundle, zip, checksum, version],
      { stdio: 'inherit', windowsHide: true },
    )
  } finally {
    fs.rmSync(build, { recursive: true, force: true })
  }
}
build().catch((e) => {
  console.error(e.message)
  process.exitCode = 1
})
