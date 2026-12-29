const run = require('./scenario.cjs')
run('library', async ({ p, server, assert, shot, text }) => {
  const base = new URL(server.url).origin
  const calls = []
  const errors = []
  p.context().on('request', (req) => {
    const url = new URL(req.url())
    if (url.pathname.startsWith('/api/')) calls.push([req.frame().url(), url.pathname])
  })
  const response = await p.request.post(base + '/api/projects', { data: { name: '合成第二项目' } })
  assert(response.ok())
  const { id } = await response.json()
  const prompt = p.locator('.prompt textarea')
  await prompt.fill('保留尚未送出的访谈问题')
  const home = await p.evaluate(() => localStorage.getItem('project'))
  const [library] = await Promise.all([
    p.context().waitForEvent('page'),
    p.getByRole('link', { name: '专业知识库' }).click(),
  ])
  library.setDefaultTimeout(10000)
  library.on('pageerror', (e) => errors.push(e.message))
  library.on('console', (m) => {
    if (['error', 'warning'].includes(m.type())) errors.push(m.text())
  })
  const title = library.getByRole('main', { name: '专业知识库' })
  await title.waitFor()
  assert.equal(await library.locator('.shell,dialog.ref-root').count(), 0)
  assert.equal(await library.evaluate(() => window.opener === null), true)
  assert.equal(library.url(), base + '/references.html#' + home)
  const project = library.getByLabel('知识库项目')
  assert.equal(await project.inputValue(), home)
  await library.getByRole('button', { name: '载入三库演练' }).click()
  await library.getByText('贷款明细填报说明 · 合成', { exact: true }).first().waitFor()
  await library.getByLabel('知识查证内容').fill('PRIN_BAL_FEN')
  await library.getByRole('button', { name: '开始查证' }).click()
  await library.getByText('查证依据', { exact: true }).waitFor()
  assert.equal(await prompt.inputValue(), '保留尚未送出的访谈问题')
  await shot('library-workbench')
  for (const width of [1440, 1280, 1024, 800, 748, 602, 480, 390, 360, 320]) {
    await library.setViewportSize({ width, height: 918 })
    assert(await title.evaluate((el) => el.clientWidth >= el.scrollWidth - 1), 'overflow ' + width)
    assert(
      await library.locator('.ref-top').evaluate((el) => el.clientWidth >= el.scrollWidth - 1),
      'toolbar overflow ' + width,
    )
    if (process.env.REGPILOT_SCREENSHOTS && [1440, 390].includes(width))
      await library.screenshot({
        path: require('node:path').join(process.env.REGPILOT_SCREENSHOTS, 'ui-library-' + width + '.png'),
      })
  }
  await library.setViewportSize({ width: 1320, height: 910 })
  await project.selectOption(id)
  await library.getByRole('button', { name: '载入三库演练' }).waitFor()
  assert.equal(library.url(), base + '/references.html#' + id)
  assert.equal(await library.getByText('贷款明细填报说明 · 合成', { exact: true }).count(), 0)
  await library.reload()
  await title.waitFor()
  assert.equal(await project.inputValue(), id)
  assert.equal(await p.evaluate(() => localStorage.getItem('project')), home)
  assert.equal(await prompt.inputValue(), '保留尚未送出的访谈问题')
  await library.close()
  assert(
    calls.some(
      ([url, path]) => url.startsWith(base + '/references.html') && path === '/api/reference-context',
    ),
  )
  assert(
    calls.every(
      ([url, path]) =>
        !url.startsWith(base + '/references.html') ||
        ['/api/reference-context', '/api/references'].includes(path),
    ),
    JSON.stringify(calls),
  )
  assert.deepEqual(errors, [])
  await p.goto(base + '/#references')
  const { enterLibrary } = require('./enter-workbench.cjs')
  await enterLibrary(p, '华东银行监管报送项目')
  await p.locator('.ref-root').waitFor()
  assert.equal(p.url(), base + '/references.html#huadong')
  assert.equal(await p.getByLabel('知识库项目').inputValue(), 'huadong')
  await p.getByRole('button', { name: '返回交付' }).click()
  await text('项目总览')
})
