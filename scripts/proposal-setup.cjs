const { execFileSync } = require('node:child_process')
const seed = String.raw`
import json,csv,io,base64
from server.test_mapping_agent import metadata,interface
fields={}
for system in ['信贷系统','小微贷系统','网贷系统','客户主数据','计息平台']:
    f=io.StringIO()
    w=csv.writer(f)
    w.writerow(['table','field','type','name','nullable','pk','label'])
    w.writerows(metadata(system,system=="网贷系统"))
    fields[system]=base64.b64encode(f.getvalue().encode()).decode()
print(json.dumps(dict(book=interface(),fields=fields),ensure_ascii=True))
`
module.exports = async ({ server, p, go, hit }, customize) => {
  const { book, fields } = JSON.parse(
    execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['-c', seed], { encoding: 'utf8' }),
  )
  if (customize) customize(book, fields)
  const project = (await p.evaluate(() => localStorage.getItem('project'))) || 'huadong'
  const call = async (op, args = {}) => {
    const v = await p.request.post(server.url + '/api/' + op, { data: { project, actor: '分析员', ...args } })
    if (!v.ok()) throw Error(op + ' ' + (await v.text()))
    return v.json()
  }
  await call('mapping/save', { book, base: 0, note: '导入合成贷款接口' })
  for (const [system, base64] of Object.entries(fields)) {
    const r = await p.request.post(
      server.url + '/api/batches/upload?' + new URLSearchParams({ project, name: system + '合成字典.csv' }),
      { headers: { 'Content-Type': 'application/octet-stream' }, data: Buffer.from(base64, 'base64') },
    )
    const options = {
      source: { id: (await r.json()).id },
      system,
      confirmed: true,
      columns: {
        table: 'table',
        field: 'field',
        type: 'type',
        name: 'name',
        nullable: 'nullable',
        key: 'pk',
        tableName: 'label',
      },
    }
    const v = await call('customer', { ...options, op: 'preview' })
    await call('customer', { ...options, op: 'save', parent: v.parent, token: v.token })
  }
  await go('ETL 开发')
  await hit('业务分析', p.locator('.mp-tabs'))
  return { call, project, desk: p.locator('.pa') }
}
