import type { Meta } from './proposals'
import './prior-recipes.css'

type Catalog = Pick<Meta, 'id' | 'system' | 'version'>
export type Route = { system: string; role: string; alias: string; table: string }
export type SystemPin = { asset: string; product: string; edition: string }
export type ReleaseLane = Route &
  SystemPin & {
    version: number
    condition: string
    identity: string[]
    join: string[]
    missing: string
    extra: string
  }
export type Recipe = {
  id: string
  count: number
  duplicates: string
  lanes: {
    id: string
    system: string
    role: string
    table: string
    identity: string[]
    join: { left: string; right: string }[]
    where: string
    extra: string
    missing: string
  }[]
  direct: { field: string; label: string; column: string; origin: string; source: string; rule: string }[]
  fields: {
    field: string
    label: string
    column: string
    op: string
    unit: string
    picks: Record<
      string,
      { direction: string; option: string; unit: string; column: string; restored?: boolean }
    >
    pending: string[]
  }[]
}
export const clean = (v: string) => v.trim().toLowerCase()
export const emptyPin = (): SystemPin => ({ asset: '', product: '', edition: '' })
export function others(routes: Route[]) {
  const main = routes.find((x) => x.role === '主表')?.system || ''
  return [
    ...new Map(
      routes.filter((x) => clean(x.system) !== clean(main)).map((x) => [clean(x.system), x.system]),
    ).values(),
  ]
}

export function ProductPins({
  assets,
  routes,
  items,
  change,
}: {
  assets: Catalog[]
  routes?: Route[]
  items: SystemPin[]
  change: (pins: SystemPin[]) => void
}) {
  const source = !!routes
  const groups = source ? others(routes) : assets.map((a) => a.system)
  return (
    <div className="prv-pins">
      <div className="pt-actions">
        <b>
          {source ? '其他验收系统' : '其他上游系统'} · {groups.length}
        </b>
        <small>
          {source ? '逐系统核实字典、产品和版本' : '只填已确认的系统，未登记的来源仍需本项目专家核实'}
        </small>
      </div>
      {groups.map((name, i) => {
        const versions = assets.filter((v) => clean(v.system) === clean(name))
        const found = source ? i : items.findIndex((s) => s.asset === versions[0]?.id)
        const value = items[found] || { ...emptyPin(), asset: !source ? versions[0]?.id || '' : '' }
        const update = (data: Partial<SystemPin>) => {
          const copy = source ? groups.map((_, n) => items[n] || emptyPin()) : items.slice()
          const next = { ...value, ...data }
          if (source || found >= 0) copy[found] = next
          else copy.push(next)
          change(source ? copy : copy.filter((a) => a.product || a.edition))
        }
        return (
          <div className="prv-row" key={name}>
            <div>
              <b>{name}</b>
              <small>
                {routes
                  ?.filter((x) => clean(x.system) === clean(name))
                  .map((x) => x.role + ' · ' + x.table)
                  .join('、') || '本项目字典 V' + versions[0]?.version}
              </small>
            </div>
            {source && (
              <label>
                验收字典
                <select
                  aria-label={name + '字典'}
                  value={value.asset}
                  onChange={(e) => update({ asset: e.target.value })}
                >
                  <option value="">{versions.length ? '请选择' : '缺少字典'}</option>
                  {versions.map((v) => (
                    <option value={v.id} key={v.id}>
                      V{v.version}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label>
              产品代号
              <input
                aria-label={name + '产品代号'}
                value={value.product}
                maxLength={32}
                onChange={(e) => update({ product: e.target.value })}
              />
            </label>
            <label>
              产品版本
              <input
                aria-label={name + '产品版本'}
                value={value.edition}
                maxLength={32}
                onChange={(e) => update({ edition: e.target.value })}
              />
            </label>
          </div>
        )
      })}
    </div>
  )
}

export function Coverage({ lanes, duplicates }: { lanes: ReleaseLane[]; duplicates: string }) {
  return (
    <>
      <div className="pt-result">
        <strong>完整组合 · {lanes.length} 路</strong>
        <span>流水　{duplicates}</span>
      </div>
      <div className="pt-table">
        <table>
          <thead>
            <tr>
              {['来源', '产品与版本', '字典', '取数与匹配'].map((s) => (
                <th key={s}>{s}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {lanes.map((v) => (
              <tr key={v.alias}>
                <td>
                  {v.system}
                  <small>
                    {v.alias} · {v.table}
                  </small>
                </td>
                <td>
                  {v.product} · {v.edition}
                </td>
                <td>V{v.version}</td>
                <td>
                  {v.role} · {v.condition || '全量'} <small>{v.join.join(' = ')}</small>
                  {!!v.identity.length && <small>唯一键　{v.identity.join(' + ')}</small>}
                  {v.missing && (
                    <small>
                      无匹配{v.missing} · 选外{v.extra}
                    </small>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

const reasons: Record<string, string> = {
  edition: '产品版本不符',
  shape: '主表或目标粒度变化',
  definition: '字段定义或单位变化',
  product: '缺产品代号',
  catalog: '未定位同名表',
  grain: '主键或角色不同',
  ambiguous: '来源不唯一',
  relation: '关联键或聚合条件不符',
  date: '时点列变化',
}
export function Differences({ values }: { values: Record<string, number> }) {
  return (
    <small>
      排除的整套参考　
      {Object.entries(values)
        .map(([code, n]) => (reasons[code] || code) + ' ' + n + ' 份')
        .join('　')}
    </small>
  )
}

export function RecipeView({ value, disputed = [] }: { value: Recipe; disputed?: string[] }) {
  const find = (key: string) => value.lanes.find((l) => l.id === key)!
  return (
    <div className="prv-check">
      <div className="pt-actions">
        <b>
          {value.lanes.length} 路取数 · {value.direct.length} 个单列 · {value.fields.length} 个组合
        </b>
        <span>流水　{value.duplicates}</span>
      </div>
      <div className="pt-table">
        <table>
          <thead>
            <tr>
              <th>目标字段</th>
              <th>本项目取数来源</th>
              <th>方向与单位</th>
            </tr>
          </thead>
          <tbody>
            {value.fields.map((v) => (
              <tr key={v.field}>
                <td>
                  {v.label}
                  <small>
                    {v.column} · {v.op}
                  </small>
                  {disputed.includes(v.field) && <b>取法有分歧</b>}
                </td>
                <td colSpan={2}>
                  {Object.entries(v.picks).map(([id, opt]) => (
                    <div key={id} className="prv-term">
                      <span>
                        {find(id).system} · {find(id).table}.{opt.column || '唯一流水'}
                        {opt.restored && <b>　按验收定义补入</b>}
                      </span>
                      <strong>
                        {opt.direction}　{opt.unit} → {v.unit}
                      </strong>
                    </div>
                  ))}
                  {!!v.pending.length && <b>另有本项目 {v.pending.length} 路未覆盖，需逐路评审</b>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details>
        <summary>核对 {value.lanes.length} 路关联键、时点及缺失处理</summary>
        {value.lanes.map((l) => (
          <div className="prv-scope" key={l.id}>
            <strong>
              {l.system} · {l.table}　{l.role}
            </strong>
            <span>
              {l.where || '全量'}
              {l.missing && '　无记录' + l.missing + '　选外行' + l.extra}
            </span>
            {!!l.join.length && (
              <small>主表关联　{l.join.map((p) => p.left + ' = ' + p.right).join('、')}</small>
            )}
            {!!l.identity.length && <small>流水键　{l.identity.join(' + ')}</small>}
          </div>
        ))}
      </details>
      <details>
        <summary>查看 {value.direct.length} 个单列和属性取法</summary>
        {value.direct.map((v) => (
          <div className="prv-term" key={v.field}>
            <span>
              {v.label} · {v.column}
              {disputed.includes(v.field) && <b>　取法有分歧</b>}
            </span>
            <strong>
              {find(v.source).system} · {find(v.source).table}.{v.origin}　{v.rule}
            </strong>
          </div>
        ))}
      </details>
    </div>
  )
}
