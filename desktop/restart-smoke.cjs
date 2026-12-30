// Exercise the real preload across two independent Electron processes and
// verify that a deployed application preview stays in an opaque origin.
const { _electron: electron } = require('playwright')
const { strict: assert } = require('node:assert')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

async function check() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'regpilot-restart-'))
  const env = { ...process.env }
  for (const name of Object.keys(env)) {
    if (/^(RESOFT_|OPENAI_)/.test(name) && name !== 'RESOFT_PYTHON') delete env[name]
  }
  env.RESOFT_DESKTOP_DIR = dir
  env.RESOFT_OLLAMA_PORT = '0' // Offline tools suffice. No concurrent inference process.
  let app
  async function open() {
    const executablePath = process.argv.includes('--packaged')
      ? process.env.REGPILOT_WINDOWS_EXE ||
        path.join(__dirname, 'release/RegPilot.app/Contents/MacOS/RegPilot')
      : undefined
    app = await electron.launch({
      executablePath,
      args: [
        ...(executablePath ? [] : [path.join(__dirname, 'main.cjs')]),
        '--disable-background-networking',
      ],
      env,
    })
    const page = await app.firstWindow()
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().forEach((w) => w.hide()))
    await Promise.race([
      page.getByText('工作台', { exact: true }).first().waitFor({ timeout: 10000, state: 'attached' }),
      page.getByRole('heading', { name: '选择实施项目' }).waitFor({ timeout: 10000 }),
    ])
    return page
  }
  try {
    const first = await open()
    const project = await first.evaluate(async () => {
      const post = async (route, data) => {
        const response = await fetch('/api/' + route, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(data),
        })
        if (!response.ok) throw Error(await response.text())
        return response.json()
      }
      const { id } = await post('projects', { name: '桌面设置联调' })
      const { templates } = await (await fetch('/api/state?project=huadong')).json()
      const payload = Object.fromEntries(templates.deploy.map((f) => [f.key, f.value]))
      await post('run', {
        project: id,
        prompt: '部署本地示例',
        title: '本地预览校验',
        jobs: [{ kind: 'deploy', payload }],
      })
      localStorage.setItem('displayName', '联调用户')
      localStorage.setItem('project', id)
      localStorage.setItem('model', 'off')
      localStorage.setItem('ignored-key', 'should disappear')
      return id
    })
    await app.close()
    const expected = { displayName: '联调用户', project, model: 'off' }
    assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir, 'local-preferences.json'), 'utf8')), expected)
    const second = await open()
    assert.deepEqual(await second.evaluate(() => ({ ...localStorage })), expected)
    await second.getByText('任务中心', { exact: true }).first().click()
    await second.getByText('本地预览校验', { exact: true }).first().click({ timeout: 10000 })
    await second.getByText('打开已部署的沙箱应用').click({ timeout: 10000 })
    const preview = second.frameLocator('iframe[title="G01 演示应用"]')
    const check = preview.getByRole('button', { name: '核对平衡关系' })
    await check.scrollIntoViewIfNeeded()
    await check.press('Enter', { timeout: 10000 })
    await preview.getByText('试算平衡', { exact: true }).waitFor({ timeout: 5000 })
    assert.equal(await preview.locator('output').innerText(), '试算平衡')
    await preview.locator('input').first().fill('1300')
    await check.press('Enter')
    await preview.getByText('差额 50 万元', { exact: true }).waitFor({ timeout: 5000 })
    assert.equal(await preview.locator('output').innerText(), '差额 50 万元')
    assert.equal(
      await check.evaluate(() => {
        try {
          return window.parent.localStorage.getItem('displayName')
        } catch (error) {
          return error.name
        }
      }),
      'SecurityError',
    )
    console.log('已验证本机重启后恢复三项偏好、嵌入应用试算和跨帧隔离。')
  } finally {
    if (app) await app.close().catch(() => {})
    fs.rmSync(dir, { recursive: true, force: true })
  }
}

check().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
