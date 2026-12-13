// Local-only streaming encrypted workspace transport. This module is also bundled
// with the Python server CLI. It has no Electron, npm or network dependencies.
const fs = require('node:fs')
const fsp = fs.promises
const os = require('node:os')
const path = require('node:path')
const { spawn } = require('node:child_process')
const { createInterface } = require('node:readline')
const crypto = require('node:crypto')
const { promisify } = require('node:util')
const { pipeline } = require('node:stream/promises')
const scrypt = promisify(crypto.scrypt)
const signature = Buffer.from('RegPilotVault\x01', 'ascii')
const headerSize = signature.length + 16 + 12
const tagSize = 16
const maxSize = 49 * 1024 ** 3
class Invalid extends Error {}
const invalidArchive = () => new Invalid('备份无法通过认证，请核对口令和文件完整性')
async function derive(password, header) {
  const bytes = Buffer.from(password, 'utf8')
  try {
    return await scrypt(bytes, header.subarray(signature.length, signature.length + 16), 32, {
      N: 131072,
      r: 8,
      p: 1,
      maxmem: 256 * 1024 * 1024,
    })
  } finally {
    bytes.fill(0)
  }
}
function checkPassword(password) {
  if (
    typeof password !== 'string' ||
    Array.from(password.trim()).length < 12 ||
    Array.from(password).length > 256 ||
    /[\x00-\x1f\x7f]/.test(password)
  )
    throw new Invalid('口令须为 12 至 256 个字符，不能包含换行或控制字符')
}
function io(root, python, op, location, destination, progress) {
  const args = ['-B', '-Es', '-X', 'utf8', '-u', '-m', 'server.vault_io', op, location]
  if (destination) args.push(destination)
  const worker = spawn(python, args, { cwd: root, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true })
  let details, reason
  const lines = createInterface({ input: worker.stderr })
  lines.on('line', (line) => {
    if (line.length > 16384) return
    try {
      const v = JSON.parse(line)
      if (v.result) details = v.result
      if (v.error) reason = v.error
      if (v.phase) progress(v)
    } catch {
      /* Suppress unstructured runtime errors to avoid exposing paths. */
    }
  })
  if (op !== 'create') worker.stdout.resume()
  const done = new Promise((resolve, reject) => {
    worker.once('error', () => reject(new Invalid('找不到沙箱解释器，请检查本机运行环境')))
    worker.once('close', (code) => {
      if (code === 0 && details) resolve(details)
      else reject(new Invalid(reason || '工作区检查失败，请核实数据、版本和剩余空间'))
    })
  })
  return { worker, done }
}
async function exists(filename) {
  try {
    await fsp.lstat(filename)
    return true
  } catch (e) {
    if (e.code === 'ENOENT') return false
    throw e
  }
}
async function create({ root, python, archive, data }, password, progress) {
  if (await exists(archive)) throw new Invalid('备份文件已经存在，请另选文件名')
  const header = Buffer.concat([signature, crypto.randomBytes(28)])
  progress({ phase: 'key' })
  const key = await derive(password, header)
  const cipher = crypto.createCipheriv('aes-256-gcm', key, header.subarray(-12), { authTagLength: tagSize })
  key.fill(0)
  cipher.setAAD(header)
  const staging = await fsp.mkdtemp(path.join(path.dirname(archive), '.regpilot-'))
  const tmp = path.join(staging, 'pending')
  try {
    const { worker, done } = io(root, python, 'create', data, null, progress)
    let bytes = 0
    async function* seal() {
      yield header
      for await (const block of worker.stdout) {
        bytes += block.length
        if (bytes > maxSize) throw new Invalid('备份超出单文件限制')
        yield cipher.update(block)
      }
      yield cipher.final()
      yield cipher.getAuthTag()
    }
    const out = fs.createWriteStream(tmp, { flags: 'wx', mode: 0o600 })
    const [details, writing] = await Promise.allSettled([
      done,
      pipeline(seal(), out).catch((e) => {
        worker.stdout.destroy()
        throw e
      }),
    ])
    if (writing.status === 'rejected') throw writing.reason
    if (details.status === 'rejected') throw details.reason
    const f = await fsp.open(tmp, 'r+')
    try {
      await f.sync()
    } finally {
      await f.close()
    }
    // Link is an atomic, no-replace installation. Stage on the destination volume.
    try {
      await fsp.link(tmp, archive)
    } catch (e) {
      if (e.code === 'EEXIST') throw new Invalid('备份文件已存在，请另选文件名')
      if (!['EPERM', 'EOPNOTSUPP', 'ENOTSUP', 'EXDEV'].includes(e.code)) throw e
      await fsp.copyFile(tmp, archive, fs.constants.COPYFILE_EXCL)
    }
    return { ...details.value, encryptedSize: headerSize + tagSize + bytes }
  } finally {
    await fsp.rm(staging, { force: true, recursive: true })
  }
}
async function authenticate(file, target, password, progress) {
  const stats = await file.stat()
  const size = stats.size
  if (!stats.isFile() || size <= headerSize + tagSize || size > maxSize + headerSize + tagSize)
    throw invalidArchive()
  const header = Buffer.alloc(headerSize)
  const tag = Buffer.alloc(tagSize)
  await file.read(header, 0, header.length, 0)
  await file.read(tag, 0, tag.length, size - tag.length)
  if (!header.subarray(0, signature.length).equals(signature)) throw invalidArchive()
  progress({ phase: 'key' })
  const key = await derive(password, header)
  const decipher = crypto.createDecipheriv('aes-256-gcm', key, header.subarray(-12), {
    authTagLength: tagSize,
  })
  key.fill(0)
  decipher.setAAD(header)
  decipher.setAuthTag(tag)
  const cipher = file.createReadStream({
    start: headerSize,
    end: size - 1 - tagSize,
    autoClose: false,
    highWaterMark: 1024 * 1024,
  })
  let percent = -1
  cipher.on('data', () => {
    const current = Math.floor((100 * cipher.bytesRead) / (size - headerSize - tagSize))
    if (current !== percent) {
      progress({ phase: 'authenticate', current, total: 100 })
      percent = current
    }
  })
  // This private file is never opened by a parser until final authentication succeeds.
  try {
    await pipeline(cipher, decipher, fs.createWriteStream(target, { flags: 'wx', mode: 0o600 }))
  } catch (e) {
    if (e.code === 'ENOSPC') throw new Invalid('磁盘空间不足，未恢复')
    throw invalidArchive()
  }
  return size
}

async function run(options, password, progress = () => {}) {
  const { root, python, op, data, archive, destination } = options
  if (op === 'check') return io(root, python, 'check', data, null, progress).done
  if (!['create', 'verify', 'restore'].includes(op)) throw new Invalid('不支持的工作区操作')
  checkPassword(password)
  if (op === 'create') return create(options, password, progress)
  if (op === 'restore' && (!destination || (await exists(destination))))
    throw new Invalid('恢复目录已存在或名称无效，请选择全新目录')
  const tmp = await fsp.mkdtemp(path.join(os.tmpdir(), 'regpilot-verify-'))
  const decrypted = path.join(tmp, 'verified')
  try {
    const file = await fsp.open(
      archive,
      fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW || 0) | (fs.constants.O_NONBLOCK || 0),
    )
    let size
    try {
      size = await authenticate(file, decrypted, password, progress)
    } finally {
      await file.close()
    }
    const result = await io(
      root,
      python,
      op === 'restore' && options.local ? 'local-restore' : op,
      decrypted,
      op === 'restore' ? destination : null,
      progress,
    ).done
    return { ...result, encryptedSize: size }
  } finally {
    await fsp.rm(tmp, { force: true, recursive: true })
  }
}

function errorMessage(e) {
  if (e instanceof Invalid) return e.message
  if (e.code === 'ENOSPC') return '磁盘空间不足，请释放空间后重试'
  if (e.code === 'EEXIST') return '文件或目录已存在，请更换目标位置'
  return '无法完成文件操作，请检查目录、访问权限和剩余空间'
}
module.exports = { run, checkPassword, errorMessage }
if (require.main === module) {
  // Fixed paths and secret are received from the local Python administrator CLI.
  ;(async () => {
    let input = ''
    for await (const chunk of process.stdin.setEncoding('utf8')) {
      input += chunk
      if (input.length > 32768) throw new Invalid('输入过长')
    }
    const { password, python, op, archive, destination, data } = JSON.parse(input)
    const result = await run(
      { root: path.resolve(__dirname, '..'), python, op, archive, destination, data },
      password,
    )
    process.stdout.write(JSON.stringify(result))
  })().catch((e) => {
    console.error(errorMessage(e))
    process.exitCode = 1
  })
}
