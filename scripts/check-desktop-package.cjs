/** 解包桌面安装包，启动包内服务，核对健康检查、首页和无模型降级。作者：张彦龙 */
const { spawn, execFileSync } = require('node:child_process')
const { createHash } = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { createInterface } = require('node:readline')
const { chromium } = require('playwright')
const { stopServer } = require('./browser-harness.cjs')

function arg(name) {
  const index = process.argv.indexOf(name)
  return index >= 0 ? process.argv[index + 1] : ''
}

function sha256(file) {
  const hash = createHash('sha256')
  hash.update(fs.readFileSync(file))
  return hash.digest('hex')
}

function unpack(archive, dest, platform) {
  fs.mkdirSync(dest, { recursive: true })
  if (platform === 'mac') {
    execFileSync('ditto', ['-x', '-k', archive, dest], { stdio: 'inherit' })
    fs.writeFileSync(path.join(dest, '.metadata_never_index'), '')
    try {
      execFileSync('xattr', ['-cr', dest], { stdio: 'inherit' })
    } catch {
      // 解包目录没有扩展属性时继续启动冒烟。
    }
    return
  }
  const python = process.platform === 'win32' ? 'python' : 'python3'
  execFileSync(
    python,
    ['-X', 'utf8', '-c', 'import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])', archive, dest],
    { stdio: 'inherit', windowsHide: true },
  )
}

function pythonWorks(exe) {
  try {
    execFileSync(exe, ['-Es', '-c', 'import sys,sqlite3,ssl; raise SystemExit(sys.version_info < (3, 10))'], {
      stdio: 'ignore',
      windowsHide: true,
      timeout: 8000,
    })
    return true
  } catch {
    return false
  }
}

function resolveMacPython() {
  const candidates = []
  if (process.env.RESOFT_PYTHON) candidates.push(process.env.RESOFT_PYTHON)
  if (process.env.pythonLocation) candidates.push(path.join(process.env.pythonLocation, 'bin', 'python3'))
  candidates.push('python3', '/opt/homebrew/bin/python3', '/usr/local/bin/python3', '/usr/bin/python3')
  for (const exe of candidates) {
    if (pythonWorks(exe)) return exe
  }
  throw Error('未找到可用的 Python 3.10 或更高版本')
}

function locate(unpacked, platform) {
  if (platform === 'windows') {
    const bundle = path.join(unpacked, 'RegPilot')
    return {
      app: path.join(bundle, 'resources', 'app'),
      python: path.join(bundle, 'resources', 'python', 'python.exe'),
      launcher: path.join(bundle, 'RegPilot.exe'),
    }
  }
  const bundle = path.join(unpacked, 'RegPilot.app')
  return {
    app: path.join(bundle, 'Contents', 'Resources', 'app'),
    python: resolveMacPython(),
    launcher: path.join(bundle, 'Contents', 'MacOS', 'RegPilot'),
  }
}

function isolatedEnv(dataDir) {
  const env = { ...process.env }
  for (const name of Object.keys(env)) {
    if (/^(RESOFT_|OPENAI_|REGPILOT_)/.test(name) && name !== 'RESOFT_PYTHON') delete env[name]
  }
  env.RESOFT_DATA_DIR = dataDir
  env.RESOFT_TOKEN = ''
  env.RESOFT_OLLAMA_PORT = '0'
  env.RESOFT_MODEL = ''
  env.RESOFT_MODELS_DIR = ''
  env.RESOFT_MODEL_HUB = '0'
  env.RESOFT_SPEECH_STUB = '1'
  env.RESOFT_KEYCHAIN = 'memory'
  env.RESOFT_DEPLOY_CONFIG = ''
  env.RESOFT_LIBRARY_KEY_FILE = ''
  env.PYTHONUTF8 = '1'
  env.PYTHONUNBUFFERED = '1'
  return env
}

function dumpHang(child, python, app) {
  console.error('启动诊断 python=' + python)
  console.error('启动诊断 app=' + app)
  try {
    console.error('启动诊断 app 目录：' + fs.readdirSync(app).join(','))
  } catch (error) {
    console.error('启动诊断无法列出 app 目录：' + (error.message || error))
  }
  if (!child || !child.pid) return
  try {
    execFileSync('ps', ['-p', String(child.pid), '-o', 'pid,stat,etime,command'], { stdio: 'inherit' })
  } catch {
    // 进程可能已经退出。
  }
  if (process.platform === 'darwin') {
    try {
      execFileSync('sample', [String(child.pid), '1'], { stdio: 'inherit', timeout: 15000 })
    } catch {
      // 采样失败时仍返回原来的启动错误。
    }
  }
}

async function waitReady(child, timeout) {
  const stopped = new Promise((resolve) => child.once('close', (code, signal) => resolve(signal || code)))
  const service = { child, stopped }
  child.stdin?.on('error', () => {})
  const lines = createInterface({ input: child.stdout, crlfDelay: Infinity })
  let timer
  let output = 0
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
        output++
        const match = /^RESOFT_READY (\d{1,5})$/.exec(line)
        if (match && +match[1] > 0 && +match[1] <= 65535) {
          resolve({ ...service, url: 'http://127.0.0.1:' + Number(match[1]) })
        }
      })
    })
  } finally {
    clearTimeout(timer)
    lines.close()
    child.stdout.resume()
  }
}

async function startPackaged(python, app, dataDir) {
  const env = isolatedEnv(dataDir)
  execFileSync(python, ['-B', '-Es', '-X', 'utf8', '-c', 'import server.app; print("imported-server-app")'], {
    cwd: app,
    env,
    stdio: 'inherit',
    windowsHide: true,
    timeout: 30000,
  })
  const child = spawn(
    python,
    ['-B', '-Es', '-X', 'utf8', '-u', '-m', 'server.app', '--port', '0', '--parent-pipe'],
    {
      cwd: app,
      env,
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    },
  )
  let stderr = ''
  child.stderr.on('data', (chunk) => {
    stderr += chunk.toString('utf8')
    process.stderr.write(chunk)
  })
  const timeout = process.platform === 'win32' ? 45000 : 90000
  try {
    return await waitReady(child, timeout)
  } catch (error) {
    dumpHang(child, python, app)
    if (stderr.trim()) console.error(stderr.trim())
    await stopServer({ child, stopped: new Promise((resolve) => child.once('close', resolve)) })
    throw error
  }
}

async function probe(url) {
  const health = await fetch(url + '/api/health')
  if (!health.ok) throw Error('健康检查失败：HTTP ' + health.status)
  const body = await health.json()
  if (!body || body.ok !== true) throw Error('健康检查未返回 ok')
  const home = await fetch(url + '/')
  if (!home.ok) throw Error('首页无法打开：HTTP ' + home.status)
  const html = await home.text()
  if (!html.includes('RegPilot') && !html.includes('root')) throw Error('首页内容不符合工作台页面')
  const state = await (await fetch(url + '/api/state')).json()
  if (!state.model || state.model.available) throw Error('无模型环境下 /api/state 仍报告模型可用')
}

async function checkUi(url) {
  const browser = await chromium.launch({
    executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
  })
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 950 } })
    page.setDefaultTimeout(15000)
    await page.goto(url)
    const { enterWorkbench } = require('./enter-workbench.cjs')
    await enterWorkbench(page, '华东银行监管报送项目')
    await page.getByText('内置调度 · 13 个智能体', { exact: true }).first().waitFor({ state: 'visible' })
    await page.locator('aside button[title="模型与语音"]').click()
    await page.getByText('当前对话模型：未就绪。', { exact: false }).first().waitFor({ state: 'visible' })
    await page.getByText('无对话模型时，规划、复核建议和问数退回内置规则', { exact: false }).first().waitFor({
      state: 'visible',
    })
  } finally {
    await browser.close()
  }
}

async function main() {
  const platform = arg('--platform')
  const archive = path.resolve(arg('--archive'))
  if (!['windows', 'mac'].includes(platform) || !archive || !fs.existsSync(archive)) {
    throw Error('用法：node scripts/check-desktop-package.cjs --platform windows|mac --archive <安装包>')
  }
  const digest = sha256(archive)
  const marker = archive + '.sha256'
  if (fs.existsSync(marker)) {
    const recorded = fs.readFileSync(marker, 'utf8').trim().split(/\s+/)[0]
    if (recorded !== digest) throw Error('安装包摘要与记录不一致')
  }
  const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'regpilot-pack-'))
  const unpacked = path.join(scratch, 'unpacked')
  const dataDir = path.join(scratch, 'data')
  fs.mkdirSync(dataDir)
  let server
  try {
    unpack(archive, unpacked, platform)
    const files = locate(unpacked, platform)
    for (const file of [
      files.app,
      files.launcher,
      path.join(files.app, 'dist/index.html'),
      path.join(files.app, 'server/app.py'),
      path.join(files.app, 'server/__init__.py'),
      path.join(files.app, 'server/workbench.py'),
    ]) {
      if (!fs.existsSync(file)) throw Error('解包后缺少 ' + file)
    }
    if (platform === 'windows' && !fs.existsSync(files.python)) throw Error('解包后缺少内置 Python')
    if (!pythonWorks(files.python)) throw Error('启动冒烟需要 Python 3.10 或更高版本')
    console.log(JSON.stringify({ python: files.python, app: files.app }))
    server = await startPackaged(files.python, files.app, dataDir)
    await probe(server.url)
    await checkUi(server.url)
    console.log(
      JSON.stringify({
        platform,
        archive: path.basename(archive),
        sha256: digest,
        bytes: fs.statSync(archive).size,
        health: true,
        home: true,
        fallback: '内置调度 / 未就绪',
      }),
    )
  } finally {
    await stopServer(server)
    fs.rmSync(scratch, { recursive: true, force: true })
  }
}

main().catch((error) => {
  console.error(error.message || error)
  process.exitCode = 1
})
