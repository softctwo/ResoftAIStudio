// Start a disposable HTTPS loopback proxy and team. No host certificate store is changed.
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const https = require('node:https')
const http = require('node:http')
const { execFileSync } = require('node:child_process')
const { once } = require('node:events')
const assert = require('node:assert/strict')
const { _electron } = require('playwright')
const { startServer, stopServer } = require('./browser-harness.cjs')
const { enterWorkbench, enterLibrary } = require('./enter-workbench.cjs')
const packaged = process.argv.includes('--packaged')
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'regpilot-teams-desktop-'))

async function gateway(service, requests) {
  fs.writeFileSync(
    path.join(scratch, 'device.cnf'),
    [
      '[req]',
      'prompt=no',
      'distinguished_name=test',
      'x509_extensions=san',
      '[test]',
      'CN=127.0.0.1',
      '[san]',
      'subjectAltName=IP:127.0.0.1',
      'basicConstraints=critical,CA:false',
      'extendedKeyUsage=serverAuth',
      '',
    ].join('\n'),
  )
  execFileSync(
    'openssl',
    [
      'req',
      '-x509',
      '-nodes',
      '-newkey',
      'rsa:2048',
      '-days',
      '1',
      '-keyout',
      'fixture.key',
      '-out',
      'fixture.crt',
      '-config',
      'device.cnf',
    ],
    { cwd: scratch, stdio: 'ignore' },
  )
  const key = fs.readFileSync(path.join(scratch, 'fixture.key'))
  const cert = fs.readFileSync(path.join(scratch, 'fixture.crt'), 'utf8')
  const proxy = https.createServer({ key, cert }, (req, res) => {
    requests.push({
      path: req.url.split('?')[0],
      cookie: !!req.headers.cookie,
      bearer: !!req.headers.authorization,
    })
    if (proxy.redirect) {
      res.writeHead(302, { Location: '/login/redirect' })
      res.end()
      return
    }
    const upstream = http.request(
      {
        host: '127.0.0.1',
        port: Number(new URL(service.url).port),
        path: req.url,
        method: req.method,
        headers: req.headers,
      },
      (r) => {
        res.writeHead(r.statusCode, r.headers)
        r.pipe(res)
      },
    )
    upstream.on('error', () => {
      if (!res.headersSent) res.writeHead(502)
      res.end()
    })
    req.pipe(upstream)
  })
  proxy.listen(0, '127.0.0.1')
  await once(proxy, 'listening')
  return { proxy, cert, origin: 'https://127.0.0.1:' + proxy.address().port }
}

async function trustFixture(app, cert) {
  // Test harness only. Trust exactly the freshly generated certificate for loopback.
  // This procedure runs via Playwright, never in the shipped main process.
  await app.evaluate(({ app, session }, pem) => {
    const pin = (ses) =>
      ses.setCertificateVerifyProc((req, done) => {
        const normalize = (s) => s.replace(/\s/g, '')
        done(req.hostname === '127.0.0.1' && normalize(req.certificate.data) === normalize(pem) ? 0 : -3)
      })
    pin(session.fromPartition('regpilot-check-team'))
    app.on('session-created', pin)
  }, cert)
}

async function run() {
  const directory = path.join(scratch, '测试 server')
  const user = path.join(scratch, '客户 client')
  fs.mkdirSync(directory)
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('RESOFT_')))
  env.RESOFT_DESKTOP_DIR = user
  env.RESOFT_OLLAMA_PORT = '0'
  let app, service, front
  const requests = [],
    errors = []
  const firstPage = (p) => {
    p.setDefaultTimeout(11000)
    p.on('pageerror', (e) => errors.push(e.message))
    return p
  }
  const button = (p, name) => p.getByRole('button', { name, exact: true })
  const hit = (p, name) => button(p, name).click()
  const text = (p, label) =>
    p
      .getByText(label, { exact: typeof label === 'string' })
      .first()
      .waitFor()
  const status = (p, label) => p.locator('#status').filter({ hasText: label }).waitFor()
  const launch = async (options = {}) => {
    const args = packaged
      ? ['--disable-background-networking']
      : [path.resolve(__dirname, '../desktop/main.cjs'), '--disable-background-networking']
    const executablePath = packaged
      ? process.env.REGPILOT_WINDOWS_EXE ||
        path.resolve(__dirname, '../desktop/release/RegPilot.app/Contents/MacOS/RegPilot')
      : undefined
    app = await _electron.launch({ env: { ...env, ...options }, args, executablePath, timeout: 40000 })
    app.process().stderr?.on('data', (b) => {
      for (const line of b.toString().split('\n'))
        if (line.includes('packaged UI load')) console.error(line.slice(0, 120))
    })
    const start = firstPage(await app.firstWindow())
    await app.evaluate(({ BrowserWindow, app }) => {
      // These windows stay hidden during the test. Keep their animation frames running so
      // Playwright can observe stability before a real click, including on Windows runners.
      app.on('browser-window-created', (_, w) => {
        w.webContents.setBackgroundThrottling(false)
        w.webContents.on('did-fail-load', (_, code, why, url, main) => {
          if (main && url.startsWith('file:')) console.error('packaged UI load', code, why)
        })
        w.show = () => {}
      })
      BrowserWindow.getAllWindows().forEach((w) => {
        w.webContents.setBackgroundThrottling(false)
        w.hide()
      })
    })
    return start
  }
  const pageAfter = async (callback) => {
    const [page] = await Promise.all([app.waitForEvent('window', { timeout: 13000 }), callback()])
    return firstPage(page)
  }
  const fromMenu = async () =>
    pageAfter(() =>
      app.evaluate(({ Menu }) => {
        Menu.getApplicationMenu()
          .items.find((m) => m.label === '工作空间')
          .submenu.items[0].click()
      }),
    )
  const connect = async (hub) => {
    const remote = await pageAfter(() => hit(hub, '打开团队'))
    await text(remote, '登录团队工作台')
    assert.equal(new URL(remote.url()).origin, front.origin)
    assert(
      await remote.evaluate(
        () =>
          !window.regpilotConnections &&
          !window.regpilotVault &&
          !window.regpilotOCR &&
          !window.require &&
          !window.process,
      ),
    )
    return remote
  }
  try {
    const admin = execFileSync(
      process.platform === 'win32' ? 'python' : 'python3',
      ['-X', 'utf8', '-m', 'server.team', 'init', '--data', directory, '--name', '合成管理员', '--demo'],
      { encoding: 'utf8', env },
    )
      .trim()
      .split('\n')
      .at(-1)
    assert(admin.length >= 32)
    service = await startServer(directory)
    front = await gateway(service, requests)
    let local = await launch()
    await enterWorkbench(local, '华东银行监管报送项目')
    await text(local, '项目总览')
    await local.locator('aside button[title="服务端沙箱"]').click()
    let hub = await pageAfter(() => hit(local, '连接中心'))
    await text(hub, '还没有保存团队地址')
    assert(
      await hub.evaluate(
        () => !window.regpilotVault && !window.regpilotConnections && !window.require && !window.process,
      ),
    )
    assert(await hub.evaluate(() => document.images[0].naturalWidth > 0))
    await hub.getByLabel('启动时先选择工作台').check()
    await status(hub, '先打开连接中心')
    await hit(hub, '添加团队')
    await hub.locator('#name').fill('华东交付组 · 测试环境')
    await hub.locator('#origin').fill(front.origin + '/signin')
    await hit(hub, '检查连接')
    await status(hub, '根地址')
    await hub.locator('#origin').fill(front.origin)
    await hit(hub, '检查连接')
    await status(hub, '证书')
    assert.equal(requests.length, 0)
    await hit(hub, '保存地址')
    await text(hub, front.origin)
    await app.close()
    // Chromium caches certificate validation results within the failed session.
    hub = await launch()
    await trustFixture(app, front.cert)
    await text(hub, front.origin)
    await hit(hub, '管理')
    await hit(hub, '检查连接')
    await hub.waitForFunction(() => !document.querySelector('#test').disabled)

    assert((await hub.locator('#status').innerText()).includes('已启用团队登录'))
    assert.deepEqual(requests, [{ path: '/api/health', cookie: false, bearer: false }])
    front.proxy.redirect = true
    await hit(hub, '检查连接')
    await status(hub, /无法连接|未返回团队登录提示/)
    assert.deepEqual(
      requests.map((r) => r.path),
      ['/api/health', '/api/health'],
    )
    front.proxy.redirect = false
    await hit(hub, '保存地址')
    await text(hub, front.origin)
    if (process.env.REGPILOT_SCREENSHOTS) {
      for (const [name, origin] of [
        ['总行产品组 · 联调', 'https://integration.example.org'],
        ['西南实施组 · 验收', 'https://uat.example.org:8443'],
      ]) {
        await hit(hub, '添加团队')
        await hub.locator('#name').fill(name)
        await hub.locator('#origin').fill(origin)
        await hit(hub, '保存地址')
        await text(hub, origin)
      }
      await hub.screenshot({ path: path.join(process.env.REGPILOT_SCREENSHOTS, 'ui-hub.png') })
      for (let i = 0; i < 2; i++) {
        await button(hub, '管理').last().click()
        await hit(hub, '移除地址')
        await hit(hub, '确认移除')
        await status(hub, '已移除')
      }
    }
    local = await pageAfter(() => hit(hub, '打开本机'))
    await enterWorkbench(local, '华东银行监管报送项目')
    await text(local, '项目总览')
    hub = await fromMenu()
    const remote = await connect(hub)
    await remote.locator('input[type=password]').fill(admin)
    await hit(remote, '登录')
    await enterWorkbench(remote)
    await text(remote, '项目总览')
    assert(await remote.evaluate(async () => !!(await (await fetch('/api/state')).json()).session.team))
    assert(await local.evaluate(async () => !(await (await fetch('/api/state')).json()).session?.team))
    assert(requests.some((r) => r.path === '/api/state' && r.cookie))
    assert(!requests.some((r) => r.bearer))
    const library = (p) => pageAfter(() => p.getByRole('link', { name: '专业知识库' }).click())
    const localBooks = await library(local)
    await text(localBooks, '资料查证')
    const remoteBooks = await library(remote)
    await text(remoteBooks, '资料查证')
    for (const [owner, books, team] of [
      [local, localBooks, false],
      [remote, remoteBooks, true],
    ]) {
      assert.equal(new URL(books.url()).origin, new URL(owner.url()).origin)
      assert.equal(new URL(books.url()).pathname, '/references.html')
      assert(
        await books.evaluate(
          () => !window.opener && !window.regpilotVault && !window.regpilotConnections && !window.process,
        ),
      )
      assert.equal(
        await books.evaluate(async () => (await (await fetch('/api/reference-context')).json()).session.team),
        team,
      )
      assert(
        await books.evaluate(async () =>
          fetch('/api/state').then(
            () => false,
            () => true,
          ),
        ),
      )
      await text(owner, '项目总览')
      assert.equal(await books.locator('.shell').count(), 0)
    }
    assert(!(await remoteBooks.evaluate(() => !!window.regpilotOCR)))
    assert.equal(
      await localBooks.evaluate(() => !!window.regpilotOCR),
      await local.evaluate(() => !!window.regpilotOCR),
    )
    assert(requests.some((r) => r.path === '/api/references' && r.cookie))
    await hit(localBooks, '载入三库演练')
    await text(localBooks, '贷款明细填报说明 · 合成')
    await localBooks.getByLabel('知识查证内容').fill('保留查证进度')
    await local.getByRole('link', { name: '专业知识库' }).click()
    await localBooks.waitForFunction(() => document.querySelector('.ref-root') !== null)
    assert.equal(app.windows().length, 4)
    assert.equal(await localBooks.getByLabel('知识查证内容').inputValue(), '保留查证进度')
    await Promise.all([
      localBooks.waitForEvent('close'),
      hit(localBooks, '返回交付').catch((e) => {
        if (!localBooks.isClosed()) throw e
      }),
    ])
    await remoteBooks.close()
    await text(local, '项目总览')
    assert(!(await remote.evaluate(() => JSON.stringify(localStorage))).includes(admin))
    assert(
      await remote.evaluate(
        async (url) =>
          fetch(url + '/api/health').then(
            () => false,
            () => true,
          ),
        new URL(local.url()).origin,
      ),
    )
    await remote.evaluate(() => {
      document.title = '本机工作台'
    })
    const title = await app.evaluate(({ BrowserWindow }) =>
      BrowserWindow.getAllWindows()
        .find((w) => w.webContents.getURL().startsWith('https:'))
        .getTitle(),
    )
    assert(title.includes(new URL(front.origin).host))
    hub = await fromMenu()
    await text(hub, '已打开')
    assert(await button(hub, '管理').isDisabled())
    // Switching to an already-open team closes the hub inside its click handler.
    // Windows may deliver the close before Playwright acknowledges the click.
    await Promise.all([
      hub.waitForEvent('close'),
      hit(hub, '切回团队').catch((e) => {
        if (!hub.isClosed() || !e.message.includes('has been closed')) throw e
      }),
    ])
    assert(!remote.isClosed() && !local.isClosed())
    await text(remote, '项目总览')
    assert.equal(app.windows().length, 2)
    const companion = await library(remote)
    await text(companion, '资料查证')
    await Promise.all([companion.waitForEvent('close'), remote.close()])
    hub = await fromMenu()
    await text(hub, front.origin)
    const second = await connect(hub)
    assert.equal(await second.locator('input[type=password]').inputValue(), '')
    assert(!requests.some((r) => r.path === '/api/health' && (r.cookie || r.bearer)))
    assert.equal(await local.evaluate(async () => (await fetch('/api/health')).status), 200)
    await app.close()
    app = null
    const saved = JSON.parse(fs.readFileSync(path.join(user, 'team-addresses.json'), 'utf8'))
    assert.equal(saved.chooser, true)
    assert.deepEqual(Object.keys(saved.profiles[0]).sort(), ['id', 'name', 'origin'])
    assert(!JSON.stringify(saved).includes(admin))
    const n = requests.length
    hub = await launch({ RESOFT_PYTHON: path.join(scratch, 'missing') })
    await text(hub, front.origin)
    assert.equal(n, requests.length)
    await hit(hub, '打开本机')
    await status(hub, 'Python')
    await hit(hub, '管理')
    await hit(hub, '移除地址')
    await hit(hub, '确认移除')
    await text(hub, '还没有保存团队地址')
    await app.close()
    app = null
    hub = await launch()
    await text(hub, '还没有保存团队地址')
    const work = await pageAfter(() => hit(hub, '打开本机'))
    await enterWorkbench(work, '华东银行监管报送项目')
    await text(work, '项目总览')
    assert.deepEqual(errors, [])
    console.log(
      'Team hub passed: TLS, login, cookie isolation, local workspace, trusted IPC, chooser and restart',
    )
  } finally {
    await app?.close().catch(() => {})
    front?.proxy.closeAllConnections()
    front?.proxy.close()
    await stopServer(service)
  }
}
run()
  .catch((e) => {
    console.error(e)
    process.exitCode = 1
  })
  .finally(() => fs.rmSync(scratch, { recursive: true, force: true, maxRetries: 8, retryDelay: 150 }))
