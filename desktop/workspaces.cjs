// Native-only workspace selection. Renderer input is an operation and a password
// or managed copy ID. Paths can only come from this process and native dialogs.
const fs = require('node:fs')
const path = require('node:path')
const { randomUUID } = require('node:crypto')
const vault = require('./vault.cjs')
const namePattern = /^copy-(\d{13})-[0-9a-f]{12}$/
const regular = (p) => {
  try {
    return fs.lstatSync(p).isFile()
  } catch {
    return false
  }
}
const directory = (p) => {
  try {
    return fs.lstatSync(p).isDirectory()
  } catch {
    return false
  }
}
const home = (root) => path.join(root, 'restored')
const location = (root, id) => (id === 'main' ? path.join(root, 'sandbox') : path.join(home(root), id))
function copies(root) {
  if (!directory(home(root))) return []
  return fs
    .readdirSync(home(root))
    .filter(
      (id) =>
        namePattern.test(id) &&
        directory(location(root, id)) &&
        regular(path.join(location(root, id), 'workbench.sqlite3')),
    )
    .sort()
    .reverse()
}
function selection(root) {
  const file = path.join(root, 'workspace.json')
  if (!fs.existsSync(file)) return 'main'
  if (!regular(file) || fs.statSync(file).size > 160) throw Error('工作区选择记录无效')
  const id = JSON.parse(fs.readFileSync(file, 'utf8')).id
  if (id === 'main' || copies(root).includes(id)) return id
  throw Error('找不到指定恢复副本')
}
function remember(root, id) {
  if (id !== 'main' && !copies(root).includes(id)) throw Error('未知工作区')
  const file = path.join(root, 'workspace.json')
  const tmp = file + '.' + randomUUID()
  try {
    fs.writeFileSync(tmp, JSON.stringify({ id }), { mode: 0o600, flag: 'wx' })
    fs.renameSync(tmp, file)
  } finally {
    fs.rmSync(tmp, { force: true })
  }
}
async function currentWorkspace(root, defaults, external, dialog) {
  if (external) return { id: 'external', directory: defaults }
  let id
  try {
    id = selection(root)
  } catch {
    const choice = await dialog.showMessageBox({
      type: 'warning',
      title: '本机工作区',
      message: '上次选择的工作区不可用',
      detail: '请检查磁盘中的恢复副本，或回到默认工作区。不会删除原有数据。',
      buttons: ['退出', '返回默认工作区'],
      cancelId: 0,
      defaultId: 0,
    })
    if (choice.response !== 1) return null
    remember(root, 'main')
    id = 'main'
  }
  return { id, directory: location(root, id) }
}
function workspaceName(id) {
  if (id === 'main') return '默认工作区'
  if (id === 'external') return '指定数据目录'
  return (
    '恢复副本 · ' +
    new Date(Number(namePattern.exec(id)[1])).toLocaleString('zh-CN', { hour12: false }) +
    ' · ' +
    id.slice(-4)
  )
}
function inside(filename, parent) {
  const r = path.relative(fs.realpathSync(parent), fs.realpathSync(path.dirname(filename)))
  return r === '' || (!path.isAbsolute(r) && r !== '..' && !r.startsWith('..' + path.sep))
}
function bindVault({ win, origin, userData, appRoot, python, space, dialog, shell }) {
  const contents = win.webContents
  const data = space.directory
  const external = space.id === 'external'
  const filters = [{ name: 'RegPilot 加密备份', extensions: ['rpvault'] }]
  let running = false
  const progress = (step) => {
    if (!contents.isDestroyed() && contents.mainFrame.url === origin + '/')
      contents.send('regpilot:vault-progress', step)
  }
  function available() {
    const ids = external ? ['external'] : ['main', ...copies(userData)]
    return {
      items: ids.map((id) => ({ id, name: workspaceName(id) })),
      current: space.id,
      next: external ? 'external' : selection(userData),
      external,
    }
  }
  async function operate(op, value) {
    if (op === 'list') return { list: available() }
    if (op === 'select' || op === 'reveal') {
      if (typeof value !== 'string' || !available().items.some((e) => e.id === value))
        return { error: '工作区不存在' }
      const folder = value === 'external' ? data : location(userData, value)
      if (!directory(folder) || !regular(path.join(folder, 'workbench.sqlite3')))
        return { error: '请检查工作区目录' }
      if (op === 'reveal') {
        shell.showItemInFolder(folder)
        return { ok: true }
      }
      if (external) return { error: '启动环境已指定固定工作区' }
      const reply = await dialog.showMessageBox(win, {
        type: 'question',
        title: '选择本机工作区',
        message: '下次启动使用「' + workspaceName(value) + '」',
        detail: '当前项目和文件都保留在原处。请先保存未提交内容、等待任务结束，再退出并重新打开应用。',
        buttons: ['取消', '确认选择'],
        cancelId: 0,
        defaultId: 0,
      })
      if (reply.response !== 1) return { canceled: true }
      remember(userData, value)
      return { list: available() }
    }
    if (!['check', 'create', 'restore', 'verify'].includes(op)) return { error: '工作区操作无效' }
    if (op !== 'check') vault.checkPassword(value)
    const options = { op, root: appRoot, python, data, local: true }
    let label, copyId
    if (op === 'create') {
      const answer = await dialog.showSaveDialog(win, {
        title: '创建工作区加密备份',
        defaultPath: 'RegPilot-' + new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-') + '.rpvault',
        filters,
        properties: ['createDirectory', 'showOverwriteConfirmation'],
      })
      if (answer.canceled || !answer.filePath) return { canceled: true }
      options.archive = answer.filePath
      if (inside(options.archive, data)) return { error: '请选择当前工作区之外的存放位置' }
      label = path.basename(answer.filePath)
    }
    if (op === 'restore' || op === 'verify') {
      const answer = await dialog.showOpenDialog(win, {
        title: '选择可信的 RegPilot 加密备份',
        filters,
        properties: ['openFile'],
      })
      if (answer.canceled || !answer.filePaths?.length) return { canceled: true }
      options.archive = answer.filePaths[0]
      label = path.basename(options.archive)
      if (op === 'restore') {
        if (external) return { error: '固定数据目录模式请使用管理员恢复命令' }
        const reply = await dialog.showMessageBox(win, {
          type: 'question',
          title: '恢复工作区副本',
          message: '将「' + label + '」恢复为独立副本',
          detail:
            '原工作区保持不变。副本包含客户材料和问题证据，请确认来源可信、本机已获授权并有足够的可用空间。',
          buttons: ['取消', '恢复为副本'],
          defaultId: 0,
          cancelId: 0,
        })
        if (reply.response !== 1) return { canceled: true }
        if (!fs.existsSync(home(userData))) fs.mkdirSync(home(userData), { mode: 0o700 })
        if (!directory(home(userData))) return { error: '恢复工作区的位置不可用' }
        copyId = 'copy-' + Date.now() + '-' + randomUUID().replaceAll('-', '').slice(0, 12)
        options.destination = location(userData, copyId)
      }
    }
    const details = await vault.run(options, value, progress)
    return { details, label, copyId }
  }
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) throw Error('工作区操作只允许本机连接')
  contents.ipc.handle('regpilot:vault', async (event, op, value) => {
    const frame = event.senderFrame
    if (event.sender !== contents || !frame || frame !== contents.mainFrame || frame.url !== origin + '/')
      return { error: '当前页面不可执行工作区操作' }
    if (running) return { error: '请等待当前备份或核验完成' }
    running = true
    try {
      return await operate(op, value)
    } catch (e) {
      return { error: vault.errorMessage(e) }
    } finally {
      running = false
    }
  })
  return () => running
}
module.exports = { bindVault, currentWorkspace, selection, remember, copies }
