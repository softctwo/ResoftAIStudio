const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const crypto = require('node:crypto')
const { execFileSync } = require('node:child_process')
const { run, checkPassword } = require('./vault.cjs')
const { currentWorkspace, bindVault, selection, copies, remember } = require('./workspaces.cjs')
const root = path.resolve(__dirname, '..')
const python = process.env.RESOFT_PYTHON || 'python3'
const password = crypto.randomBytes(20).toString('hex')
function setup(t) {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'regpilot-vault-'))
  t.after(() => fs.rmSync(temp, { force: true, recursive: true }))
  const data = path.join(temp, 'sandbox')
  const archive = path.join(temp, 'backup.rpvault')
  const destination = path.join(temp, 'recovered')
  const command =
    'from server import workbench;import sys;w=workbench.Workbench(sys.argv[1]);w.new_project("合成新工作区");w.workers.shutdown()'
  execFileSync(python, ['-B', '-Es', '-c', command, data], { cwd: root })
  return { temp, data, archive, root, destination, python }
}
test('encrypted archive is usable on a second installation and never replaces existing data', async (t) => {
  const params = setup(t)
  const copy = await run({ ...params, op: 'create' }, password)
  assert.equal(copy.counts.projects, 2)
  assert(copy.encryptedSize > 1024)
  const binary = fs.readFileSync(params.archive)
  assert(!binary.includes(Buffer.from(password)))
  assert(!binary.includes('workbench.sqlite3'))
  assert(!binary.includes('合成新工作区'))
  assert.deepEqual(copy, await run({ ...params, op: 'verify' }, password))
  assert.deepEqual(copy, await run({ ...params, op: 'restore' }, password))
  assert(fs.existsSync(path.join(params.destination, 'workbench.sqlite3')))
  await assert.rejects(run({ ...params, op: 'create' }, password), /存在/)
  await assert.rejects(run({ ...params, op: 'restore' }, password), /存在/)
  assert.deepEqual(binary, fs.readFileSync(params.archive))
  const second = path.join(params.temp, 'b.rpvault')
  await run({ ...params, op: 'create', archive: second }, password)
  assert.notDeepEqual(binary, fs.readFileSync(second))
})
test('authentication fails before restoration and failed inventory never publishes a file', async (t) => {
  const params = setup(t)
  await run({ ...params, op: 'create' }, password)
  const bytes = fs.readFileSync(params.archive)
  const open = (key) => run({ ...params, op: 'restore' }, key)
  await assert.rejects(open(password + 'x'), /认证/)
  for (const index of [0, 20, 119, bytes.length - 1]) {
    const bad = Buffer.from(bytes)
    bad[index] ^= 2
    fs.writeFileSync(params.archive, bad)
    await assert.rejects(open(password), /认证/)
    assert(!fs.existsSync(params.destination))
  }
  fs.writeFileSync(params.archive, bytes.subarray(0, 64))
  await assert.rejects(open(password), /认证/)
  fs.unlinkSync(params.archive)
  await assert.rejects(run({ ...params, op: 'create', data: params.destination }, password), /找不到/)
  assert(!fs.existsSync(params.archive))
  assert(!fs.readdirSync(params.temp).some((n) => n.startsWith('.regpilot-')))
  for (const p of [null, {}, 'short', 'x'.repeat(257), '1234567890123\n', ' '.repeat(20)])
    assert.throws(() => checkPassword(p))
})
test('managed workspace copies reject directory and file symlinks and cannot escape by ID', async (t) => {
  const { temp, data } = setup(t)
  const folder = path.join(temp, 'restored')
  fs.mkdirSync(folder)
  const id = 'copy-1780000000000-1234567890ab'
  const link = path.join(folder, id)
  fs.symlinkSync(data, link)
  assert.equal(selection(temp), 'main')
  assert.deepEqual(copies(temp), [])
  assert.throws(() => remember(temp, '../sandbox'))
  assert.throws(() => remember(temp, id))
  fs.unlinkSync(link)
  fs.mkdirSync(link)
  fs.symlinkSync(path.join(data, 'workbench.sqlite3'), path.join(link, 'workbench.sqlite3'))
  assert.deepEqual(copies(temp), [])
  fs.unlinkSync(path.join(link, 'workbench.sqlite3'))
  fs.copyFileSync(path.join(data, 'workbench.sqlite3'), path.join(link, 'workbench.sqlite3'))
  remember(temp, id)
  assert.equal((await currentWorkspace(temp, data, false, {})).directory, link)
  assert.equal((await currentWorkspace(temp, data, true, {})).directory, data)
  fs.rmSync(link, { recursive: true })
  assert.throws(() => selection(temp))
  const dialog = { showMessageBox: async () => ({ response: 0 }) }
  assert.equal(await currentWorkspace(temp, data, false, dialog), null)
  assert.equal(
    (await currentWorkspace(temp, data, false, { showMessageBox: async () => ({ response: 1 }) })).id,
    'main',
  )
})
test('vault rejects untrusted IPC, unexpected actions and concurrent requests', async (t) => {
  const { temp, data } = setup(t)
  let handle, release
  const origin = 'http://127.0.0.1:8730'
  const mainFrame = { url: origin + '/' }
  const sender = {
    mainFrame,
    ipc: {
      handle: (k, v) => {
        assert.equal(k, 'regpilot:vault')
        handle = v
      },
    },
  }
  const opt = {
    win: { webContents: sender },
    origin,
    userData: temp,
    appRoot: root,
    python,
    space: { directory: data, id: 'main' },
    dialog: {
      showSaveDialog: async () =>
        new Promise((r) => {
          release = r
        }),
    },
  }
  assert.throws(() => bindVault({ ...opt, origin: 'https://example.invalid' }))
  const busy = bindVault(opt)
  const event = { sender, senderFrame: mainFrame }
  assert((await handle({ sender, senderFrame: { ...mainFrame } }, 'list')).error)
  assert((await handle({ sender: {}, senderFrame: mainFrame }, 'list')).error)
  assert((await handle(event, 'open', '../../file')).error)
  assert((await handle(event, 'reveal', '../../file')).error)
  const task = handle(event, 'create', password)
  assert(busy())
  assert.match((await handle(event, 'check')).error, /等待/)
  release({ canceled: true })
  assert((await task).canceled)
  assert(!busy())
})
