const run = require('./scenario.cjs')
const { version } = require('../package.json')
run('licence', async ({ p, hit, fit, close, dialog, text, assert, server, shot }) => {
  const check = async () => {
    await hit('源码与许可')
    await text('RegPilot ' + version, dialog)
    await text('Copyright © 2026 张彦龙', dialog)
    assert.equal(
      await dialog.getByRole('link', { name: '下载本版源代码' }).getAttribute('href'),
      process.env.RESOFT_SOURCE_URL ||
        'https://github.com/softctwo/ResoftAIStudio/archive/refs/tags/v' + version + '.zip',
    )
    await dialog.locator('summary').click()
    await dialog.locator('pre').filter({ hasText: 'GNU AFFERO GENERAL PUBLIC LICENSE' }).waitFor()
    for (const name of ['lucide-react', 'react-dom', 'scheduler', 'pdfjs-dist'])
      assert((await dialog.locator('pre').innerText()).includes(name))
    await fit([1440, 1280, 1024, 800, 390, 320])
    await shot('source-notice')
    await close()
  }
  await check()
  await p.goto(server.url + '/references.html')
  const { enterLibrary } = require('./enter-workbench.cjs')
  await enterLibrary(p, '华东银行监管报送项目')
  await check()
})
