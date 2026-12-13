const { spawn } = require('node:child_process')
const { once } = require('node:events')

async function startServer(directory, releaseFixture = false) {
  const child = spawn(
    process.platform === 'win32' ? 'python' : 'python3',
    releaseFixture ? ['scripts/release-fixture.py'] : ['-m', 'server.app', '--port', '0'],
    {
      env: {
        ...process.env,
        RESOFT_DATA_DIR: directory,
        RESOFT_OLLAMA_PORT: '0',
        RESOFT_TOKEN: '',
        RESOFT_DEPLOY_CONFIG: '',
        RESOFT_LIBRARY_KEY_FILE: '',
        RESOFT_MODEL: '',
      },
      stdio: ['ignore', 'pipe', 'inherit'],
    },
  )
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      child.kill()
      reject(Error('server did not start'))
    }, 15000)
    child.once('exit', () => {
      clearTimeout(timer)
      reject(Error('server stopped'))
    })
    child.stdout.on('data', (data) => {
      const m = String(data).match(/RESOFT_READY (\d+)/)
      if (m) {
        clearTimeout(timer)
        resolve({ child, url: 'http://127.0.0.1:' + m[1] })
      }
    })
  })
}

async function stopServer(service) {
  if (!service || service.child.exitCode !== null || service.child.signalCode !== null) return
  const exited = once(service.child, 'exit')
  service.child.kill()
  await exited
}
module.exports = { startServer, stopServer }
