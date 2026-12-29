const { join } = require('node:path')
const { spawn } = require('node:child_process')
const { createInterface } = require('node:readline')

// A readiness line may span several pipe reads (including part of the port on Windows).
// Wait for process close before the caller removes the disposable database.
async function ready(child, timeout = process.platform === 'win32' ? 45000 : 20000) {
  const stopped = new Promise((resolve) => child.once('close', (code, signal) => resolve(signal || code)))
  const service = { child, stopped }
  child.stdin?.on('error', () => {})
  const lines = createInterface({ input: child.stdout, crlfDelay: Infinity })
  let timer,
    output = 0
  lines.on('line', () => output++)
  try {
    return await new Promise((resolve, reject) => {
      timer = setTimeout(
        () =>
          reject(
            Error(
              'Waiting for a complete sandbox readiness line timed out after ' +
                timeout +
                ' ms (' +
                output +
                ' lines received)',
            ),
          ),
        timeout,
      )
      child.once('error', reject)
      stopped.then((code) => reject(Error('Sandbox stopped before readiness (' + code + ')')))
      lines.on('line', (line) => {
        const m = /^RESOFT_READY (\d{1,5})$/.exec(line)
        if (m && +m[1] > 0 && +m[1] <= 65535) resolve({ ...service, url: 'http://127.0.0.1:' + Number(m[1]) })
      })
    })
  } catch (e) {
    await stopServer(service)
    throw e
  } finally {
    clearTimeout(timer)
    lines.close()
    child.stdout.resume()
  }
}

async function startServer(
  directory,
  releaseFixture = false,
  useBundledModel = false,
  martFixture = false,
) {
  const child = spawn(
    process.platform === 'win32' ? 'python' : 'python3',
    [
      '-X',
      'utf8',
      '-u',
      ...(releaseFixture
        ? ['scripts/release-fixture.py']
        : ['-m', 'server.app', '--port', '0', '--parent-pipe']),
    ],
    {
      env: {
        ...process.env,
        RESOFT_DATA_DIR: directory,
        RESOFT_OLLAMA_PORT: useBundledModel ? '' : '0',
        RESOFT_TOKEN: '',
        RESOFT_DEPLOY_CONFIG: '',
        RESOFT_DBX_CONFIG: martFixture ? join(directory, 'mart-views.json') : '',
        RESOFT_LIBRARY_KEY_FILE: '',
        RESOFT_MODEL: '',
        RESOFT_MODEL_HUB: '0',
        RESOFT_SPEECH_STUB: '1',
        RESOFT_KEYCHAIN: 'memory',
      },
      stdio: [releaseFixture ? 'ignore' : 'pipe', 'pipe', 'inherit'],
      windowsHide: true,
    },
  )
  return ready(child)
}

async function stopServer(service) {
  if (!service) return
  const { child, stopped } = service
  if (child.pid && child.exitCode === null && child.signalCode === null) {
    if (child.stdin) child.stdin.end()
    else child.kill()
  }
  const force = setTimeout(() => child.kill('SIGKILL'), 4000)
  try {
    await stopped
  } finally {
    clearTimeout(force)
  }
}
module.exports = { startServer, stopServer, ready }
