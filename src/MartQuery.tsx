import { useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ListFilter,
  Rows3,
  Route,
  Check,
  ChevronRight,
  Database,
  FileSearch,
  History,
  LockKeyhole,
  Play,
  ShieldCheck,
  Table2,
} from 'lucide-react'
import MartLookup from './MartLookup'
import { formatTime } from './domain'
import {
  display,
  layers,
  num,
  ready,
  scopeLabel,
  semanticBinding,
  type Binding,
  type Draft,
  type LookupAnswer,
  type LookupPlan,
  type Profile,
  type Scope,
  type QueryLog,
  type QueryPreview,
  type QueryResult,
  type Request,
  type Do,
} from './mart'

type Props = {
  view?: string
  select: (id: string) => void
  ai: boolean
  enable: (v: boolean) => void
  question: string
  ask: (value: string) => void
  profile: Profile
  scope: Scope
  bindings: Binding[]
  options: Draft['options']
  model: boolean
  request: Request
  act: Do
  refresh: () => Promise<void>
  logs: QueryLog[]
  test: () => void
}
export default function MartQuery({
  profile: p,
  view,
  select,
  ai,
  enable,
  question,
  ask,
  scope,
  bindings,
  options,
  model,
  request,
  act,
  refresh,
  logs,
  test,
}: Props) {
  const selected = view ?? p.views.find((v) => v.layer === 'mart')?.id ?? p.views[0].id
  const [preview, show] = useState<QueryPreview>()
  const [answer, result] = useState<QueryResult>()
  const [lookup, trace] = useState<{ plan: LookupPlan; answer?: LookupAnswer }>()
  const [history, log] = useState(false)
  const [group, retain] = useState<{ preview: QueryPreview; answer: QueryResult; index: number }>()
  const input = useRef<HTMLTextAreaElement>(null)
  const resultArea = useRef<HTMLDivElement>(null)
  const reveal = () =>
    requestAnimationFrame(() => {
      const pane = resultArea.current
      const target = pane?.querySelector('.mt-answer') ?? pane?.querySelector('.mt-query-preview')
      if (
        target &&
        (target.getBoundingClientRect().top < 70 ||
          target.getBoundingClientRect().top > window.innerHeight - 140)
      )
        target.scrollIntoView({ block: 'center' })
    })
  const v = p.views.find((x) => x.id === selected)!
  const bound = bindings.find((x) => x.id === selected)
  const binding = bound && semanticBinding(bound)
  const role = binding?.fields ?? v.fields
  const label = (r: string, fallback: string) => {
    const col = role?.[r]
    const title = v.titles[col]
    return title && Object.values(v.titles).filter((name) => name === title).length === 1
      ? title
      : col || fallback
  }
  const heading = (value: string) => {
    const code = value.split(' ')[0]
    const hint = v.titles[code]
    if (!hint || hint === code) return value
    return (
      <>
        {hint}
        {value.slice(code.length)}
        <small>{code}</small>
      </>
    )
  }
  const align = (value: string) =>
    value.split(' ')[0] === role?.value || /笔数$|空值率$|值数$|^组内序号$/.test(value) ? 'mt-numeric' : ''
  const amount = label('value', v.layer === 'report' ? '指标值' : '余额')
  const keyName = label('key', v.layer === 'report' ? '指标代码' : '借据号')
  const classification = label('state', '风险分类')
  const linked = bindings.filter((b) => p.views.some((x) => x.id === b.id && x.layer !== 'report'))
  const canTrace =
    !!bound &&
    v.layer !== 'report' &&
    !!role?.key &&
    linked.length > 1 &&
    linked.some((b) => p.views.some((x) => x.id === b.id && x.layer === 'mart'))
  const keyIndex = canTrace && answer ? answer.headers.indexOf(role.key) : -1
  const examples =
    v.layer === 'report'
      ? [`按机构和币种汇总${amount}`, `按${keyName}统计笔数`, `查重复${keyName}`, '查看前 20 条明细']
      : [
          role?.value && role?.currency ? `按机构和币种汇总${amount}` : '按机构统计笔数',
          role?.value && role?.currency ? '按机构查余额最高的前两笔' : '本批次有多少笔',
          ...(role?.key ? [`查重复${keyName}`] : []),
          ...(canTrace && p.demo ? ['追查借据号 000204'] : []),
          ...(role?.state ? [`按机构统计${classification}空值率`] : []),
          ...(role?.key ? [`按机构统计${keyName}去重笔数`] : []),
          '查看前 20 条明细',
        ]
  const reset = (s: string) => {
    ask(s)
    retain(undefined)
    show(undefined)
    result(undefined)
  }
  const insertColumn = (column: string) => {
    const box = input.current
    if (!box) return
    const start = box.selectionStart
    const value = question.slice(0, start) + column + question.slice(box.selectionEnd)
    if (value.length > 240) return
    reset(value)
    requestAnimationFrame(() => {
      box.focus()
      box.setSelectionRange(start + column.length, start + column.length)
    })
  }
  const locate = (index: number) =>
    act('核对所选分组', async () => {
      if (!answer?.detailKey || !preview) return
      const child = await request<QueryPreview>('detailPlan', {
        detailKey: answer.detailKey,
        position: index,
        cells: answer.rows[index],
      })
      retain({ preview, answer, index })
      show(child)
      result(undefined)
      reveal()
    })
  const back = () => {
    if (!group) return
    show(group.preview)
    result(group.answer)
    retain(undefined)
    requestAnimationFrame(() =>
      resultArea.current?.querySelector<HTMLButtonElement>('[data-group="' + group.index + '"]')?.focus(),
    )
  }
  const previewLookup = (text: string) =>
    act('核对跨层取数范围', async () => {
      const plan = await request<LookupPlan>('lookupPlan', {
        profile: p.id,
        stamp: p.stamp,
        options,
        scope,
        view: v.id,
        question: text,
        bindings: linked.map(({ id, fields, unit }) => ({ id, fields, unit })),
      })
      trace({ plan })
    })
  const doLookup = () =>
    act('核对各层原值并复读确认', async () => {
      if (!lookup) return
      try {
        const details = await request<LookupAnswer>('lookup', { token: lookup.plan.token, confirmed: true })
        trace({ plan: lookup.plan, answer: details })
      } catch (e) {
        trace(undefined)
        throw e
      }
      await refresh()
    })
  const plan = () =>
    /^(?:请|帮我|请帮我)?(?:追查|追踪|追溯|跨层核对)/.test(question.trim())
      ? previewLookup(question)
      : act('解析问题并核验视图', async () => {
          show(undefined)
          result(undefined)
          show(
            await request<QueryPreview>('queryPlan', {
              profile: p.id,
              scope,
              view: v.id,
              question,
              binding,
              model: ai && model,
            }),
          )
        })
  const run = () =>
    act('读取授权视图', async () => {
      if (!preview) return
      try {
        result(await request<QueryResult>('query', { token: preview.token, confirmed: true }))
        reveal()
      } catch (e) {
        show(undefined)
        retain(undefined)
        throw e
      }
      await refresh()
    })
  if (lookup)
    return (
      <MartLookup
        {...lookup}
        run={doLookup}
        back={() => {
          trace(undefined)
          reveal()
        }}
        test={test}
      />
    )
  return (
    <div className="mt-query">
      <div className="mt-objects">
        <div className="mt-line">
          <strong>可查询视图</strong>
          <span className="mt-pill">{p.views.length}</span>
        </div>
        {p.views.map((x) => (
          <button
            type="button"
            key={x.id}
            className={x.id === selected ? 'on' : ''}
            aria-pressed={x.id === selected}
            onClick={() => {
              select(x.id)
              reset(question)
              log(false)
            }}
          >
            <Table2 size={16} />
            <span>
              {x.label}
              <small>{x.table}</small>
            </span>
            {x.id === selected && <ChevronRight size={16} />}
          </button>
        ))}
        <button className="mt-query-history" onClick={() => log(!history)}>
          <History size={16} />
          {history ? '返回问数' : '查询记录'}
        </button>
      </div>
      {history ? (
        <div className="mt-query-main">
          <h3>项目查询记录</h3>
          <small>保留最近 30 条取数范围、计数和结果指纹。问题原文和返回明细不写入日志。</small>
          <div className="mt-table">
            <table>
              <thead>
                <tr>
                  <th>时间 / 操作人</th>
                  <th>数据源 · 视图</th>
                  <th>查询范围</th>
                  <th>读取 / 结果</th>
                  <th>结果指纹</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((l) => (
                  <tr key={l.id}>
                    <td>
                      {formatTime(l.created)}
                      <small>{l.actor}</small>
                    </td>
                    <td>
                      {l.profile} · {l.view}
                      <small>{l.operationLabel || l.operation}</small>
                    </td>
                    <td>{scopeLabel(l.scope)}</td>
                    <td>
                      {num(l.scanned)} / {num(l.returned)}
                    </td>
                    <td title={l.proof}>{l.proof.slice(0, 12)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!logs.length && <p>暂无查询记录</p>}
          </div>
        </div>
      ) : (
        <div className="mt-query-main" ref={resultArea}>
          <div className="mt-heading">
            <h3>
              <Database size={17} />
              {v.label}
              <span className="mt-pill">{layers[v.layer]}</span>
            </h3>
            <div className="mt-line">
              <span className="mt-muted">
                {v.engine === 'dbx'
                  ? 'dbx · ' + v.dialect
                  : v.engine === 'fixture'
                    ? '演练 · SQLite'
                    : 'SQLite'}{' '}
                · {binding ? '联测口径' : '视图口径'} · {binding?.unit ?? v.unit}
              </span>
              <button className="link" onClick={test}>
                配置联测
                <ArrowRight size={14} />
              </button>
            </div>
          </div>
          {group ? (
            <section className="mt-parent-result">
              <div className="mt-heading">
                <button className="link" onClick={back}>
                  <ArrowLeft size={15} />
                  返回原汇总
                </button>
                <small>上次查询 · {group.answer.digest.slice(0, 12)}</small>
              </div>
              <strong>{question}</strong>
              <div className="mt-group-fields">
                {group.answer.headers.map((h, k) => (
                  <div key={h + k}>
                    <small>{h}</small>
                    <b>{display(group.answer.rows[group.index][k])}</b>
                  </div>
                ))}
              </div>
            </section>
          ) : (
            <>
              <div className="mt-composer">
                <textarea
                  ref={input}
                  value={question}
                  maxLength={240}
                  rows={2}
                  placeholder="输入中文问题，例如按机构和币种汇总贷款余额"
                  aria-label="数据库问题"
                  onChange={(e) => reset(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && question && ready(scope)) plan()
                  }}
                />
                <div className="mt-heading">
                  {model ? (
                    <label className="mt-check">
                      <input
                        type="checkbox"
                        checked={ai}
                        onChange={(e) => {
                          enable(e.target.checked)
                          reset(question)
                        }}
                      />
                      复杂问法使用本机模型
                    </label>
                  ) : (
                    <small>
                      <LockKeyhole size={13} /> 本机标准解析 · 仅只读
                    </small>
                  )}
                  <button className="primary" onClick={plan} disabled={!question.trim() || !ready(scope)}>
                    <FileSearch size={16} />
                    预览查询
                  </button>
                </div>
              </div>
              <div className="mt-examples">
                {examples.map((x) => (
                  <button key={x} onClick={() => reset(x)}>
                    {x}
                  </button>
                ))}
              </div>
            </>
          )}
          {!ready(scope) && <div className="mt-warning">请先选择报告日、机构和批次。</div>}
          {preview && (
            <section className="mt-query-preview">
              <div className="mt-heading">
                <h3>
                  <ShieldCheck size={17} />
                  <span>
                    {preview.plan.filters.length
                      ? preview.plan.summary.split(' → ').slice(1).join(' → ')
                      : preview.plan.summary}
                  </span>
                </h3>
                <span className="mt-pill">{preview.engine}</span>
              </div>
              {preview.plan.filters.length > 0 && (
                <div className="mt-filter-chain" aria-label="筛选条件">
                  <ListFilter size={15} />
                  {preview.plan.filters.map((f, i) => (
                    <span key={i}>
                      <b>
                        {v.titles[f.field] || f.field} {f.operator} {f.operand}
                        {f.field === role?.value ? (binding?.unit ?? v.unit) : ''}
                      </b>
                      <small>
                        {preview.plan.exact.some(([col]) => col === f.field && f.operator === '=')
                          ? '库内精确筛选'
                          : '沙箱核对'}
                      </small>
                    </span>
                  ))}
                </div>
              )}
              <div className="mt-muted">
                {scopeLabel(preview.scope)} ·{' '}
                {preview.plan.aggregate
                  ? '在数据库内汇总，核对范围和总笔数，仅传回分组结果。'
                  : '先读取范围内的必要列，在沙箱内精确计算。'}
                最多显示 {preview.plan.limit} 行。
                {['empty', 'nullRate', 'nullCount'].includes(preview.plan.operation)
                  ? 'NULL、空串及仅含半角空格、制表符或换行的内容按空值统计。'
                  : ''}
              </div>
              {preview.plan.control && (
                <div className={answer ? 'mt-recount checked' : 'mt-recount'}>
                  <ShieldCheck size={15} />
                  {answer ? '笔数和所选统计值与原分组一致。' : '将重新读取本组数据，复算相符后才显示明细。'}
                  {preview.plan.control.operation.startsWith('null') ? '仅列出空值记录。' : ''}
                  <small>按当前批次复核，不保证每一笔未变动。</small>
                </div>
              )}
              <details open={!answer}>
                <summary>只读 SQL · {v.table}</summary>
                <pre>{preview.plan.sql}</pre>
              </details>
              {!answer && (
                <div className="mt-heading">
                  <small>确认视图、比较符和单位后执行。预览 10 分钟内仅可使用一次。</small>
                  <button className="primary" onClick={run}>
                    <Play size={15} />
                    确认只读查询
                  </button>
                </div>
              )}
            </section>
          )}
          {answer ? (
            <div className="mt-answer">
              <div className="mt-heading">
                <h3>
                  <Check size={16} />
                  {group ? '明细核对' : '查询结果'}
                </h3>
                <span className="mt-muted">
                  {answer.transferred !== undefined
                    ? '库内统计 ' + num(answer.scanned) + ' 笔 · 传回 ' + num(answer.transferred) + ' 行'
                    : (preview?.plan.exact.length ? '库内筛选后读取 ' : '读取 ') +
                      num(answer.scanned) +
                      ' 笔' +
                      (answer.filtered !== answer.scanned
                        ? ' · 沙箱筛选后 ' + num(answer.filtered) + ' 笔'
                        : '')}{' '}
                  · 结果 {num(answer.total)} 行
                </span>
              </div>
              <div className="mt-table">
                <table>
                  <thead>
                    <tr>
                      {answer.headers.map((c, i) => (
                        <th key={i} className={align(c)}>
                          {heading(c)}
                        </th>
                      ))}
                      {answer.unavailable && <th>逐笔核对</th>}
                      {keyIndex >= 0 && <th>加工链路</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {answer.rows.map((r, i) => (
                      <tr key={i}>
                        {r.map((s, k) => (
                          <td key={k} className={align(answer.headers[k])}>
                            {s === null || s === '' ? <span className="mt-missing">{display(s)}</span> : s}
                          </td>
                        ))}
                        {answer.unavailable && (
                          <td className="mt-drill-cell">
                            {answer.unavailable[i] ? (
                              <small>{answer.unavailable[i]}</small>
                            ) : (
                              <button
                                type="button"
                                className="link"
                                data-group={i}
                                onClick={() => locate(i)}
                              >
                                <Rows3 size={14} />
                                {preview?.plan.operation.startsWith('null') ? '查空值明细' : '查看明细'}
                                <ChevronRight size={14} />
                              </button>
                            )}
                          </td>
                        )}
                        {keyIndex >= 0 && (
                          <td className="mt-drill-cell">
                            {r[keyIndex] && /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,47}$/.test(r[keyIndex]) ? (
                              <button
                                type="button"
                                className="link"
                                onClick={() => previewLookup('追查业务键 ' + r[keyIndex])}
                              >
                                <Route size={14} />
                                跨层追查
                              </button>
                            ) : (
                              <small>请核对编号</small>
                            )}
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!answer.total && <p>选定范围内没有匹配记录。</p>}
              </div>
              <small>
                结果指纹 {answer.digest.slice(0, 16)}　
                {answer.truncated ? '仅显示排序后的前 ' + answer.rows.length + ' 行。' : ''}
                {answer.ignored ? '筛选或查重忽略 ' + answer.ignored + ' 笔空值。' : ''}
                {answer.average ? '平均值保留六位小数。' : ''}
              </small>
            </div>
          ) : (
            !preview && (
              <div className="mt-help">
                <strong>可以查什么</strong>
                <p>
                  查明细、重复值和空值率，或按字段汇总、求平均、排名。最多用“且”连接 4 个条件，例如“机构为{' '}
                  {scope.orgs[0] || '001'} 且余额小于 0 的明细”。可从分组结果继续追查明细。
                  {canTrace && <> 使用“追查业务键 编号”核对当前联测范围内的上游、集市和报文。</>}
                </p>
                <p>
                  金额沿用联测设置，未参加联测的视图采用配置单位。币种始终分开。请输入业务问题，请勿输入
                  SQL、口令或客户信息。
                </p>
              </div>
            )
          )}
          {!group && (
            <details>
              <summary>已授权的 {v.columns.length} 个字段 · 点击插入列名</summary>
              <div className="mt-tags mt-code-list">
                {v.columns.map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => insertColumn(c)}
                    aria-label={'插入列名 ' + c}
                    disabled={question.length + c.length > 240}
                  >
                    {v.titles[c]} <code>{c}</code>
                  </button>
                ))}
              </div>
            </details>
          )}
        </div>
      )}
    </div>
  )
}
