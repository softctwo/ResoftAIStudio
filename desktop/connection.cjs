const { randomBytes } = require('node:crypto')
const { spawnSync } = require('node:child_process')
const path = require('node:path')
const fs = require('node:fs')

function remoteConnection(env) {
  if (!env.RESOFT_SERVER_URL) return null
  const origin = require('./endpoints.cjs').httpsRoot(env.RESOFT_SERVER_URL)
  const token = env.RESOFT_TOKEN
  if (!token || !/^[!-~]{1,4096}$/.test(token)) {
    throw Error('远程模式需要有效的 RESOFT_TOKEN。')
  }
  return { origin, token }
}

function localOptions(env, appData) {
  return {
    directory: path.resolve(env.RESOFT_DATA_DIR || path.join(appData, 'sandbox')),
    token: randomBytes(32).toString('hex'),
  }
}

function pythonPath(env, resources = null) {
  const bundled =
    resources && process.platform === 'win32' ? path.join(resources, 'python', 'python.exe') : null
  const candidates = [bundled || (process.platform === 'win32' ? 'python' : 'python3')]
  // Finder's PATH doesn't normally include Homebrew.
  if (process.platform === 'darwin') {
    for (const root of ['/opt/homebrew', '/usr/local']) {
      candidates.push(path.join(root, 'bin/python3'))
      const opt = path.join(root, 'opt')
      if (fs.existsSync(opt)) {
        for (const name of fs
          .readdirSync(opt)
          .filter((i) => /^python@3\.\d+$/.test(i))
          .sort()
          .reverse()) {
          candidates.push(path.join(opt, name, 'libexec/bin/python3'))
        }
      }
    }
  }
  for (const exe of env.RESOFT_PYTHON ? [env.RESOFT_PYTHON] : candidates) {
    const check = spawnSync(
      exe,
      ['-Es', '-c', 'import sys,sqlite3,ssl; sys.exit(sys.version_info < (3,10))'],
      {
        stdio: 'ignore',
        timeout: 3000,
        windowsHide: true,
      },
    )
    if (check.status === 0) return exe
  }
  throw Error('本机沙箱需要 Python 3.10 或更高版本。请安装 Python 或设置 RESOFT_PYTHON 指向解释器。')
}

function trustedURL(url, origin, allowBlob = false) {
  try {
    const target = new URL(url)
    return (
      target.origin === origin &&
      !target.username &&
      !target.password &&
      (['https:', 'http:'].includes(target.protocol) || (allowBlob && target.protocol === 'blob:'))
    )
  } catch {
    return false
  }
}

function requestHeaders({ url, requestHeaders, resourceType }, { origin, token }) {
  if (!trustedURL(url, origin)) return { cancel: true }
  // Never inherit credentials from the page, a redirect or cached HTTP auth.
  const headers = Object.fromEntries(
    Object.entries(requestHeaders).filter(([key]) => key.toLowerCase() !== 'authorization'),
  )
  if (token && new URL(url).pathname.startsWith('/api/') && resourceType === 'xhr') {
    headers.Authorization = 'Bearer ' + token
  }
  return { requestHeaders: headers }
}

function referencePage(url, origin) {
  if (!trustedURL(url, origin)) return false
  const page = origin + '/references.html'
  return (
    url === page || (url.startsWith(page + '#') && /^#(?:huadong|[a-f0-9]{32})$/.test(url.slice(page.length)))
  )
}
function allowedApiFrame(details, owner, references, origin) {
  if (!owner || owner.isDestroyed() || details.initiatorOrigin !== origin || !details.frame) return false
  if (details.frame === owner.mainFrame) return true
  for (const view of references) {
    if (
      !view.isDestroyed() &&
      details.frame === view.webContents.mainFrame &&
      referencePage(details.frame.url, origin)
    ) {
      const path = new URL(details.url).pathname
      return path === '/api/session' || path === '/api/references' || path === '/api/reference-context'
    }
  }
  return false
}
module.exports = {
  localOptions,
  remoteConnection,
  pythonPath,
  requestHeaders,
  trustedURL,
  referencePage,
  allowedApiFrame,
}
