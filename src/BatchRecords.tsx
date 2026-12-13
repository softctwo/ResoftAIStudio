import ExtractTrace from './ExtractTrace'
import { conditional } from './trigger-fields'
import GridOrigin from './GridOrigin'
import GridBreakdown from './GridBreakdown'
import { useEffect, useRef, useState } from 'react'
import {
  ArrowDownWideNarrow,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  ClipboardCheck,
  FileSearch,
  FileSpreadsheet,
  Filter,
  Info,
  Layers3,
  Lightbulb,
  Link2,
  PanelRightOpen,
  Search,
  Sparkles,
  X,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import {
  amount,
  batchApi,
  count,
  keyLabel,
  label,
  sides,
  type Batch,
  type BatchesProps,
  type Evidence,
  type ResultRow,
} from './batch'

export type View = 'wire' | 'results' | 'rollups' | 'checks' | 'changes' | 'accept'
export type Focus = { view: View; filter?: string; group?: string }
type Props = { run: Batch; focus: Focus; move: (v: Focus) => void } & Pick<
  BatchesProps,
  'project' | 'edit' | 'investigate' | 'actor'
>
type Page = { items: ResultRow[]; total: number }
type Analysis = {
  mode: string
  notice: string
  offset: number
  groups: { k: string; group: string[]; count: number }[]
  options: { reason: string; count: number; tip: string; view: View; filter: string }[]
  knowledge: { id: string; version: number; title: string; hits: string[]; solution: string; kind: string }[]
}

const warning = (s: string) =>
  [
    '新增',
    '复发',
    '金额无效',
    '币种不符',
    '报文字段无效',
    '主键重复',
    '主键缺失',
    '本次缺失',
    '基准缺失',
    '分组缺失',
    '已移除',
    '规则未通过',
    '条件待核',
  ].includes(s)
export function Badge({ text }: { text: string }) {
  if (!text) return <span className="bc-muted">—</span>
  const tone = warning(text)
    ? 'warn'
    : ['未再检出', '已签收', '已关闭', '一致', '通过'].includes(text)
      ? 'ok'
      : ['持续', '首检', '容差内', '已停止'].includes(text)
        ? 'muted'
        : ['疑似单位偏差', '符号相反', '执行失败'].includes(text)
          ? 'hot'
          : 'blue'
  return <span className={'bc-badge ' + tone}>{text}</span>
}
const rowId = (r: ResultRow) => JSON.stringify([r.k, r.line, r.rule])
function EvidencePanel({
  investigate,
  actor,
  project,
  run,
  focus,
  row,
  move,
  close,
  edit,
}: { row: ResultRow; close: () => void } & Props) {
  const [data, load] = useState<Evidence>()
  const [error, fail] = useState('')
  const [page, jump] = useState(1)
  const cfg = run.config
  const rollup = focus.view === 'rollups' && run.mode === 'detail'
  const group = rollup || run.mode === 'total'
  const labelNames = (group ? cfg.groups : cfg.keys).map((p) => p.left)
  const reason = row.rule ? '规则 · ' + row.rule : rollup ? '汇总不平' : row.reason
  const link = run.links.find(
    (l) =>
      l.reason === reason || (row.reason === '规则未通过' && l.reason === '规则 · ' + data?.checks[0]?.rule),
  )
  const pages = Math.ceil(Math.max(row.lc, row.rc, row.failures) / 4)
  useEffect(() => {
    let active = true
    load(undefined)
    fail('')
    batchApi<Evidence>(project, 'evidence', { id: run.id, k: row.k, view: focus.view, size: 4, page })
      .then((d) => {
        if (active) load(d)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project, run.id, row.k, focus.view, page])
  return (
    <section className="bc-evidence">
      <div className="bc-ev-title">
        <h3>
          <FileSearch size={16} />
          核对证据
        </h3>
        <button className="icon-btn" aria-label="收起证据" onClick={close}>
          <X size={16} />
        </button>
      </div>
      <div className="bc-ev-body">
        <div className="bc-key">
          <b>{keyLabel(row.key)}</b>
          <Badge text={row.reason} />
        </div>
        <small>
          {labelNames.join(' / ') || '全部记录'}
          {!group && row.group.length ? '　·　' + keyLabel(row.group) : ''}
        </small>
        {cfg.grid && <GridOrigin key={run.id + row.k} project={project} id={run.id} row={row} />}
        {cfg.value.left && (
          <dl className="bc-figures">
            <div>
              <dt>本次金额</dt>
              <dd>{amount(row.lv)}</dd>
            </div>
            <div>
              <dt>基准金额</dt>
              <dd>{amount(row.rv)}</dd>
            </div>
            <div>
              <dt>差额（元）</dt>
              <dd className={row.delta && row.delta !== '0' ? 'bc-delta' : ''}>{amount(row.delta)}</dd>
            </div>
          </dl>
        )}
        {cfg.grid && row.lv !== null && row.rv !== null && (
          <GridBreakdown {...{ actor, investigate, project, run, row }} />
        )}
        {rollup && (
          <button className="link" onClick={() => move({ view: 'results', group: row.k, filter: '' })}>
            <Layers3 size={14} />
            下钻本组明细
            <ArrowRight size={13} />
          </button>
        )}
        {error && <div className="bw-error">{error}</div>}
        {!data && !error && <Spinner />}
        {data && (
          <>
            <h4>
              <Lightbulb size={15} />
              排查建议
            </h4>
            <div className="bc-hint">
              {!!row.tags.length && <b>{row.tags.join(' · ')}</b>}
              <p>{data.suggestion}</p>
              {data.prior && (
                <small>
                  上版 · {data.prior.reason}　差额 {amount(data.prior.delta)} 元
                </small>
              )}
            </div>
            {investigate && (row.flag === 1 || row.reason === '已移除') && (
              <button
                className="secondary"
                onClick={() => investigate({ run: run.id, k: row.k, view: rollup ? 'rollups' : 'results' })}
              >
                <FileSearch size={15} />
                调查这笔差异
              </button>
            )}
            {link && (row.flag === 1 || row.reason === '已移除') && (
              <button className="bc-ticket-link" onClick={() => edit(link.ticket)}>
                <Link2 size={15} />
                <div>
                  <b>{link.reason}</b>
                  <small>
                    {link.ticket.owner} · {link.ticket.status} · 本版 {count(link.count)} 项
                  </small>
                </div>
                <ArrowUpRight size={15} />
              </button>
            )}
            {!!row.failures && (
              <>
                <h4>
                  <CircleAlert size={15} />
                  规则异常 · {row.failures}
                </h4>
                {(row.rule
                  ? [{ line: row.line, rule: row.rule, actual: row.actual, expected: row.expected }]
                  : data.checks
                ).map((c, i) => (
                  <div className="bc-qa" key={i}>
                    <b>
                      {c.rule} · 第 {c.line} 行
                    </b>
                    <p>{cfg.rules.find((r) => r.id === c.rule)?.message}</p>
                    <small>
                      实际 {c.actual || '∅'}　预期 {c.expected}
                    </small>
                  </div>
                ))}
              </>
            )}
            <h4>
              <FileSpreadsheet size={15} />
              来源记录
            </h4>
            {sides.map((side) => {
              const n = side === 'left' ? row.lc : row.rc
              return (
                <div className="bc-source" key={side}>
                  <b>
                    {label(side)} · {run.docs[side].name}
                  </b>
                  <small>
                    {cfg[side].sheet || run.docs[side].encoding.toUpperCase()}　
                    {cfg.value[side] ? cfg.value[side] + '（' + cfg.units[side] + '）' : '非金额核对'} ·{' '}
                    {count(n)} {cfg.grid ? '格' : run.summary.wire?.xml?.[side] ? '笔' : '行'}
                  </small>
                  {data.sources[side].map((r) => (
                    <div key={r.line} className="bc-raw">
                      <div>
                        <small>
                          {cfg.grid
                            ? row[side === 'left' ? 'leftAddr' : 'rightAddr']
                            : '第 ' + r.line + (run.summary.wire?.xml?.[side] ? ' 笔' : ' 行')}
                        </small>
                        {cfg.value[side] && <b>{r.raw || '∅'}</b>}
                      </div>
                      {!cfg.grid &&
                        !cfg.wire &&
                        cfg[side].header === 1 &&
                        cfg[side].delimiter === ',' &&
                        (run.docs[side].mergeId || run.docs[side].extractId) && (
                          <ExtractTrace
                            key={r.line}
                            {...{ project, doc: run.docs[side], line: r.line, field: cfg.value[side] }}
                          />
                        )}
                      {group && cfg.mode === 'detail' && <small>{keyLabel(r.key)}</small>}
                      {!group && r.group.length > 0 && <small>{keyLabel(r.group)}</small>}
                      {r.fields.map((v, i) => (
                        <small key={i}>
                          {cfg.fields[i]?.[side]}　{v || '∅'}
                        </small>
                      ))}
                    </div>
                  ))}
                </div>
              )
            })}
            {pages > 1 && <Pager page={page} pages={pages} go={jump} />}
          </>
        )}
      </div>
    </section>
  )
}
export function Pager({ page, pages, go }: { page: number; pages: number; go: (n: number) => void }) {
  const [value, set] = useState(String(page))
  useEffect(() => set(String(page)), [page])
  function submit() {
    const v = Number(value)
    if (Number.isInteger(v) && v >= 1 && v <= pages) go(v)
    else set(String(page))
  }
  return (
    <div className="bc-pager">
      <button className="icon-btn" disabled={page === 1} onClick={() => go(page - 1)} aria-label="上一页">
        <ChevronLeft size={15} />
      </button>
      <input
        aria-label="跳至页码"
        inputMode="numeric"
        style={{ width: Math.max(value.length + 2, 4) + 'ch' }}
        value={value}
        onChange={(e) => set(e.target.value)}
        onBlur={submit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') submit()
        }}
      />{' '}
      / {count(pages)}
      <button className="icon-btn" disabled={page >= pages} onClick={() => go(page + 1)} aria-label="下一页">
        <ChevronRight size={15} />
      </button>
    </div>
  )
}
export function BatchRecords(props: Props) {
  const { project, run, focus, move } = props
  const { summary: s, config: cfg } = run
  const view = focus.view
  const checks = view === 'checks',
    change = view === 'changes',
    groups = view === 'rollups'
  const [q, search] = useState('')
  const [order, sort] = useState(false)
  const [page, go] = useState(1)
  const [size, limit] = useState(50)
  const [data, load] = useState<Page>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [selected, pick] = useState<ResultRow>()
  const [show, toggle] = useState(true)
  const scroll = useRef<HTMLDivElement>(null)
  const reasonCounts = checks ? s.ruleCounts : change ? s.changes : groups ? s.groups : s.reasons
  const filter = focus.filter ?? (change || checks || !(groups ? s.groupDiff : s.diff) ? '' : 'diff')
  const target = run.matrix
    ? '指标 · 本次 / 基准原格'
    : groups || run.mode === 'total'
      ? '汇总维度'
      : '业务主键'
  const noChanges = change && !run.parent
  const totalPages = Math.max(1, Math.ceil((data?.total || 0) / size))
  useEffect(() => {
    let active = true
    fail('')
    wait(true)
    const timer = window.setTimeout(
      () => {
        batchApi<Page>(project, 'records', {
          id: run.id,
          view,
          filter,
          q,
          page,
          size,
          order: order ? 'key' : '',
          group: focus.group,
        })
          .then((result) => {
            if (!active) return
            load(result)
            pick(result.items[0])
            if (scroll.current) scroll.current.scrollTop = 0
          })
          .catch((e) => {
            if (active) fail(e.message)
          })
          .finally(() => {
            if (active) wait(false)
          })
      },
      q ? 230 : 0,
    )
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [project, run.id, view, filter, q, page, size, order, focus.group])
  function apply(v: string) {
    go(1)
    move({ ...focus, filter: v })
  }
  function select(i: number) {
    const item = data?.items[i]
    if (!item) return
    pick(item)
    toggle(true)
    const row = scroll.current?.querySelectorAll('tbody tr')[i] as HTMLElement
    if (row && scroll.current) {
      if (row.offsetTop < scroll.current.scrollTop + 38) scroll.current.scrollTop = row.offsetTop - 38
      else if (row.offsetTop + row.offsetHeight > scroll.current.scrollTop + scroll.current.clientHeight)
        scroll.current.scrollTop = row.offsetTop + row.offsetHeight - scroll.current.clientHeight
    }
  }
  if (noChanges)
    return (
      <div className="bc-empty-cell">
        <Layers3 size={25} />
        还没有复测版本。导入修复后的本次材料，即可查看前后变化。
      </div>
    )
  return (
    <div className="bc-data">
      {checks && (
        <div className="bc-rules-summary">
          {cfg.rules.length ? (
            cfg.rules.map((r) => (
              <button
                className={filter === r.id ? 'active' : ''}
                key={r.id}
                onClick={() => apply(filter === r.id ? '' : r.id)}
              >
                <span>
                  {r.id} · {r.field}
                </span>
                <Badge
                  text={
                    s.ruleCounts[r.id]
                      ? s.ruleCounts[r.id] + ' 次'
                      : conditional(r.check) &&
                          !s.conditions?.some((v) => v.id === r.id && v.triggered && !v.unknown && !v.holds)
                        ? '条件待核'
                        : '通过'
                  }
                />
                <small>{r.message}</small>
              </button>
            ))
          ) : (
            <small>本批次仅执行金额、主键和维度等内置检查，未配置附加规则。</small>
          )}
        </div>
      )}
      {change && (
        <div className="bc-change-row">
          {[
            '未再检出',
            '持续',
            '有变化',
            '新增',
            '复发',
            '已移除',
            ...(s.changes['条件待核'] ? ['条件待核'] : []),
          ].map((key) => (
            <button
              key={key}
              onClick={() => apply(filter === key ? '' : key)}
              className={filter === key ? 'active' : ''}
            >
              {key}
              <b>{count(reasonCounts[key])}</b>
            </button>
          ))}
        </div>
      )}
      <div className="bc-filters">
        <label className="bc-search">
          <Search size={15} />
          <input
            aria-label="搜索业务键或维度"
            placeholder={run.matrix ? '搜索指标名称、编码或原格' : '搜索业务键或维度'}
            maxLength={160}
            value={q}
            onChange={(e) => {
              search(e.target.value)
              go(1)
            }}
          />
          {q && (
            <button
              aria-label="清空搜索"
              onClick={() => {
                search('')
                go(1)
              }}
            >
              <X size={14} />
            </button>
          )}
        </label>
        <label className="bc-select">
          <Filter size={14} />
          <select value={filter} aria-label="筛选核对结果" onChange={(e) => apply(e.target.value)}>
            <option value="">{checks ? '全部违规记录' : change ? '全部复测变化' : '全部结果'}</option>
            {!checks && !change && (
              <>
                <option value="diff">仅看差异</option>
                <option value="ok">仅看匹配</option>
              </>
            )}
            {Object.entries(reasonCounts).map(([key, n]) => (
              <option value={key} key={key}>
                {key} · {count(n)}
              </option>
            ))}
            {filter && !Object.hasOwn(reasonCounts, filter) && filter !== 'diff' && filter !== 'ok' && (
              <option value={filter}>{filter} · 0</option>
            )}
          </select>
        </label>
        {focus.group && (
          <button className="bc-filter-chip" onClick={() => move({ view: 'results', filter: '' })}>
            {keyLabel(JSON.parse(focus.group))}
            <X size={14} />
          </button>
        )}
        <span className="bc-count">{busy ? <Spinner /> : '共 ' + count(data?.total) + ' 项'}</span>
        <div className="bc-tools">
          {!checks && (
            <button
              title="切换排序"
              onClick={() => {
                sort(!order)
                go(1)
              }}
            >
              <ArrowDownWideNarrow size={16} />
              {order ? target : '差额绝对值'}
            </button>
          )}
          <button title={show ? '隐藏证据' : '显示证据'} onClick={() => toggle(!show)} aria-pressed={show}>
            <PanelRightOpen size={16} />
            证据
          </button>
        </div>
      </div>
      {error ? (
        <div className="bw-error">{error}</div>
      ) : (
        <div className={'bc-work' + (show && selected ? ' split' : '')}>
          <div className="bc-results">
            <div
              className="bc-grid"
              ref={scroll}
              tabIndex={0}
              role="region"
              aria-label="核对结果，使用上下箭头切换记录"
              onKeyDown={(e) => {
                if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                  e.preventDefault()
                  select(
                    (selected && data ? data.items.indexOf(selected) : -1) + (e.key === 'ArrowDown' ? 1 : -1),
                  )
                }
              }}
            >
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <th>{target}</th>
                    {checks ? (
                      <>
                        <th>规则</th>
                        <th>行号</th>
                        <th>实际</th>
                        <th>预期</th>
                      </>
                    ) : (
                      <>
                        {groups && <th>本次 / 基准笔数</th>}
                        {cfg.value.left ? (
                          <>
                            <th className="num">本次（元）</th>
                            <th className="num">基准（元）</th>
                            <th className="num">差额（元）</th>
                          </>
                        ) : (
                          <>
                            <th>{s.wire?.xml?.left ? '本次序号' : '本次行'}</th>
                            <th>{s.wire?.xml?.right ? '基准序号' : '基准行'}</th>
                            <th>异常字段或说明</th>
                          </>
                        )}
                        {change && <th>上版结论</th>}
                        <th>本版结论</th>
                        {!groups && run.parent && <th>变化</th>}
                      </>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {data?.items.map((r, i) => (
                    <tr key={rowId(r)} aria-selected={show && selected === r} onClick={() => select(i)}>
                      <td>{(page - 1) * size + i + 1}</td>
                      <td title={keyLabel(r.key)}>
                        <button
                          className="bc-row-key"
                          onClick={(e) => {
                            e.stopPropagation()
                            select(i)
                          }}
                        >
                          {run.matrix ? (
                            <>
                              <span className="bc-grid-cell">
                                {r.key[2]} / {r.key[3]}　{r.leftTitle || r.rightTitle || '无标题'}
                              </span>
                              <small className="bc-grid-row">
                                {r.leftAddr || '缺失'} → {r.rightAddr || '缺失'}
                              </small>
                            </>
                          ) : (
                            keyLabel(r.key)
                          )}
                        </button>
                      </td>
                      {checks ? (
                        <>
                          <td>{r.rule}</td>
                          <td>{r.line}</td>
                          <td title={r.actual}>{r.actual || '∅'}</td>
                          <td title={r.expected}>{r.expected}</td>
                        </>
                      ) : (
                        <>
                          {groups && (
                            <td>
                              {count(r.lc)} / {count(r.rc)}
                            </td>
                          )}
                          {cfg.value.left ? (
                            <>
                              <td className="num">{amount(r.lv)}</td>
                              <td className="num">{amount(r.rv)}</td>
                              <td className={'num ' + (r.delta && r.delta !== '0' ? 'bc-delta' : '')}>
                                {amount(r.delta)}
                              </td>
                            </>
                          ) : (
                            <>
                              <td>{r.ll || '—'}</td>
                              <td>{r.rl || '—'}</td>
                              <td title={r.tags.join('、')}>{r.tags.join('、') || '—'}</td>
                            </>
                          )}
                          {change && <td>{r.prior || '—'}</td>}
                          <td>
                            <Badge text={r.reason} />
                          </td>
                          {!groups && run.parent && (
                            <td>
                              <Badge text={r.change} />
                            </td>
                          )}
                        </>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
              {!busy && !data?.items.length && (
                <div className="bc-empty-cell">
                  <ClipboardCheck size={26} />
                  {checks ? '未检出符合条件的规则异常' : '当前筛选下没有记录'}
                </div>
              )}
            </div>
            <div className="bc-grid-footer">
              <label>
                每页{' '}
                <select
                  aria-label="每页条数"
                  value={size}
                  onChange={(e) => {
                    limit(Number(e.target.value))
                    go(1)
                  }}
                >
                  {[25, 50, 100, 200].map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>{' '}
                条
              </label>
              <Pager page={page} pages={totalPages} go={go} />
            </div>
          </div>
          {show && selected && (
            <EvidencePanel key={rowId(selected)} {...props} row={selected} close={() => toggle(false)} />
          )}
        </div>
      )}
    </div>
  )
}

export function Analyze({
  project,
  run,
  model,
  close,
  navigate,
}: {
  project: string
  run: Batch
  model: boolean
  close: () => void
  navigate: (v: Focus) => void
}) {
  const [data, set] = useState<Analysis>()
  const [error, fail] = useState('')
  useEffect(() => {
    let active = true
    batchApi<Analysis>(project, 'analyze', { id: run.id, model })
      .then((v) => {
        if (active) set(v)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project, run.id, model])
  return (
    <Overlay
      title={
        <>
          <Sparkles size={18} />
          智能研判
        </>
      }
      onClose={close}
      size="wide"
    >
      {error ? (
        <div className="bw-error">{error}</div>
      ) : !data ? (
        <div className="bc-empty-cell">
          <Spinner />
          正在统计异常分布与排查顺序…
        </div>
      ) : (
        <div className="bc-advisor">
          <small>
            {data.mode}　{data.notice}模型仅接收内置风险类型和汇总数量。建议需人工确认。
          </small>
          {data.offset > 0 && (
            <div className="bw-note">
              <Info size={16} />
              {data.offset} 组净额为零，仍有明细金额差异，请查阅抵销情况。
            </div>
          )}
          <h3>建议排查顺序</h3>
          {data.options.length === 0 && (
            <button className="link" onClick={() => navigate({ view: 'accept' })}>
              本版未检出异常，查看验收清单 <ArrowRight size={15} />
            </button>
          )}
          {data.options.map((o, i) => (
            <button
              className="bc-advice-item"
              key={o.reason}
              onClick={() => navigate({ view: o.view, filter: o.filter })}
            >
              <span>{i + 1}</span>
              <div>
                <b>
                  {o.reason} · {count(o.count)} 项
                </b>
                <small>{o.tip}</small>
              </div>
              <ChevronRight size={16} />
            </button>
          ))}
          {data.groups.length > 0 && (
            <>
              <h3>差异集中的分组</h3>
              {data.groups.map((g) => (
                <button
                  key={g.k}
                  className="bc-hotspot"
                  onClick={() => navigate({ view: 'results', group: g.k, filter: 'diff' })}
                >
                  <span>{keyLabel(g.group)}</span>
                  <div>
                    <i style={{ width: (100 * g.count) / data.groups[0].count + '%' }} />
                  </div>
                  <b>{count(g.count)}</b>
                  <ChevronRight size={15} />
                </button>
              ))}
            </>
          )}
          {data.knowledge.length > 0 && (
            <>
              <h3>
                <BookOpen size={16} /> 相关公司经验
              </h3>
              {data.knowledge.map((k) => (
                <details key={k.id}>
                  <summary>
                    {k.title} · V{k.version}
                  </summary>
                  <small>
                    {k.kind} · 匹配 {k.hits.join('、')}
                  </small>
                  <p>{k.solution}</p>
                </details>
              ))}
            </>
          )}
        </div>
      )}
    </Overlay>
  )
}
