/** Immutable CSV pair in an isolated browser exercise. */
const assert = require('node:assert/strict')
module.exports = async function fixture(p, server, name, left, right) {
  const api = server.url.replace(/\/$/, '') + '/api/'
  async function input(content, side) {
    const res = await p.request.post(api + 'batches/upload?project=huadong&name=items' + side + '.csv', {
      data: Buffer.from(content),
      headers: { 'Content-Type': 'application/octet-stream' },
    })
    const file = await res.json()
    assert(res.ok(), file.error)
    return { id: file.id }
  }
  const request = async (path, op, body) => {
    const res = await p.request.post(api + path, { data: { op, actor: '演练', project: 'huadong', ...body } })
    const msg = await res.json()
    assert(res.ok(), msg.error)
    return msg
  }
  const pair = (x) => ({ left: x, right: x })
  const created = await request('batches', 'submit', {
    config: {
      name,
      mode: 'detail',
      scheme: '历史报送',
      date: '2026-11-30',
      units: pair('元'),
      keys: [pair('ID')],
      value: pair('金额'),
      left: await input(left, 1),
      right: await input(right, 0),
    },
  })
  let task
  for (let i = 0; i < 120; i++) {
    task = await request('batches', 'detail', { id: created.id })
    if (task.state === 'ready') break
    await p.waitForTimeout(50)
  }
  assert.equal(task.state, 'ready', task.step)
  return { request, created: task }
}
