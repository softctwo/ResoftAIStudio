/** Run a browser scenario against a disposable, local-only project database. */
const { chromium } = require('playwright')
const { mkdtempSync, rmSync } = require('node:fs')
const { join } = require('node:path')
const { tmpdir } = require('node:os')
const { startServer, stopServer } = require('./browser-harness.cjs')
const { enterWorkbench } = require('./enter-workbench.cjs')
const assert = require('node:assert/strict')

module.exports = async function scenario(id, script, seed) {
  const dir = mkdtempSync(join(tmpdir(), 'regpilot-' + id + '-'))
  let server, browser, p
  const errors = []
  async function shot(name, force = false) {
    if (p && (force || process.env.REGPILOT_SCREENSHOTS))
      await p.screenshot({ path: join(process.env.REGPILOT_SCREENSHOTS || tmpdir(), 'ui-' + name + '.png') })
  }
  try {
    const team = seed ? await seed(dir) : null
    server = await startServer(
      dir,
      id === 'release',
      ['rule-assist', 'quality-moves', 'blind-mapping'].includes(id) &&
        process.env.REGPILOT_MODEL_SMOKE === '1',
      id === 'mart-registered',
    )
    browser = await chromium.launch({
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
    })
    p = await browser.newPage({ viewport: { width: 1440, height: 950 }, acceptDownloads: true })
    p.setDefaultTimeout(8500)
    p.on('pageerror', (e) => errors.push(e.message))
    p.on('console', (m) => {
      if (!['error', 'warning'].includes(m.type())) return
      const text = m.text().slice(0, 240)
      if (team?.teamToken && text.includes('401')) return
      errors.push(text)
    })
    p.on('response', (r) => {
      if (!r.ok() && r.status() !== 304 && !(team?.teamToken && r.status() === 401))
        errors.push(r.status() + ' ' + r.url().split('?')[0])
    })
    const button = (name, root = p) => root.getByRole('button', { name, exact: true }).first()
    const hit = (name, root) => button(name, root).click()
    const text = (s, root = p) => root.getByText(s, { exact: true }).first().waitFor({ state: 'visible' })
    const dialog = p.locator('dialog[open]').last()
    const close = () => hit('关闭', dialog)
    const go = (s) => p.locator('aside button[title="' + s + '"]').click()
    const check = async (root = dialog) => {
      for (const b of await root.locator('input[type=checkbox]').all()) await b.check()
    }
    const fit = async (widths = [1440, 1280, 1024, 800, 390]) => {
      const old = p.viewportSize()
      for (const width of widths) {
        await p.setViewportSize({ width, height: 880 })
        assert(
          await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
          'page overflow ' + width,
        )
        if (await dialog.count())
          assert(
            await dialog
              .locator('.dialog-body')
              .last()
              .evaluate((e) => e.scrollWidth <= e.clientWidth + 1),
            'dialog overflow ' + width,
          )
      }
      await p.setViewportSize(old)
    }
    await p.goto(server.url)
    if (team?.teamToken) {
      await text('登录团队工作台')
      await p.locator('input[type=password]').fill(team.teamToken)
      await hit('登录')
    }
    await enterWorkbench(p, team?.teamToken ? team.projectName : '华东银行监管报送项目')
    await text('项目总览')
    await script({ p, server, dir, button, hit, text, dialog, close, go, check, shot, fit, assert, team })
    assert.deepEqual(errors, [])
    console.log('Passed browser scenario ' + id)
  } catch (error) {
    if (p) await shot(id + '-failure', true).catch(() => {})
    console.error(errors, error)
    process.exitCode = 1
  } finally {
    if (browser) await browser.close()
    await stopServer(server)
    rmSync(dir, { recursive: true, force: true })
  }
}
