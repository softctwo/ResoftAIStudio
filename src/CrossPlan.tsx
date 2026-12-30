import { Plus, Trash2 } from 'lucide-react'
import { today } from './domain'
import { CROSS_MAX_METRICS, CROSS_MAX_RULES, type CrossPlan, type Metric, type Relation, type CrossSource, type CrossConfig } from './cross'
import type { Sample } from './batch'

export const emptySource = (id: string): CrossSource => ({ id, name: '', date: '', org: '', currency: '' })
export const measure = (source: string, id: string, op = '求和'): Metric => ({
  id,
  source,
  op,
  name: '',
  field: '',
  unit: '元',
  where: '',
  values: '',
})
const relation = (id: string): Relation => ({
  id,
  ref: '',
  message: '',
  operator: '=',
  tolerance: '0',
  left: '',
  right: '',
  level: '阻断',
})
export function blankPlan(): CrossPlan {
  return {
    name: '',
    date: today(),
    scope: '',
    extra: '',
    sources: ['A', 'B'].map(emptySource),
    metrics: [measure('A', 'A1', '单值'), measure('B', 'B1')],
    rules: [{ ...relation('X01'), left: 'A1', right: 'B1' }],
  }
}

function Select({
  caption,
  value,
  values,
  change,
  empty,
}: {
  caption: string
  value: string
  values: string[]
  change: (s: string) => void
  empty?: string
}) {
  return (
    <select
      aria-label={caption}
      title={value || caption}
      value={value}
      onChange={(e) => change(e.target.value)}
    >
      {empty && <option value="">{empty}</option>}
      {value && !values.includes(value) && <option value={value}>缺列 · {value}</option>}
      {values.map((v) => (
        <option key={v}>{v}</option>
      ))}
    </select>
  )
}
const fieldLabels = { date: '报告日', org: '机构', currency: '币种', extra: '扩展维度' }
const fields = ['date', 'org', 'currency', 'extra'] as const
const units = ['分', '元', '千元', '万元', '亿元', '笔']

function nextID(items: { id: string }[], key: string, width = 1) {
  let i = 1
  while (items.some((x) => x.id === key + String(i).padStart(width, '0'))) i++
  return key + String(i).padStart(width, '0')
}

export function PlanEditor({
  plan,
  samples,
  update,
}: {
  plan: CrossPlan
  samples: Record<string, Sample | undefined>
  update: (p: Partial<CrossPlan>) => void
}) {
  const { sources, metrics, rules } = plan
  const dims = fields.filter((x) => x !== 'extra' || plan.extra)
  const cols = (k: string) => samples[k]?.headers || []
  const editSource = (idx: number, p: Partial<CrossSource>) =>
    update({ sources: sources.map((s, i) => (idx === i ? { ...s, ...p } : s)) })
  const changeMetric = (idx: number, p: Partial<Metric>) =>
    update({ metrics: metrics.map((m, i) => (idx === i ? { ...m, ...p } : m)) })
  const changeRule = (idx: number, p: Partial<Relation>) =>
    update({ rules: rules.map((r, i) => (idx === i ? { ...r, ...p } : r)) })
  return (
    <>
      <div>
        <div className="qa-bar">
          <h3>共同维度</h3>
          <small>同一报告日，原币种逐组核对，保留机构前导零。</small>
        </div>
        <div className="qa-scroll cr-editor">
          <table>
            <thead>
              <tr>
                <th>表</th>
                <th>制度与报表</th>
                {dims.map((k) => (
                  <th key={k}>{k === 'extra' ? plan.extra : fieldLabels[k]}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sources.map((s, i) => (
                <tr key={s.id}>
                  <td>
                    <b>{s.id}</b>
                  </td>
                  <td>
                    <input
                      aria-label={s.id + ' 报表名称'}
                      value={s.name}
                      maxLength={64}
                      placeholder="制度、表名或表号"
                      onChange={(e) => editSource(i, { name: e.target.value })}
                    />
                  </td>
                  {dims.map((k) => (
                    <td key={k}>
                      <Select
                        caption={s.id + ' ' + fieldLabels[k]}
                        value={s[k] || ''}
                        values={cols(s.id)}
                        change={(v) => editSource(i, { [k]: v })}
                        empty="选择来源列"
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div>
        <div className="qa-bar">
          <h3>
            指标与取值范围 <small>{metrics.length} / {CROSS_MAX_METRICS}</small>
          </h3>
          <button
            className="link"
            disabled={metrics.length >= CROSS_MAX_METRICS}
            onClick={() => update({ metrics: [...metrics, measure(sources[0].id, nextID(metrics, 'M'))] })}
          >
            <Plus size={14} />
            新增指标
          </button>
        </div>
        <div className="qa-scroll cr-editor">
          <table className="cr-measures">
            <thead>
              <tr>
                {['代号', '指标名称', '表', '统计', '取值列', '单位', '筛选列', '取值用 | 分隔', ''].map(
                  (v) => (
                    <th key={v}>{v}</th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {metrics.map((m, i) => {
                const patch = (p: Partial<Metric>) => changeMetric(i, p)
                return (
                  <tr key={i}>
                    <td>
                      <input
                        aria-label={'指标代号 ' + (i + 1)}
                        value={m.id}
                        maxLength={24}
                        onChange={(e) => patch({ id: e.target.value.toUpperCase() })}
                      />
                    </td>
                    <td>
                      <input
                        aria-label={m.id + ' 名称'}
                        value={m.name}
                        placeholder="如贷款余额"
                        maxLength={90}
                        onChange={(e) => patch({ name: e.target.value })}
                      />
                    </td>
                    <td>
                      <Select
                        caption={m.id + ' 来源表'}
                        value={m.source}
                        values={sources.map((s) => s.id)}
                        change={(v) => patch({ source: v, field: '', where: '', values: '' })}
                      />
                    </td>
                    <td>
                      <Select
                        caption={m.id + ' 统计'}
                        value={m.op}
                        values={['单值', '求和', '计数']}
                        change={(v) => patch({ op: v, ...(v === '计数' ? { unit: '笔', field: '' } : {}) })}
                      />
                    </td>
                    <td>
                      {m.op === '计数' ? (
                        <small>匹配行数</small>
                      ) : (
                        <Select
                          caption={m.id + ' 取值列'}
                          empty="选择列"
                          value={m.field}
                          values={cols(m.source)}
                          change={(field) => patch({ field })}
                        />
                      )}
                    </td>
                    <td>
                      {m.op === '计数' ? (
                        '笔'
                      ) : (
                        <Select
                          caption={m.id + ' 单位'}
                          value={m.unit}
                          values={units}
                          change={(unit) => patch({ unit })}
                        />
                      )}
                    </td>
                    <td>
                      <Select
                        caption={m.id + ' 筛选列'}
                        value={m.where}
                        empty="全部行"
                        values={cols(m.source)}
                        change={(where) => patch({ where, values: '' })}
                      />
                    </td>
                    <td>
                      <input
                        aria-label={m.id + ' 筛选值'}
                        disabled={!m.where}
                        value={m.values}
                        placeholder={m.where ? '对公|普惠' : '—'}
                        maxLength={500}
                        onChange={(e) => patch({ values: e.target.value })}
                      />
                    </td>
                    <td>
                      <button
                        className="icon-btn"
                        aria-label={'删除指标 ' + m.id}
                        disabled={metrics.length <= 2}
                        onClick={() => update({ metrics: metrics.filter((_, n) => n !== i) })}
                      >
                        <Trash2 size={14} />
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <small>单值要求组内仅匹配一行。金额按原币元核对，不做汇率换算。空组和无效金额单独报错。</small>
      </div>
      <div>
        <div className="qa-bar">
          <h3>
            勾稽关系 <small>{rules.length} / {CROSS_MAX_RULES}</small>
          </h3>
          <button
            className="link"
            disabled={rules.length >= CROSS_MAX_RULES}
            onClick={() => update({ rules: [...rules, relation(nextID(rules, 'X', 2))] })}
          >
            <Plus size={14} />
            新增关系
          </button>
        </div>
        <p>用指标代号和加减号填写左右式。每侧最多 8 项，各式中同一指标只出现一次，容差按元或笔填写。</p>
        <div className="qa-scroll cr-editor">
          <table className="cr-editrules">
            <thead>
              <tr>
                {['编号', '左式', '比较', '右式', '容差', '级别', '检查目标', '条款或约定', ''].map((v) => (
                  <th key={v}>{v}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rules.map((r, i) => {
                const patch = (p: Partial<Relation>) => changeRule(i, p)
                const cell = (
                  k: 'id' | 'message' | 'left' | 'right' | 'ref' | 'tolerance',
                  label: string,
                  len = 240,
                ) => (
                  <td>
                    <input
                      aria-label={k === 'id' ? '关系编号 ' + (i + 1) : r.id + ' ' + label}
                      value={r[k]}
                      placeholder={label}
                      title={r[k]}
                      maxLength={len}
                      onChange={(e) =>
                        patch({
                          [k]: ['id', 'left', 'right'].includes(k)
                            ? e.target.value.toUpperCase()
                            : e.target.value,
                        })
                      }
                    />
                  </td>
                )
                return (
                  <tr key={i}>
                    {cell('id', '代号', 24)}
                    {cell('left', 'A1')}
                    <td>
                      <Select
                        caption={r.id + ' 比较符'}
                        value={r.operator}
                        values={['=', '<=', '>=']}
                        change={(operator) => patch({ operator })}
                      />
                    </td>
                    {cell('right', 'B1 + C1')}
                    {cell('tolerance', '0', 34)}
                    <td>
                      <Select
                        caption={r.id + ' 级别'}
                        value={r.level}
                        values={['阻断', '提示']}
                        change={(level) => patch({ level })}
                      />
                    </td>
                    {cell('message', '核对目标', 160)}
                    {cell('ref', '检查依据')}
                    <td>
                      <button
                        className="icon-btn"
                        aria-label={'删除关系 ' + r.id}
                        disabled={rules.length <= 1}
                        onClick={() => update({ rules: rules.filter((_, n) => n !== i) })}
                      >
                        <Trash2 size={14} />
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}

export function ReadPlan({ config }: { config: CrossConfig }) {
  const { plan: p, inputs, edition } = config
  return (
    <>
      <div className="qa-note">
        <b>
          {p.name}　·　{p.date}　·　{p.keys?.join(' + ')}
        </b>
        <br />
        {p.scope || '按下列项目约定执行'}
        {edition && (
          <>
            <br />
            绑定制度版本：{edition.title} · {edition.version}
            {edition.versionDate ? ` · ${edition.versionDate}` : ''}
            {edition.status === 'sample' ? ' · 示例/非正式口径' : ''}
          </>
        )}
      </div>
      <div className="qa-scroll">
        <table>
          <thead>
            <tr>
              <th>报表</th>
              <th>材料与工作表</th>
              <th>报告日列</th>
              <th>分组列</th>
              <th>SHA-256</th>
            </tr>
          </thead>
          <tbody>
            {p.sources.map((s) => {
              const src = inputs[s.id]
              return (
                <tr key={s.id}>
                  <td>
                    <b>{s.id}</b>　{s.name}
                  </td>
                  <td>
                    {src.name}　{src.source.sheet} · 表头第 {src.source.header} 行
                  </td>
                  <td>{s.date}</td>
                  <td>{[s.org, s.currency, s.extra].filter(Boolean).join(' + ')}</td>
                  <td>
                    <code title={src.sha}>{src.sha.slice(0, 12)}</code>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="qa-scroll">
        <table>
          <thead>
            <tr>
              {['指标', '名称', '来源', '统计', '取值列', '单位', '筛选'].map((v) => (
                <th key={v}>{v}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {p.metrics.map((m) => (
              <tr key={m.id}>
                <td>
                  <b>{m.id}</b>
                </td>
                <td>{m.name}</td>
                <td>{m.source}</td>
                <td>{m.op}</td>
                <td>{m.field || '匹配行数'}</td>
                <td>{m.unit}</td>
                <td>{m.where ? m.where + ' ∈ ' + m.values : '全部行'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="qa-scroll">
        <table>
          <thead>
            <tr>
              {['关系', '检查目标', '表达式', '容差', '级别', '依据'].map((v) => (
                <th key={v}>{v}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {p.rules.map((r) => (
              <tr key={r.id}>
                <td>
                  <b>{r.id}</b>
                </td>
                <td>{r.message}</td>
                <td>
                  <code>{r.field}</code>
                </td>
                <td>
                  {r.tolerance} {r.unit}
                </td>
                <td>{r.level}</td>
                <td>{r.ref}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
