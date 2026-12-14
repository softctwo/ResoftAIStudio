import { Fragment, useState } from 'react'
import { ChevronDown, ChevronRight, Search } from 'lucide-react'

export type Target = { id: string; field: string; name: string; type: string; key: string }
type Suggestion = {
  kind: string
  refs: string[][]
  value: string
  decision?: string
  why?: string
  risks?: string[]
  rule?: string
  line?: number
  status?: string
}
type Pair = {
  fid: string
  state: string
  changed: boolean
  newWrong?: boolean
  before: Suggestion | null
  after: Suggestion | null
  ref?: Suggestion
  errorBefore?: string
  errorAfter?: string
}
type Branch = { index: number; title: string; base: number; main: string[]; scope: string }
type Group = {
  index?: number
  title?: string
  before: Branch | null
  after: Branch | null
  extra?: boolean
  rematch?: boolean
  rows: Pair[]
}
type Stats = Record<string, number>
export type Difference = { scored: boolean; counts: Stats; before: Stats; after: Stats; groups: Group[] }

function amount(x: number, d: number) {
  return d ? ((100 * x) / d).toFixed(1) + '%' : '—'
}
function points(x: number, d: number) {
  return d ? (x > 0 ? '+' : '') + ((100 * x) / d).toFixed(1) + ' 个百分点' : '无判分项'
}
function Rate({
  title,
  n,
  x = 0,
  y = 0,
  help,
}: {
  title: string
  n: number
  x: number
  y: number
  help: string
}) {
  return (
    <div title={help}>
      <span>{title}</span>
      <b>
        {amount(x, n)} → {amount(y, n)}
      </b>
      <small>
        {x} → {y} / {n || 0} ·{' '}
        <em className={x > y ? 'si-minus' : x < y ? 'si-plus' : ''}>{points(y - x, n)}</em>
      </small>
    </div>
  )
}
function StatsBar({ diff: d }: { diff: Difference }) {
  const { before: a, after: b, counts: c } = d
  const count = (key: string) => c[key] || 0
  if (!d.scored)
    return (
      <div className="si-ribbon">
        {['新增分支', '移出分支', '取法变化', '取法相同'].map((k) => (
          <div key={k}>
            <span>{k}</span>
            <b>{count(k)} 项</b>
          </div>
        ))}
      </div>
    )
  return (
    <>
      <div className="si-ribbon">
        <Rate title="直取来源" n={a.direct} x={a.direct_hit} y={b.direct_hit} help="系统、物理表和列相同" />
        <Rate
          title="严格一致"
          n={a.strict}
          x={a.strict_hit}
          y={b.strict_hit}
          help="来源、取法及常量均相同，漏场景和未答保留在分母。"
        />
        <Rate
          title="整组一致"
          n={a.whole}
          x={a.whole_hit}
          y={b.whole_hit}
          help="同一目标字段在全部场景的取法集合相同，多出或遗漏均不命中。"
        />
        <div>
          <span>场景覆盖</span>
          <b>
            {a.pred} → {b.pred} / {a.groups}
          </b>
          <small>
            复拟仍漏 {b.missing} 路 · 多 {b.extra} 路
          </small>
        </div>
      </div>
      <div className="si-facts">
        <b className="si-plus">新增命中 {count('新增命中')}</b>
        <b className="si-minus">退步 {count('退步')}</b>
        <span>
          错答 {a.wrong} → {b.wrong}
        </span>
        <span>
          未答 {a.unanswered} → {b.unanswered}
        </span>
        <span>不计严格分 {count('不计严格分')}</span>
        <span>重新配对 {count('rematched')} 路</span>
        <span title="相同目标字段与同一物理来源列在多路命中也只计一次">
          去重直取关系 {count('distinctBefore')} → {count('distinctAfter')} / {count('distinct')}
        </span>
      </div>
      {c.fieldDecisions > 0 && (
        <p className="si-info">
          含 {c.fieldDecisions} 项专家指定口径，其中新增命中 {count('manualGain')}、退步{' '}
          {count('manualLoss')}。剔除这些项，严格一致 {a.strict_hit - count('manualBefore')} →{' '}
          {b.strict_hit - count('manualAfter')} / {a.strict - c.fieldDecisions}。
        </p>
      )}
      <p className="si-note">
        以已存版本为参照，按整路配对。相同场景数不保证业务范围正确，分数未评价过滤、关联基数和复杂加工。额外分支单列。
      </p>
    </>
  )
}

function Suggest({ item: p }: { item?: Suggestion | null }) {
  if (!p) return <span className="si-muted">未覆盖</span>
  return (
    <>
      {p.refs.map((v) => (
        <div key={JSON.stringify(v)}>
          <b>{v.slice(1).join('.')}</b>
          <small>{v[0]}</small>
        </div>
      ))}
      <span>
        {p.rule || p.kind || '待核实'} {p.value}
      </span>
      {p.decision && <small className="si-mark">专家指定 · {p.decision}</small>}
    </>
  )
}

export function ScenarioComparison({ diff, fields }: { diff: Difference; fields: Target[] }) {
  const [filter, setFilter] = useState('')
  const [needle, setNeedle] = useState('')
  const [branch, setBranch] = useState('')
  const [open, expand] = useState('')
  const index = new Map(fields.map((f) => [f.id, f]))
  const q = needle.trim().toLowerCase()
  const choices = diff.scored
    ? ['新增命中', '退步', '新增错答', '两版未中', '两版一致', '不计严格分', '重新配对', '额外分支']
    : ['新增分支', '移出分支', '取法变化', '取法相同']
  const groups = diff.groups.map((g, n) => ({
    ...g,
    n,
    label:
      (g.extra ? '额外分支' : g.index ? '参照 ' + g.index : '复拟 ' + (g.after?.index || '—')) +
      ' · ' +
      (g.after?.title || g.title || g.before?.main.join(' / ') || '未覆盖'),
  }))
  const pairs = groups
    .flatMap((g) => g.rows.map((r) => ({ g, r, f: index.get(r.fid)! })))
    .filter(({ g, r, f }) => {
      if (branch !== '' && branch !== String(g.n)) return false
      if (
        filter &&
        r.state !== filter &&
        !(filter === '新增错答' && r.newWrong) &&
        !(filter === '重新配对' && g.rematch) &&
        !(filter === '额外分支' && g.extra) &&
        !(filter === '专家指定' && r.after?.decision)
      )
        return false
      return (
        !q ||
        [
          f.field,
          f.name,
          g.label,
          r.errorAfter,
          r.after?.kind,
          r.before?.kind,
          ...(r.before?.refs.flat() || []),
          ...(r.after?.refs.flat() || []),
        ]
          .join(' ')
          .toLowerCase()
          .includes(q)
      )
    })
  const [take, more] = useState(80)
  return (
    <div className="si-data">
      <StatsBar diff={diff} />
      <div className="si-filters">
        <select
          aria-label="筛选场景"
          value={branch}
          onChange={(e) => {
            setBranch(e.target.value)
            more(80)
          }}
        >
          <option value="">全部场景</option>
          {groups.map((g) => (
            <option key={g.n} value={g.n}>
              {g.label}
            </option>
          ))}
        </select>
        <select
          aria-label="变化类型"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value)
            more(80)
          }}
        >
          <option value="">全部变化</option>
          {[...choices, '专家指定'].map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
        <label>
          <Search size={15} />
          <input
            aria-label="搜索目标或来源"
            placeholder="目标字段或来源"
            value={needle}
            onChange={(e) => setNeedle(e.target.value)}
          />
        </label>
        <span>{pairs.length} 项</span>
      </div>
      <div className="si-table">
        <table>
          <thead>
            <tr>
              <th>目标字段</th>
              <th>场景 · 初稿 → 复拟</th>
              <th>仅元数据</th>
              <th>确认后复拟</th>
              {diff.scored && <th>已存取法</th>}
              <th>{diff.scored ? '严格对照' : '取法变化'}</th>
            </tr>
          </thead>
          <tbody>
            {pairs.slice(0, take).map(({ g, r, f }) => {
              const key = JSON.stringify([g.n, r.fid]),
                up = r.state === '新增命中',
                down = r.state === '退步' || r.newWrong
              return (
                <Fragment key={key}>
                  <tr>
                    <td>
                      <button
                        className="link"
                        onClick={() => expand(open === key ? '' : key)}
                        aria-expanded={open === key}
                      >
                        {open === key ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                        {f.name || f.field}
                      </button>
                      <small>{f.field}</small>
                    </td>
                    <td>
                      {g.before?.index || '—'} → {g.after?.index || '—'}{' '}
                      {g.rematch && <span className="si-minus">重新配对</span>}
                      <small>{g.label}</small>
                    </td>
                    <td>
                      <Suggest item={r.before} />
                    </td>
                    <td>
                      <Suggest item={r.after} />
                    </td>
                    {diff.scored && (
                      <td>
                        <Suggest item={r.ref} />
                      </td>
                    )}
                    <td>
                      <b className={up ? 'si-plus' : down ? 'si-minus' : ''}>{r.state}</b>
                      <small>
                        {r.newWrong ? '新增错答 · ' : ''}
                        {r.errorAfter}
                      </small>
                    </td>
                  </tr>
                  {open === key && (
                    <tr>
                      <td colSpan={diff.scored ? 6 : 5} className="si-expand">
                        <b>{g.after?.scope || '未纳入复拟范围'}</b>
                        <p>
                          初稿依据 · {r.before?.why || '未覆盖'}　复拟依据 · {r.after?.why || '未覆盖'}
                        </p>
                        {r.after?.risks?.length ? <p>待核实 · {r.after.risks.join(' · ')}</p> : null}
                        {r.ref && (
                          <p>
                            参照 · {g.title} · 第 {r.ref.line || '—'} 行 · {r.ref.status} · {r.errorBefore}{' '}
                            → {r.errorAfter}
                          </p>
                        )}
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>
      {!pairs.length && <p className="si-note">当前筛选下没有字段，调整筛选条件可查看其他项。</p>}
      {take < pairs.length && (
        <button className="secondary" onClick={() => more(take + 80)}>
          继续显示 {Math.min(80, pairs.length - take)} 项
        </button>
      )}
    </div>
  )
}
