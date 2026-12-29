/** Exercise backup + recovery across three real app boots with synthetic data. */
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const crypto = require('node:crypto')
const assert = require('node:assert/strict')
const { _electron } = require('playwright')
const packaged = process.argv.includes('--packaged')
async function run() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'regpilot-workspaces-'))
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('RESOFT_')))
  env.RESOFT_DESKTOP_DIR = dir
  env.RESOFT_OLLAMA_PORT = '0'
  const password = crypto.randomBytes(16).toString('hex')
  const file = path.join(dir, '项目归档.rpvault')
  let app, page
  const errors = []
  const button = (name) => page.getByRole('button', { name, exact: true }).first()
  const hit = async (name) => button(name).click()
  const ready = async (name) => page.getByText(name, { exact: true }).first().waitFor({ timeout: 13000 })
  const open = async () => {
    const args = packaged
      ? ['--disable-background-networking']
      : [path.resolve(__dirname, '../desktop/main.cjs'), '--disable-background-networking']
    const executablePath = packaged
      ? process.env.REGPILOT_WINDOWS_EXE ||
        path.resolve(__dirname, '../desktop/release/RegPilot.app/Contents/MacOS/RegPilot')
      : undefined
    app = await _electron.launch({ env, args, executablePath, timeout: 40000 })
    page = await app.firstWindow()
    page.setDefaultTimeout(13000)
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('request', (r) => {
      if (r.postData()?.includes(password)) errors.push('Password exposed to HTTP')
    })
    await app.evaluate(({ dialog, BrowserWindow }, file) => {
      BrowserWindow.getAllWindows().forEach((w) => w.hide())
      dialog.showSaveDialog = async () => ({ filePath: file, canceled: false })
      dialog.showOpenDialog = async () => ({ filePaths: [file], canceled: false })
      dialog.showMessageBox = async () => ({ response: 1 })
    }, file)
    const { enterWorkbench } = require('./enter-workbench.cjs')
    await enterWorkbench(page, '华东银行监管报送项目')
    await ready('项目总览')
  }
  const vault = async () => {
    await page.locator('aside button[title="服务端沙箱"]').click()
    await hit('备份与恢复')
    await page.locator('.vt-toggle').waitFor()
    await page.locator('.vt-toggle').filter({ hasNotText: '读取中' }).waitFor()
  }
  const projects = () =>
    page.evaluate(async () => (await (await fetch('/api/state')).json()).projects.map((p) => p.name))
  const add = async (name) =>
    page.evaluate(async (name) => {
      const { id } = await (
        await fetch('/api/projects', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name }),
        })
      ).json()
      if (!id) throw Error('未能创建临时项目')
      const r = await fetch(
        '/api/batches/upload?' + new URLSearchParams({ project: id, name: '合成材料.csv' }),
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/octet-stream' },
          body: 'id,amt\nP01,55.15\n',
        },
      )
      if (!r.ok) throw Error('无法导入合成材料')
    }, name)
  const first = '归档项目'
  const second = '归档后新建项目'
  const third = '恢复副本专有项目'
  try {
    await open()
    await add(first)
    await vault()
    await hit('开始检查')
    await ready('工作区检查通过')
    assert.equal(await page.locator('.vt-counters strong').first().innerText(), '2')
    await hit('加密备份')
    await page.getByLabel('设置备份口令').fill(password)
    await page.getByLabel('再次输入口令').fill(password + 'x')
    await page.locator('.vt-ack input').check()
    assert(await button('选择存放位置').isDisabled())
    await page.getByLabel('再次输入口令').fill(password)
    await hit('选择存放位置')
    await ready('加密备份已保存')
    assert(fs.statSync(file).size > 1000)
    assert.equal(await page.getByLabel('设置备份口令').inputValue(), '')
    await add(second)
    await hit('验证备份')
    await page.getByLabel('备份口令', { exact: true }).fill(password + 'x')
    await hit('选择备份验证')
    await page.getByText(/备份无法通过认证/).waitFor()
    await page.getByLabel('备份口令', { exact: true }).fill(password)
    await hit('选择备份验证')
    await ready('备份验证通过')
    if (process.env.REGPILOT_SCREENSHOTS)
      await page.screenshot({ path: path.join(process.env.REGPILOT_SCREENSHOTS, 'ui-vault.png') })
    await hit('恢复副本')
    await page.getByLabel('备份口令', { exact: true }).fill(password)
    await page.locator('.vt-ack input').check()
    await hit('选择备份恢复')
    await ready('已恢复为独立副本')
    await hit('下次启用')
    await page.locator('.vt-saved').waitFor()
    assert((await projects()).includes(second))
    assert(!(await page.evaluate((p) => JSON.stringify(localStorage).includes(p), password)))
    await app.close()
    app = undefined
    await open()
    const all = await projects()
    assert(all.includes(first) && !all.includes(second))
    await add(third)
    await vault()
    await hit('开始检查')
    await ready('工作区检查通过')
    assert.equal(await page.locator('.vt-counters strong').first().innerText(), '3')
    await page.locator('.vt-toggle').click()
    await hit('下次启用')
    await page.locator('.vt-saved').waitFor()
    await app.close()
    app = undefined
    await open()
    const final = await projects()
    assert(final.includes(first) && final.includes(second) && !final.includes(third))
    assert.deepEqual(errors, [])
    console.log('Passed workspace recovery, bad passphrase and three isolated desktop launches')
  } catch (e) {
    if (page && !page.isClosed()) {
      const messages = await page
        .locator('.vt-error[role="alert"]')
        .allTextContents()
        .catch(() => [])
      if (messages.length)
        console.error(
          'Synthetic vault check:',
          messages.map((s) => s.replaceAll(password, '***').slice(0, 110)),
        )
    }
    if (page && process.env.REGPILOT_SCREENSHOTS)
      await page
        .screenshot({ path: path.join(process.env.REGPILOT_SCREENSHOTS, 'ui-vault-error.png') })
        .catch(() => {})
    throw e
  } finally {
    if (app) await app.close()
    fs.rmSync(dir, { recursive: true, force: true })
  }
}
run().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
