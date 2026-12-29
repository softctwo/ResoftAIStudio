/** 首次打开工作台时先选定项目，避免脚本误入未选择状态。作者：张彦龙 */
async function enterWorkbench(page, projectName) {
  const overview = page.getByText('项目总览', { exact: true }).first()
  const picker = page.getByRole('heading', { name: '选择实施项目' })
  await Promise.race([overview.waitFor({ state: 'visible' }), picker.waitFor({ state: 'visible' })])
  if (await picker.isVisible().catch(() => false)) {
    const choice = projectName
      ? page.getByRole('button', { name: projectName, exact: true })
      : page.locator('.project-pick button').first()
    await choice.click()
  }
  await overview.waitFor({ state: 'visible' })
}

async function enterLibrary(page, projectName) {
  const ready = page.getByLabel('知识库项目')
  const picker = page.getByRole('heading', { name: '选择知识库项目' })
  await Promise.race([ready.waitFor({ state: 'visible' }), picker.waitFor({ state: 'visible' })])
  if (await picker.isVisible().catch(() => false)) {
    const choice = projectName
      ? page.getByRole('button', { name: projectName, exact: true })
      : page.locator('.ref-start button').first()
    await choice.click()
  }
  await ready.waitFor({ state: 'visible' })
}

module.exports = { enterWorkbench, enterLibrary }
