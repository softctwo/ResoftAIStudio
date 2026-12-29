// Integration probe launched with Electron, kept outside the packaged application.
const { app, dialog } = require('electron')
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')

const scratch = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'regpilot-check-'))
app.setPath('appData', scratch)
app.commandLine.appendSwitch('disable-background-networking')
app.commandLine.appendSwitch('disable-gpu-shader-disk-cache')
app.commandLine.appendSwitch('disable-http-cache')
app.dock?.hide()
for (const name of Object.keys(process.env)) {
  if (/^(RESOFT_|OPENAI_)/.test(name) && name !== 'RESOFT_PYTHON') delete process.env[name]
}
const deadline = setTimeout(() => exit(Error('客户端加载超时')), 30000)
process.on('exit', () => fs.rmSync(scratch, { recursive: true, force: true }))
function exit(error) {
  clearTimeout(deadline)
  if (error) console.error(error.message)
  // Let main.cjs close its Python child before reporting a failed probe.
  app.once('will-quit', (event) => {
    event.preventDefault()
    app.exit(error ? 1 : 0)
  })
  app.quit()
}
dialog.showErrorBox = (_, text) => exit(Error(text))
app.once('browser-window-created', (_, window) => {
  window.show = () => {}
  const contents = window.webContents
  contents.once('did-finish-load', async () => {
    try {
      const { origin } = new URL(contents.getURL())
      assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
      assert.equal((await fetch(origin + '/api/health')).status, 403)
      const result = await contents.executeJavaScript(`(async () => ({
        status: (await fetch('/api/health')).status,
        state: await (await fetch('/api/state')).json(),
        plan: await (await fetch('/api/plan', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({prompt:'比对 G01 报表初始化与历史报送数据并归因',model:true})
        })).json(),
        code: typeof require, environment: typeof process,
        title: document.title
      }))()`)
      assert.equal(result.status, 200)
      assert.equal(result.code, 'undefined')
      assert.equal(result.environment, 'undefined')
      assert.ok(result.title)
      assert.ok(result.state.projects.length > 0)
      assert.deepEqual(result.plan.kinds, ['compare', 'cause'])
      assert.equal(
        await contents.executeJavaScript(
          "document.body.innerText.includes('工作台') || document.body.innerText.includes('选择实施项目')",
        ),
        true,
      )
      const save = path.join(scratch, 'regpilot.md')
      const done = new Promise((resolve) => {
        contents.session.once('will-download', (_event, item) => {
          item.setSavePath(save)
          item.once('done', (_event, state) => resolve(state))
        })
      })
      await contents.executeJavaScript(
        `(() => {
        const link = document.createElement('a')
        link.href = URL.createObjectURL(new Blob(['RegPilot'], {type:'text/markdown'}))
        link.download = 'regpilot.md'
        link.click()
        return true
      })()`,
        true,
      )
      assert.equal(await done, 'completed')
      assert.equal(fs.readFileSync(save, 'utf8'), 'RegPilot')
      clearTimeout(deadline)
      console.log('桌面测试通过，已验证授权、页面隔离、G01 任务规划和 Blob 导出。', result.plan.mode)
      app.quit()
    } catch (error) {
      exit(error)
    }
  })
})
require('./main.cjs')
