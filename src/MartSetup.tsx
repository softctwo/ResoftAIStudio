import { useState } from 'react'
import { saveBlob } from './domain'
import {
  ArrowRight,
  Database,
  GitBranch,
  FileSpreadsheet,
  ListChecks,
  Plus,
  Sparkles,
  X,
  FileCode2,
} from 'lucide-react'
import {
  bound,
  hasOutput,
  layerRoles,
  layers,
  roleNames,
  semanticBinding,
  titles,
  units,
  type Analysis,
  type Binding,
  type BookBinding,
  type Catalog,
  type Do,
  type Draft,
  type Fields,
  type Layer,
  type Profile,
  type Request,
  type View,
} from './mart'
import { checks } from './quality'

type Props = { p: Profile; d: Draft; edit: (x: Partial<Draft>) => void }
type Row = View & { binding: Binding }
export function Field({
  columns,
  value,
  change,
  name,
  labels = {},
}: {
  columns: string[]
  value: string
  change: (s: string) => void
  name: string
  labels?: Fields
}) {
  return (
    <select
      aria-label={name}
      className={value ? '' : 'mt-missing'}
      value={value || ''}
      onChange={(e) => change(e.target.value)}
    >
      <option value="">待指定</option>
      {columns.map((c) => (
        <option key={c} value={c}>
          {c}
          {labels[c] ? ' · ' + labels[c] : ''}
        </option>
      ))}
    </select>
  )
}
export function Unit({
  value,
  change,
  name,
}: {
  value: string
  change: (s: string) => void
  name: string
}) {
  return (
    <select aria-label={name} value={value} onChange={(e) => change(e.target.value)}>
      {units.map((u) => (
        <option key={u}>{u}</option>
      ))}
    </select>
  )
}
function without(fields: Fields, key: string) {
  const data = { ...fields }
  delete data[key]
  return data
}
function FieldsGrid({ d, edit, rows }: { rows: Row[] } & Props) {
  const [extra, name] = useState('')
  const keys = layerRoles(d, 'mart')
  const labels = titles(d)
  const optional = ['second', 'state', 'product']
  const field = (v: Row, k: string, c: string) =>
    edit({
      bindings: d.bindings.map((b) => (b.id === v.id ? { ...b, fields: { ...b.fields, [k]: c } } : b)),
    })
  const adjust = (key: string, add: boolean, label = '') => {
    const isExtra = key.startsWith('x')
    const position = Number(key.slice(1))
    const update = (fields: Fields) => {
      if (add) return { ...fields, [key]: '' }
      const data = without(fields, key)
      if (isExtra)
        for (let j = position + 1; j <= d.options.extra.length; j++) {
          data['x' + (j - 1)] = fields['x' + j] || ''
          delete data['x' + j]
        }
      return data
    }
    const options = { ...d.options }
    if (!add && key === 'state') options.states = ''
    if (isExtra)
      options.extra = add ? [...options.extra, label] : options.extra.filter((_, i) => i + 1 !== position)
    const metrics = d.metrics.map((m) =>
      !add && m.where === key
        ? { ...m, where: '', codes: '' }
        : !add && isExtra && m.where.startsWith('x') && Number(m.where.slice(1)) > position
          ? { ...m, where: 'x' + (Number(m.where.slice(1)) - 1) }
          : m,
    )
    const bindings = rows.map(({ binding: b, layer }) =>
      layer === 'report' ? b : { ...b, fields: update(b.fields) },
    )
    const h = d.history.wire
    edit({
      bindings,
      options,
      metrics,
      history: h ? { ...d.history, wire: { ...h, fields: update(h.fields) } } : d.history,
    })
  }
  return (
    <>
      <div className="mt-heading">
        <h3>字段对应</h3>
        <small>机构、日期与批次由授权视图固定。业务键按原文核对，保留前导零。</small>
      </div>
      <div className="mt-table mt-binding">
        <table>
          <thead>
            <tr>
              <th>校验角色</th>
              {rows.map((v) => (
                <th key={v.id}>
                  {v.label}
                  <small>{layers[v.layer]}</small>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th>金额单位</th>
              {rows.map((v) => (
                <td key={v.id}>
                  <Unit
                    name={v.label + '单位'}
                    value={v.binding.unit}
                    change={(unit) =>
                      edit({ bindings: d.bindings.map((b) => (b.id === v.id ? { ...b, unit } : b)) })
                    }
                  />
                </td>
              ))}
            </tr>
            {keys.map((k) => (
              <tr key={k}>
                <th>
                  {labels[k]}
                  {(optional.includes(k) || k.startsWith('x')) && (
                    <button
                      title={'移除' + labels[k]}
                      disabled={d.metrics.some((m) => m.where === k)}
                      onClick={() => adjust(k, false)}
                    >
                      <X size={14} />
                    </button>
                  )}
                </th>
                {rows.map((v) => (
                  <td key={v.id}>
                    {v.layer === 'report' && !['key', 'currency', 'value'].includes(k) ? (
                      '—'
                    ) : (
                      <>
                        <Field
                          name={v.label + ' · ' + labels[k]}
                          columns={v.columns.filter((c) => !Object.values(v.scope).includes(c))}
                          labels={v.titles}
                          value={v.binding.fields[k]}
                          change={(c) => field(v, k, c)}
                        />
                        {v.layer === 'report' && k === 'key' && <small>指定指标代码</small>}
                      </>
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-line mt-add">
        {optional
          .filter((k) => !keys.includes(k))
          .map((k) => (
            <button className="link" key={k} onClick={() => adjust(k, true)}>
              <Plus size={14} />
              {roleNames[k]}
            </button>
          ))}
        <input
          placeholder="如还款方式"
          maxLength={32}
          value={extra}
          onChange={(e) => name(e.target.value)}
          aria-label="新增核对字段"
        />
        <button
          className="secondary"
          disabled={
            !extra.trim() || d.options.extra.length >= 24 || Object.values(labels).includes(extra.trim())
          }
          onClick={() => {
            adjust('x' + (d.options.extra.length + 1), true, extra.trim())
            name('')
          }}
        >
          <Plus size={14} />
          附加核对列
        </button>
      </div>
      <small>报表的业务键为指标代码。附加列按原文逐列核对，空值要求请在检查规则中配置。</small>
    </>
  )
}
function Analyzer({
  rows,
  p,
  d,
  edit,
  request,
  act,
  model,
}: { rows: Row[]; model: boolean; request: Request; act: Do } & Props) {
  const [text, write] = useState('')
  const [data, show] = useState<Analysis>()
  const [local, enable] = useState(model)
  const bindings = Object.fromEntries(rows.map((v) => [v.id, semanticBinding(v.binding)]))
  const fingerprint = JSON.stringify(bindings)
  const [seen, mark] = useState('')
  const run = () =>
    act('分析物理列、单位和加工片段', async () => {
      show(undefined)
      const info = await request<Analysis>('analyze', {
        profile: p.id,
        views: rows.map((v) => v.id),
        excerpt: text,
        bindings,
        model: local && model,
      })
      show(info)
      mark(fingerprint)
    })
  const suggestions =
    data?.suggestions.filter(
      (s) =>
        seen === fingerprint &&
        layerRoles(d, rows.find((v) => v.id === s.view)!.layer).includes(s.role) &&
        rows.find((v) => v.id === s.view)?.binding.fields[s.role] !== s.column,
    ) || []
  return (
    <section className="mt-ai">
      <div className="mt-heading">
        <h3>
          <Sparkles size={17} />
          加工逻辑分析
        </h3>
        <div className="mt-line">
          <small>只分析元数据与脱敏片段，不执行输入代码</small>
          {p.demo && !text && (
            <button
              className="link"
              onClick={() => {
                write(
                  'INSERT INTO DEMO_LOANS (LOAN_NO, CURRENCY, LOAN_BAL)\nSELECT c.BILL_NO, c.CCY, c.OUTSTANDING_FEN / 100 FROM DEMO_CREDIT c\nUNION ALL\nSELECT w.LOAN_ID, w.CURR, w.PRINCIPAL FROM DEMO_ONLINE w',
                )
                show(undefined)
              }}
            >
              载入演练片段
            </button>
          )}
        </div>
      </div>
      <textarea
        rows={3}
        maxLength={3500}
        aria-label="脱敏加工片段"
        placeholder="可粘贴脱敏的 ETL 片段，检查关联、过滤、口径分支及单位换算。请勿粘贴客户数据、口令或连接串。"
        value={text}
        onChange={(e) => {
          write(e.target.value)
          show(undefined)
        }}
      />
      <div className="mt-heading">
        {model ? (
          <label className="mt-check">
            <input type="checkbox" checked={local} onChange={(e) => enable(e.target.checked)} />
            本机模型补充字段建议及访谈问题
          </label>
        ) : (
          <small>按表结构与脱敏片段分析取数分支，本机模型未启用</small>
        )}
        <button className="secondary" onClick={run}>
          <GitBranch size={15} />
          分析加工逻辑
        </button>
      </div>
      {data && seen === fingerprint && (
        <>
          <div className="mt-tags">
            {data.signals.map((x) => (
              <span key={x.label}>
                第 {x.line} 行 · {x.label}
              </span>
            ))}
          </div>
          <div className="mt-heading">
            <b>取数分支与列对应{data.lineage.length ? ' · ' + data.lineage.length + ' 项' : ''}</b>
            <button
              className="secondary"
              onClick={() =>
                saveBlob(
                  new Blob([Uint8Array.from(atob(data.workbook), (c) => c.charCodeAt(0))], {
                    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                  }),
                  '加工逻辑核实表.xlsx',
                )
              }
            >
              <FileSpreadsheet size={15} />
              下载加工核实表
            </button>
          </div>
          {!!data.lineage.length && (
            <div className="mt-table">
              <table>
                <thead>
                  <tr>
                    <th>分支 / 行号</th>
                    <th>来源列</th>
                    <th>加工线索</th>
                    <th>集市目标列</th>
                    <th>口径核对</th>
                  </tr>
                </thead>
                <tbody>
                  {data.lineage.map((r, i) => (
                    <tr key={i}>
                      <td>
                        第 {r.branch} 路 · 第 {r.line} 行
                      </td>
                      <td>{r.sources.join('、') || '待核实'}</td>
                      <td>{r.method}</td>
                      <td>{r.target || '待核实'}</td>
                      <td className={r.caution ? 'mt-bad' : ''}>{r.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {data.diagnostics.map((s) => (
            <small key={s}>{s}</small>
          ))}
          {data.steps.map((s) => (
            <p key={s}>{s}</p>
          ))}
          {data.model && (
            <p>
              模型提出 {data.suggestions.length} 项列建议，{suggestions.length}{' '}
              项与当前选择不同。核对依据取自字典与脱敏片段。
            </p>
          )}
          {data.suggestions.length > 0 && (
            <details className="mt-model-evidence">
              <summary>查看全部候选依据 · {data.suggestions.length} 项</summary>
              <div className="mt-table">
                <table>
                  <thead>
                    <tr>
                      <th>视图与角色</th>
                      <th>候选列</th>
                      <th>核对状态</th>
                      <th>字典与片段依据</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.suggestions.map((s) => (
                      <tr key={s.view + ':' + s.role}>
                        <td>
                          {rows.find((v) => v.id === s.view)?.label}
                          <small>{roleNames[s.role]}</small>
                        </td>
                        <td>
                          <code>{s.column}</code>
                        </td>
                        <td className={s.status === '与联测一致' ? '' : 'mt-bad'}>{s.status}</td>
                        <td>{s.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
          {suggestions.map((s) => (
            <div className="mt-heading" key={s.view + s.role}>
              <span>
                {rows.find((v) => v.id === s.view)?.label} · {roleNames[s.role]} → <code>{s.column}</code>
                <small>
                  {s.status} · {s.reason}
                </small>
              </span>
              {s.status === '可复核' ? (
                <button
                  className="secondary"
                  onClick={() =>
                    edit({
                      bindings: d.bindings.map((b) =>
                        b.id === s.view ? { ...b, fields: { ...b.fields, [s.role]: s.column } } : b,
                      ),
                    })
                  }
                >
                  采用该列
                </button>
              ) : (
                <small>请在联测对象中人工核实</small>
              )}
            </div>
          ))}
          <small>
            按明确的投影列、别名和并集顺序提取线索。片段不能证明现场已执行或口径正确，调整联测列或单位后请重新分析。
          </small>
          <strong>业务访谈待核实</strong>
          <ol>
            {data.questions.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ol>
        </>
      )}
    </section>
  )
}
export function MartSetup({
  p,
  d,
  edit,
  request,
  act,
  model,
  seed,
}: { model: boolean; request: Request; act: Do; seed: Draft } & Props) {
  const rows = bound(p, d)
  const change = (layer: Layer, id: string, remove = false) => {
    const active = rows
      .filter((v) => (layer === 'source' ? !(remove && v.id === id) : v.layer !== layer))
      .map((v) => v.binding)
    const v = p.views.find((x) => x.id === id)
    if (!remove && v)
      active.push(
        seed.bindings.find((b) => b.id === id) ?? {
          id,
          unit: v.unit,
          fields: v.fields,
          rules: [],
          books: [],
        },
      )
    const byId = (id: string) => p.views.find((v) => v.id === id)!
    active.sort(
      (a, b) =>
        Object.keys(layers).indexOf(byId(a.id).layer) - Object.keys(layers).indexOf(byId(b.id).layer),
    )
    const returns = active.map((b) => byId(b.id)).filter(hasOutput)
    const history = { ...d.history }
    if (layer === 'report' || layer === 'wire') {
      delete history[layer]
      if (d.mode === 'history' && p.demo && v) history[layer] = seed.history[layer]
    }
    edit({
      bindings: active,
      mode: returns.length ? (d.mode === 'mart' ? '' : d.mode) : 'mart',
      metrics: returns.some((v) => v.layer === 'report') ? d.metrics : [],
      history,
    })
  }
  return (
    <>
      <div className="mt-heading">
        <h3>联测链路</h3>
        <small>{p.demo ? 'B01 包含预置异常，B02 为本次修正数据。' : '请使用同一批次的冻结视图。'}</small>
      </div>
      <div className="mt-lineage">
        {(['source', 'mart', 'report', 'wire'] as Layer[]).map((layer, i) => {
          const options = p.views.filter((v) => v.layer === layer)
          const chosen = rows.filter((v) => v.layer === layer)
          const Icon = [Database, GitBranch, FileSpreadsheet, FileCode2][i]
          return (
            <section key={layer} className={'mt-node ' + (chosen.length ? '' : 'mt-dim')}>
              <h4>
                <Icon size={16} />
                {layers[layer]}
                {i === 0 && <span className="mt-pill">{chosen.length}</span>}
              </h4>
              {layer === 'source' ? (
                <>
                  {chosen.map((v) => (
                    <div key={v.id} className="mt-heading">
                      <b title={v.table}>{v.label}</b>
                      <button aria-label={'移除' + v.label} onClick={() => change(layer, v.id, true)}>
                        <X size={14} />
                      </button>
                    </div>
                  ))}
                  {options.some((v) => !chosen.some((c) => c.id === v.id)) && (
                    <select
                      aria-label="接入源系统"
                      value=""
                      onChange={(e) => change(layer, e.target.value)}
                    >
                      <option value="">添加来源…</option>
                      {options
                        .filter((v) => !chosen.some((c) => c.id === v.id))
                        .map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.label}
                          </option>
                        ))}
                    </select>
                  )}
                  {!chosen.length && <small>跳过源到集市</small>}
                </>
              ) : (
                <>
                  <select
                    aria-label={layers[layer] + '视图'}
                    value={chosen[0]?.id || ''}
                    onChange={(e) => change(layer, e.target.value)}
                    disabled={!options.length}
                  >
                    {layer !== 'mart' && <option value="">不检查此层</option>}
                    {options.map((v) => (
                      <option value={v.id} key={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                  <small>{chosen[0]?.table || '未接入'}</small>
                </>
              )}
              {i === 0 && <ArrowRight className="mt-flow-arrow" size={15} />}
            </section>
          )
        })}
      </div>
      <FieldsGrid p={p} d={d} edit={edit} rows={rows} />
      <Analyzer p={p} d={d} edit={edit} rows={rows} model={model} request={request} act={act} />
    </>
  )
}

export function MartRules({
  p,
  d,
  edit,
  books,
  request,
  act,
}: Props & { books: Catalog['books']; request: Request; act: Do }) {
  const rows = bound(p, d)
  const mart = rows.find((v) => v.layer === 'mart')
  const [which, set] = useState(mart?.id)
  const view = rows.find((v) => v.id === which) || mart
  if (!view) return <div className="mt-warning">请选择集市明细视图</div>
  const b = view.binding
  const change = (x: Partial<Binding>) =>
    edit({ bindings: d.bindings.map((i) => (i.id === view.id ? { ...b, ...x } : i)) })
  const addBook = (id: string) => {
    const book = books.find((v) => v.id === id)
    if (!book) return
    act('核验制度版本和列定义', async () => {
      const pin = await request<BookBinding>('book', {
        profile: p.id,
        view: view.id,
        day: d.scope.day,
        book: { id: book.id, digest: book.digest },
      })
      change({ books: [...b.books, pin] })
    })
  }
  const updateBook = (id: string, patch: Partial<BookBinding>) =>
    change({ books: b.books.map((v) => (v.id === id ? { ...v, ...patch } : v)) })
  const opts = d.options
  const update = (x: Partial<Draft['options']>) => edit({ options: { ...opts, ...x } })
  const labels = titles(d)
  const recipe = (n: number, x: Partial<Draft['metrics'][number]>) =>
    edit({ metrics: d.metrics.map((m, i) => (i === n ? { ...m, ...x } : m)) })
  const newMetric = () =>
    edit({ metrics: [...d.metrics, { code: '', name: '', method: 'sum', where: '', codes: '' }] })
  const rules = b.rules
  const patch = (n: number, x: Partial<Binding['rules'][number]>) =>
    change({ rules: rules.map((r, i) => (i === n ? { ...r, ...x } : r)) })
  const extras = layerRoles(d, 'mart').filter((k) => !['key', 'second', 'currency', 'value'].includes(k))
  return (
    <>
      <div className="mt-heading">
        <h3>
          <ListChecks size={17} />
          基础质量与采集口径
        </h3>
        <span className="mt-pill">适用当前方案</span>
      </div>
      <p className="mt-muted">
        各层内置必填、日期、精度和组合键唯一性检查。配置码表、制度版本和补充规则后再判断具体制度覆盖情况。
      </p>
      <div className="mt-grid">
        <label>
          源到集市合并口径
          <select value={opts.combine} onChange={(e) => update({ combine: e.target.value })}>
            <option value="union">多源并集 · 重键待核</option>
            <option value="sum">跨源同键金额合计</option>
          </select>
        </label>
        <label>
          允许币种
          <input
            placeholder="如 CNY|USD，留空不限定"
            value={opts.currencies}
            onChange={(e) => update({ currencies: e.target.value })}
          />
        </label>
        <label>
          风险分类码表
          <input
            disabled={!extras.includes('state')}
            placeholder={extras.includes('state') ? '如 01|02|03|04|05' : '需先指定风险分类列'}
            value={opts.states}
            onChange={(e) => update({ states: e.target.value })}
          />
        </label>
        <label>
          报文键字节数上限
          <input
            type="number"
            min={1}
            max={2048}
            value={opts.keyBytes || ''}
            onChange={(e) => update({ keyBytes: Number(e.target.value) })}
          />
        </label>
        <label>
          报文键编码
          <select value={opts.encoding} onChange={(e) => update({ encoding: e.target.value })}>
            <option value="utf-8">UTF-8</option>
            <option value="gb18030">GB18030</option>
          </select>
        </label>
        <label className="mt-check">
          <input
            type="checkbox"
            checked={opts.allowNegative}
            onChange={(e) => update({ allowNegative: e.target.checked })}
          />
          允许负金额
        </label>
      </div>
      {opts.combine === 'sum' && (
        <p className="mt-warning">
          只合计不同来源中业务键、机构和币种相同的记录。单源重键或非金额属性冲突仍会阻断核对。
        </p>
      )}
      {rows.some((x) => x.layer === 'report') && (
        <>
          <div className="mt-heading">
            <h3>报表指标复算</h3>
            <button className="secondary" onClick={newMetric} disabled={d.metrics.length >= 48}>
              <Plus size={15} />
              增加指标
            </button>
          </div>
          <small>
            逐机构、逐币种从集市独立汇总。金额换算为元，笔数按整数原值核对。未配置公式的指标会标为待核。
          </small>
          <div className="mt-table">
            <table>
              <thead>
                <tr>
                  <th>指标代码</th>
                  <th>名称</th>
                  <th>复算方法</th>
                  <th>筛选字段</th>
                  <th>纳入码值</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {d.metrics.map((m, i) => (
                  <tr key={i}>
                    <td>
                      <input
                        aria-label={'指标代码' + (i + 1)}
                        value={m.code}
                        onChange={(e) => recipe(i, { code: e.target.value })}
                      />
                    </td>
                    <td>
                      <input
                        aria-label={'指标名称' + (i + 1)}
                        value={m.name}
                        onChange={(e) => recipe(i, { name: e.target.value })}
                      />
                    </td>
                    <td>
                      <select
                        aria-label={'复算方法' + (i + 1)}
                        value={m.method}
                        onChange={(e) => recipe(i, { method: e.target.value })}
                      >
                        <option value="sum">余额合计</option>
                        <option value="count">明细笔数</option>
                      </select>
                    </td>
                    <td>
                      <select
                        aria-label={'筛选字段' + (i + 1)}
                        value={m.where}
                        onChange={(e) => recipe(i, { where: e.target.value, codes: '' })}
                      >
                        <option value="">全部明细</option>
                        {extras.map((k) => (
                          <option key={k} value={k}>
                            {labels[k]}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <input
                        aria-label={'纳入码值' + (i + 1)}
                        value={m.codes}
                        placeholder={m.where ? '如 01|02' : '—'}
                        disabled={!m.where}
                        onChange={(e) => recipe(i, { codes: e.target.value })}
                      />
                    </td>
                    <td>
                      <button
                        className="link"
                        onClick={() => edit({ metrics: d.metrics.filter((_, j) => j !== i) })}
                      >
                        移除
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!d.metrics.length && <p>请配置至少一个待核对的实际指标代码。</p>}
          </div>
        </>
      )}
      <div className="mt-heading">
        <h3>制度依据与补充检查</h3>
        <label>
          应用到视图
          <select aria-label="规则适用视图" value={view.id} onChange={(e) => set(e.target.value)}>
            {rows.map((v) => (
              <option key={v.id} value={v.id}>
                {v.label}（{v.binding.books.length + v.binding.rules.length}）
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="mt-rule-area">
        <label>
          引用项目已发布规则
          <select
            aria-label="引用项目已发布规则"
            value=""
            disabled={!d.scope.day || b.books.length >= 6}
            onChange={(e) => addBook(e.target.value)}
          >
            <option value="">
              {!d.scope.day
                ? '请先选择报告日'
                : b.books.length >= 6
                  ? '每张视图最多 6 个制度版本'
                  : '按报告日选择制度版本'}
            </option>
            {books
              .filter((x) => x.demo === p.demo && !b.books.some((y) => y.id === x.id))
              .map((x) => (
                <option key={x.id} value={x.id}>
                  {x.title} R{x.revision} · {x.nrules} 条 · {x.start} 起
                </option>
              ))}
          </select>
        </label>
        {b.books.map((pin) => {
          const book = books.find((y) => y.id === pin.id)
          const cols = Object.entries(pin.columnMap)
          const differs = cols.some(([field, col]) => field !== col)
          const complete =
            cols.every(([, col]) => col) && new Set(Object.values(pin.columnMap)).size === cols.length
          return (
            <div className="mt-book" key={pin.id}>
              <div className="mt-heading">
                <b>
                  {book?.title || '待复核版本'} · R{book?.revision}　{book?.nrules} 条检查
                </b>
                <button
                  className="link"
                  onClick={() => change({ books: b.books.filter((y) => y.id !== pin.id) })}
                >
                  移除
                  <X size={14} />
                </button>
              </div>
              <small>
                {book?.document} · {book?.start} 至 {book?.end || '未指定截止日'} ·{' '}
                {pin.digest.slice(0, 12)}
                {pin.manual > 0 ? ' · ' + pin.manual + ' 项另需人工核验' : ''}
              </small>
              <div className="mt-book-fields">
                {cols.map(([field, col]) => (
                  <label key={field}>
                    {field} {pin.notes?.[field]}
                    <Field
                      name={'制度字段 ' + field}
                      columns={view.columns}
                      labels={view.titles}
                      value={col}
                      change={(value) =>
                        updateBook(pin.id, {
                          columnMap: { ...pin.columnMap, [field]: value },
                          confirmed: false,
                        })
                      }
                    />
                  </label>
                ))}
              </div>
              {!complete ? (
                <span className="mt-bad">请为每个检查字段和条件字段指定不同的授权列。</span>
              ) : differs ? (
                <label className="mt-check">
                  <input
                    type="checkbox"
                    checked={pin.confirmed}
                    onChange={(e) => updateBook(pin.id, { confirmed: e.target.checked })}
                  />
                  已核实异名列的业务含义、单位、码值和日期格式
                </label>
              ) : (
                <small>使用同名列。请核实业务含义与格式。</small>
              )}
              <small>制度规则在原始列值上执行，字段对应不会转换单位或改写已发布的规则。</small>
            </div>
          )
        })}
        {!b.books.length && (
          <small>尚未引用。请在合规校验中复核并发布制度规则，联测会按报告日校验适用期。</small>
        )}
      </div>
      <div className="mt-heading">
        <b>本次补充规则 · {view.label}</b>
        <button
          className="secondary"
          disabled={rules.length >= 48}
          onClick={() => {
            let n = 1
            while (rules.some((r) => r.id === 'R' + n)) n++
            change({
              rules: [
                ...rules,
                {
                  id: 'R' + n,
                  field: b.fields.value || '',
                  check: 'required',
                  level: '阻断',
                  arg: '',
                  skipBlank: false,
                  message: '',
                },
              ],
            })
          }}
        >
          <Plus size={15} />
          增加规则
        </button>
      </div>
      {rules.map((r, i) => (
        <div className="mt-rule" key={i}>
          <Field
            columns={view.columns}
            name={'规则字段' + (i + 1)}
            labels={view.titles}
            value={r.field}
            change={(field) => patch(i, { field })}
          />
          <select
            aria-label={'检查方式' + (i + 1)}
            value={r.check}
            onChange={(e) => patch(i, { check: e.target.value, arg: '' })}
          >
            {Object.entries(checks).map(([k, [label]]) => (
              <option value={k} key={k}>
                {label}
              </option>
            ))}
          </select>
          <input
            aria-label={'参数' + (i + 1)}
            disabled={!checks[r.check]?.[1]}
            placeholder={checks[r.check]?.[1] || '无需参数'}
            value={r.arg}
            onChange={(e) => patch(i, { arg: e.target.value })}
          />
          <select
            aria-label={'级别' + (i + 1)}
            value={r.level}
            onChange={(e) => patch(i, { level: e.target.value })}
          >
            <option>阻断</option>
            <option>提示</option>
          </select>
          <button className="link" onClick={() => change({ rules: rules.filter((_, j) => j !== i) })}>
            移除
          </button>
          <small>
            {r.id} · {checks[r.check]?.[2]}
          </small>
          <input
            className="mt-rule-text"
            placeholder="规则来源与口径说明"
            aria-label={'规则说明' + (i + 1)}
            value={r.message}
            onChange={(e) => patch(i, { message: e.target.value })}
          />
        </div>
      ))}
    </>
  )
}
