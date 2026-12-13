module.exports = async function prepared({ p, hit, go, text }) {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('合成交付一期')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '合成交付一期' }).waitFor()
  await p.evaluate(async () => {
    const project = localStorage.getItem('project')
    const req = async (data) => {
      const res = await fetch('/api/quality', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project, actor: '测试组', ...data }),
      })
      const v = await res.json()
      if (!res.ok) throw Error(v.error)
      return v
    }
    const material = await fetch(
      '/api/batches/upload?' + new URLSearchParams({ project, name: '信贷.csv' }),
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: 'id,amt\nAC1,234\nAC2,0.21\n',
      },
    )
    const { id } = await material.json()
    const ids = []
    for (const [name, kind] of [
      ['贷款余额金额精度', 'test'],
      ['报送金额格式检查', 'compliance'],
    ]) {
      const opt = {
        plan: {
          name,
          kind,
          keys: ['id'],
          rules: [{ id: 'A01', field: 'amt', check: 'money', arg: '', message: '核对金额' }],
        },
        source: { id },
      }
      const { digest } = await req({ op: 'check', ...opt })
      ids.push((await req({ op: 'submit', digest, confirmed: true, ...opt })).id)
    }
    for (const id of ids) {
      for (let n = 0; n < 50; n++) {
        const r = await req({ op: 'detail', id })
        if (r.state === 'ready') break
        if (r.state === 'failed') throw Error(r.step)
        await new Promise((ok) => setTimeout(ok, 40))
      }
    }
  })
  await go('项目交付')
  await text('贷款余额金额精度')
}
