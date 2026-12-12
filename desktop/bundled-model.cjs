// Only the pinned Qwen3 manifest and its exact layers can enter the application.
// Use a private writable copy in user data so Ollama never changes signed resources.
const fs = require('node:fs')
const path = require('node:path')
const { createHash, randomUUID } = require('node:crypto')

const manifest = 'manifests/registry.ollama.ai/library/qwen3/0.6b'
const version = '7df6b6e09427a769808717c0a93cadc4ae99ed4eb8bf5ca557c90846becea435'

function sha256(file) {
  const digest = createHash('sha256')
  const fd = fs.openSync(file, 'r')
  try {
    const block = Buffer.allocUnsafe(1024 * 1024)
    let size
    while ((size = fs.readSync(fd, block)) > 0) digest.update(block.subarray(0, size))
    return digest.digest('hex')
  } finally {
    fs.closeSync(fd)
  }
}

function installFile(from, to, expected) {
  if (fs.existsSync(to) && fs.lstatSync(to).isFile() && sha256(to) === expected) return
  fs.mkdirSync(path.dirname(to), { recursive: true, mode: 0o700 })
  const staged = to + '.' + randomUUID()
  try {
    fs.copyFileSync(from, staged, fs.constants.COPYFILE_FICLONE)
    if (sha256(staged) !== expected) throw Error('内置模型文件校验失败。')
    fs.renameSync(staged, to)
  } finally {
    fs.rmSync(staged, { force: true })
  }
}

function copyModel(source, dest) {
  const from = path.join(source, manifest)
  if (!fs.existsSync(from)) return null
  const raw = fs.readFileSync(from)
  if (createHash('sha256').update(raw).digest('hex') !== version) {
    throw Error('Qwen3 模型清单与锁定版本不匹配。')
  }
  const { config, layers } = JSON.parse(raw)
  let license
  for (const layer of [config, ...layers]) {
    const hash = layer.digest.slice('sha256:'.length)
    const file = 'blobs/sha256-' + hash
    installFile(path.join(source, file), path.join(dest, file), hash)
    if (layer.mediaType.endsWith('.license')) license = path.join(dest, file)
  }
  installFile(from, path.join(dest, manifest), version)
  return { license }
}

module.exports = { copyModel }
