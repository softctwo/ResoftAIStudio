import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  ArrowRight,
  ArrowRightLeft,
  ChevronLeft,
  ChevronRight,
  Download,
  Search,
  Sparkles,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { downloadQa, qa, type EvidenceSelection } from './quality'
import './quality-moves.css'

type Props = {
  project: string
  id: string
  selection: EvidenceSelection
  stamp: string
  target: string
  names: string[]
  values: string[]
  rule: string
  reason: string
  demo: boolean
}
type Point = { ref: number; line: number; raw: string; amount: string }
type RecordChange = {
  status: string
  keys: string[]
  group: string
  previous: Point | null
  current: Point | null
  change: string
}
type Term = {
  ref: number
  alias: string
  system: string
  physical: string
  op: string
  unit: string
  column: string
  sign: number
  group: string
  role: string
  keys: string[]
  counts: number[]
  totals: (string | null)[]
  states: string[]
  sources: { name: string; sheet: string; sha: string }[]
}
type Question = { category: string; count: number; owner: string; action: string; sources: string }
type Order = { mode: string; items: Question[]; warning: string; comparison: string }
type Report = {
  matchedOffset: string
  matchedNet: string
  added: string
  removed: string
  checklist: Question[]
  refs: Term[]
  positive: string
  negative: string
  net: string
  offset: string
  unit: string
  paired: number
  changed: number
  counts: Record<string, number>
  totals: string[]
  revisions: number[]
  full: boolean
  target: string
  day: string
  comparison: string
  items: RecordChange[]
  size: number
  total: number
  page: number
}
type Filter = { filter: string; ref: number; query: string; page: number }
const base: Filter = { filter: '有变化', ref: 0, query: '', page: 1 }
const signed = (s: string) => (s === '0' || s.startsWith('-') ? s : '+' + s)
function code(s: string) {
  return s.trim() !== s || /[\p{Cc}\p{Cf}]/u.test(s)
    ? JSON.stringify(s).replace(/\p{Cf}/gu, (c) => '\\u{' + c.codePointAt(0)!.toString(16) + '}')
    : s
}

function Cell({ point, terms, unit }: { point: Point | null; terms: Map<number, Term>; unit: string }) {
  if (!point) return <span className="qm-none">本侧无此键</span>
  const t = terms.get(point.ref)!
  return (
    <>
      <div className="qm-flex">
        <b>{t.system}</b>
        <strong>
          {point.amount} {unit}
        </strong>
      </div>
      <small>
        {t.alias} · 原行 {point.line} · {t.op === '计数' ? '计 1 笔' : point.raw + ' ' + t.unit}
        {t.sign === -1 ? ' · 减项' : ''}
      </small>
    </>
  )
}

function Receipt({ item, side, terms }: { item: RecordChange; side: 0 | 1; terms: Map<number, Term> }) {
  const point = side === 0 ? item.previous : item.current
  const name = side === 0 ? '上轮' : '本轮'
  if (!point)
    return (
      <div>
        <b>{name}</b>
        <p>本笔组成中未找到该键。</p>
      </div>
    )
  const t = terms.get(point.ref)!
  const source = t.sources[side]
  return (
    <div>
      <b>
        {name} · {t.system} / {t.physical}
        {t.column ? '.' + t.column : ''}
      </b>
      <p>
        {source.name}
        {source.sheet ? ' · ' + source.sheet : ''} · 原行 {point.line}
      </p>
      <p>
        组成行 {point.ref} · {t.role} · {t.op} · {t.sign === 1 ? '加' : '减'} · {t.unit}
      </p>
      <p>{item.keys.map((v, i) => t.keys[i] + ' = ' + code(v)).join(' / ')}</p>
      <small>SHA-256　{source.sha}</small>
    </div>
  )
}
function Grid({ report }: { report: Report }) {
  const terms = new Map(report.refs.map((t) => [t.ref, t]))
  return (
    <div className="qm-scroll">
      <table>
        <thead>
          <tr>
            <th>匹配键</th>
            <th>上轮 R{report.revisions[0]} · 来源与贡献</th>
            <th>本轮 R{report.revisions[1]} · 来源与贡献</th>
            <th>贡献差</th>
          </tr>
        </thead>
        <tbody>
          {report.items.map((item, i) => (
            <Move key={i} item={item} terms={terms} unit={report.unit} />
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Move({ item, terms, unit }: { item: RecordChange; terms: Map<number, Term>; unit: string }) {
  const [open, toggle] = useState(false)
  return (
    <>
      <tr className={open ? 'current' : ''}>
        <td>
          <button className="qm-key" aria-expanded={open} onClick={() => toggle(!open)}>
            <ChevronRight size={14} />
            <span>{item.keys.map(code).join(' / ')}</span>
          </button>
          <small>{item.group ? '防重组 · ' + item.group : '同一组成项'}</small>
        </td>
        <td>
          <Cell point={item.previous} terms={terms} unit={unit} />
        </td>
        <td>
          <Cell point={item.current} terms={terms} unit={unit} />
        </td>
        <td>
          <strong className={item.change === '0' ? '' : item.change.startsWith('-') ? 'down' : 'up'}>
            {signed(item.change)} {unit}
          </strong>
          <small>{item.status}</small>
        </td>
      </tr>
      {open && (
        <tr>
          <td colSpan={4} className="qm-extra">
            <div className="qm-receipt">
              <Receipt item={item} side={0} terms={terms} />
              <Receipt item={item} side={1} terms={terms} />
            </div>
          </td>
        </tr>
      )}
    </>
  )
}

function Totals({ r }: { r: Report }) {
  const change = (amount: string) => signed(amount) + ' ' + r.unit
  return (
    <>
      <div className="qm-totals">
        <div>
          <span>
            送测值 · R{r.revisions[0]} 到 R{r.revisions[1]}
          </span>
          <strong>
            {r.totals[0] || '留空'}
            <ArrowRight size={15} />
            {r.totals[1] || '留空'} {r.unit}
          </strong>
        </div>
        <div>
          <span>正向变化</span>
          <strong className="up">{change(r.positive)}</strong>
        </div>
        <div>
          <span>负向变化</span>
          <strong className="down">{change(r.negative)}</strong>
        </div>
        <div>
          <span>相互抵消</span>
          <strong>
            {r.offset} {r.unit}
          </strong>
        </div>
        <div>
          <span>贡献净变动</span>
          <strong>{change(r.net)}</strong>
        </div>
      </div>
      {!r.full && <p className="qm-tip">有一侧送测值留空。此处只核算有原行的贡献，不能代替送测总差。</p>}
      {r.offset !== '0' && r.full && (
        <p className="qm-tip">
          逐笔变化有 {r.offset} {r.unit} 相互抵消。
          {r.counts['仅本轮'] || r.counts['仅上轮']
            ? '其中两轮同键的贡献变化相抵 ' + r.matchedOffset + ' ' + r.unit + '，另有单侧出现的记录。'
            : '请按匹配键查阅两轮原行，核实各笔变动依据。'}
        </p>
      )}
      <details className="qm-sums">
        <summary>查看 {r.refs.length} 个组成项的笔数、小计与匹配范围</summary>
        <p>
          同键净变动 {signed(r.matchedNet)} {r.unit}，其中正负相抵 {r.matchedOffset} {r.unit}。仅本轮贡献计入{' '}
          {signed(r.added)} {r.unit}，仅上轮贡献扣除后影响 {signed(r.removed)} {r.unit}。
        </p>
        {r.refs.map((t) => (
          <div key={t.ref}>
            <span>
              <b>{t.system}</b> · {t.alias} · 组成行 {t.ref}
              <small>{t.keys.join(' / ')}</small>
            </span>
            <span>
              {t.group ? '防重组 · ' + t.group : '只在本组成项内匹配'}
              <small>
                {t.op} · {t.sign === 1 ? '加' : '减'} · {t.unit}
              </small>
            </span>
            {t.totals.map((n, i) => (
              <span key={i}>
                {t.counts[i]} 笔 · {n ?? '留空'} {r.unit}
                <small>
                  R{r.revisions[i]} · {t.states[i]}
                </small>
              </span>
            ))}
          </div>
        ))}
      </details>
    </>
  )
}

function Questions({
  report,
  input,
  focus,
  disabled,
}: {
  report: Report
  input: Props
  focus: (category: string) => void
  disabled: boolean
}) {
  const { can } = useAccess()
  const [order, show] = useState<Order>()
  const [pending, wait] = useState(false)
  const [error, fail] = useState('')
  async function rank() {
    if (pending || disabled) return
    wait(true)
    fail('')
    const { id, selection, project, target, stamp } = input
    try {
      const v = await qa<Order>(project, 'traceOrder', {
        id,
        ...selection,
        target,
        stamp,
        comparison: report.comparison,
      })
      if (v.comparison !== report.comparison) throw new Error('核验依据已更新，请重新核对。')
      show(v)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  if (!report.checklist.length) return null
  return (
    <details className="qm-list">
      <summary>核实清单 · {report.checklist.length} 类</summary>
      <div className="qm-flex">
        <b>{order?.mode || '按证据类型排序'}</b>
        {can('analysis') && report.checklist.length > 1 && (
          <>
            <button className="secondary" onClick={rank} disabled={pending || disabled}>
              {pending ? <Spinner /> : <Sparkles size={14} />}智能核查顺序
            </button>
            <small>本机模型仅接收变动类别和数量</small>
          </>
        )}
      </div>
      {(error || order?.warning) && (
        <p className="qm-tip" role="status">
          {error || order?.warning}
        </p>
      )}
      {(order?.items || report.checklist).map((v) => (
        <div className="qm-ask" key={v.category}>
          <div>
            <button className="link" onClick={() => focus(v.category)} disabled={disabled}>
              {v.category} · {v.count} 项
            </button>
            <small>建议核实岗 · {v.owner}</small>
          </div>
          <div>
            {v.action}
            <small>核对材料　{v.sources}</small>
          </div>
        </div>
      ))}
      <small>
        点击类别可定位核对项。Excel 中的核实清单附有经办、约定日期和回收证据空栏，按固定次序导出。
      </small>
    </details>
  )
}

function Window({ input, close }: { input: Props; close: () => void }) {
  const { project, id, selection, stamp, target, names, values, rule, demo } = input
  const { can } = useAccess()
  const [r, set] = useState<Report>()
  const [f, filter] = useState(base)
  const [search, write] = useState('')
  const [busy, wait] = useState(true)
  const [exporting, working] = useState(false)
  const [error, fail] = useState('')
  const [confirmed, consent] = useState(false)
  const token = JSON.stringify(selection)
  const pages = r ? Math.max(1, Math.ceil(r.total / r.size)) : 1
  useEffect(() => {
    let active = true
    fail('')
    wait(true)
    consent(false)
    qa<Report>(project, 'traceMoves', { id, ...JSON.parse(token), target, stamp, ...f })
      .then((data) => {
        if (active) set(data)
      })
      .catch((e) => {
        if (active) {
          fail(e.message)
          set(undefined)
        }
      })
      .finally(() => {
        if (active) wait(false)
      })
    return () => {
      active = false
    }
  }, [project, id, token, target, stamp, f])
  function refresh(change: Partial<Filter>) {
    if (busy || exporting) return
    filter({ ...f, page: 1, ...change })
  }
  async function save() {
    if (!r || !confirmed || busy || exporting) return
    working(true)
    fail('')
    try {
      await downloadQa(project, 'traceMovesFile', id, false, {
        ...selection,
        target,
        stamp,
        comparison: r.comparison,
      })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      working(false)
      consent(false)
    }
  }
  return (
    <Overlay
      title={
        <>
          <ArrowRightLeft size={19} />
          两轮逐笔对照
        </>
      }
      size="qm-window"
      onClose={close}
      footer={
        <>
          {r && can('internal') && (
            <>
              <label>
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => consent(e.target.checked)}
                  disabled={exporting || busy}
                />
                仅在本项目内部使用，导出含未变项
              </label>
              <button className="secondary" disabled={busy || exporting || !confirmed} onClick={save}>
                <Download size={14} />
                导出全部 {r.paired} 项
              </button>
            </>
          )}
          <button className="primary" onClick={close}>
            返回取数追溯
          </button>
        </>
      }
    >
      <section className="qm-pane">
        <div className="qm-id">
          <b>
            {rule} · {target}
          </b>
          {names.map((n, i) => (
            <span key={n}>
              {n} <b>{code(values[i])}</b>
            </span>
          ))}
          <small>{demo ? '合成演练' : '项目内部'}</small>
        </div>
        {error && (
          <div className="form-error" role="alert">
            {error}{' '}
            <button className="link" onClick={() => refresh({})}>
              重新核实
            </button>
          </div>
        )}
        {r && (
          <>
            <div className="qm-blocks">
              <Totals r={r} />
              <Questions
                key={r.comparison}
                report={r}
                input={input}
                disabled={busy || exporting}
                focus={(filter) => {
                  write('')
                  refresh({ ...base, filter })
                }}
              />
            </div>
            <div className="qm-actions">
              <b>
                {r.paired} 项中 {r.changed} 项有变化
              </b>
              <select
                aria-label="按变动筛选"
                disabled={busy || exporting}
                value={f.filter}
                onChange={(e) => refresh({ filter: e.target.value })}
              >
                <option>有变化</option>
                <option>全部</option>
                {Object.entries(r.counts).map(([n, c]) => (
                  <option key={n} value={n}>
                    {n} · {c}
                  </option>
                ))}
              </select>
              <select
                aria-label="按来源筛选"
                disabled={busy || exporting}
                value={f.ref}
                onChange={(e) => refresh({ ref: Number(e.target.value) })}
              >
                <option value={0}>全部组成项</option>
                {r.refs.map((t) => (
                  <option key={t.ref} value={t.ref}>
                    {t.alias} · 组成行 {t.ref}
                  </option>
                ))}
              </select>
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  refresh({ query: search })
                }}
              >
                <input
                  aria-label="匹配键片段"
                  placeholder="查借据号或其他键值"
                  maxLength={120}
                  value={search}
                  onChange={(e) => write(e.target.value)}
                />
                <button type="submit" aria-label="查找匹配键" disabled={busy || exporting}>
                  <Search size={15} />
                </button>
              </form>
              <button
                className="link"
                disabled={busy || exporting}
                onClick={() => {
                  write('')
                  refresh({ ...base, filter: '全部' })
                }}
              >
                显示全部
              </button>
            </div>
          </>
        )}
        {busy ? (
          <div className="qm-loading">
            <Spinner />
            正在按完整键核对两轮明细和贡献…
          </div>
        ) : (
          r && (
            <>
              {r.total ? (
                <Grid key={JSON.stringify(f)} report={r} />
              ) : (
                <p className="qm-empty">
                  {r.changed || f.query || f.ref || f.filter !== '有变化'
                    ? '当前筛选没有匹配记录。'
                    : '逐笔核对未发现变化，可切换到全部查看。'}
                </p>
              )}
              <div className="qm-flex qm-page">
                <span>
                  筛选结果 {r.total} 项{f.query ? ' · 查询「' + f.query + '」' : ''}
                </span>
                <button
                  aria-label="上一页贡献"
                  onClick={() => refresh({ page: r.page - 1 })}
                  disabled={exporting || r.page === 1}
                >
                  <ChevronLeft size={16} />
                </button>
                {r.page} / {pages}
                <button
                  aria-label="下一页贡献"
                  onClick={() => refresh({ page: r.page + 1 })}
                  disabled={exporting || r.page >= pages}
                >
                  <ChevronRight size={16} />
                </button>
              </div>
            </>
          )
        )}
        <small>
          点击匹配键可看原件位置。差额按目标单位计算，筛选不改变整笔合计。仅一轮出现表示本笔组成发生增减，是否新增、漏报或调整需另核凭据。
        </small>
      </section>
    </Overlay>
  )
}

export function QualityMoves(props: Props) {
  const [open, show] = useState(false)
  if (props.reason) return <small>{props.reason}</small>
  return (
    <>
      <button className="link qm-go" onClick={() => show(true)}>
        <ArrowRightLeft size={14} />
        逐笔对照
      </button>
      {open && createPortal(<Window input={props} close={() => show(false)} />, document.body)}
    </>
  )
}
