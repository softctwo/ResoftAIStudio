import { InputSource } from './Intake'
import { useAccess } from './Access'
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  ArrowRight,
  Check,
  CircleCheck,
  Download,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Clock3,
  Filter,
  Search,
  Table2,
  RotateCw,
  ShieldAlert,
  Sparkles,
} from 'lucide-react'
import { agents, api, download, formatTime, getTask, type Details, type Kind, type Task } from './domain'
import { Icon, Overlay, Spinner, Status } from './common'
import { DataGrid, parseRows, toCSV } from './DataGrid'
import './result.css'

const nextStep: Partial<Record<Kind, Kind>> = {
  policy: 'metadata',
  metadata: 'etl',
  etl: 'test',
  test: 'compliance',
  compare: 'detail',
  detail: 'cause',
  cause: 'delivery',
  compliance: 'cross',
  cross: 'delivery',
}
export function Result({
  selected,
  tasks,
  close,
  refresh,
  select,
  reuse,
  createCase,
  trace,
}: {
  selected: string
  tasks: Task[]
  close: () => void
  refresh: () => Promise<void>
  select: (id: string) => void
  reuse: (d: Details, k: Kind) => void
  trace: (id: string) => void
  createCase?: (task: Details, evidence: string) => void
}) {
  const access = useAccess()
  const [tab, setTab] = useState('执行结果')
  const [detail, setDetail] = useState<Details>()
  const [error, setError] = useState('')
  const [confirming, setConfirming] = useState(false)
  const [preview, setPreview] = useState<{ version: string; html: string }>()
  const [busy, setBusy] = useState(false)
  const task = tasks.find((t) => t.id === selected)
  const status = task?.status
  useEffect(() => {
    let active = true
    if (!task || status === 'running') return
    getTask(task)
      .then((d) => {
        if (active) setDetail(d)
      })
      .catch((e) => {
        if (active) setError(e.message)
      })
    return () => {
      active = false
    }
  }, [selected, status, task?.project])
  async function approve() {
    if (!task || !detail) return
    setError('')
    setBusy(true)
    const ssh = task.kind === 'ssh'
    try {
      await api(ssh ? 'confirm' : 'review', {
        id: task.id,
        project: task.project,
        previewId: detail.result.previewId,
      })
      setConfirming(false)
      await refresh()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const batch = task ? tasks.filter((t) => t.batch === task.batch).reverse() : []
  const r = detail?.result as ExtendedResult | undefined
  const [target, setTarget] = useState(0)
  const table = r?.tables?.[target]
  const [sectionIndex, setSectionIndex] = useState(-1)
  const sections = r?.sections
  const section = sections?.[sectionIndex]
  const record =
    createCase && detail
      ? (text: string) =>
          createCase(detail, text.length > 4000 ? text.slice(0, 3980) + '…（证据过长，已截取）' : text)
      : undefined
  const snapshot = useMemo(() => mappingSnapshot(detail?.payload.mapping), [detail?.payload.mapping])
  const checks = r?.verification
  const k = task?.kind
  const next = !detail?.payload.extractId && !detail?.payload.qualityId && k && nextStep[k]
  async function showPreview() {
    if (!task) return
    setError('')
    try {
      setPreview(
        await api<{ version: string; html: string }>('preview?project=' + encodeURIComponent(task.project)),
      )
    } catch (err) {
      setError((err as Error).message)
    }
  }
  const waiting = task?.status === 'waiting'
  const active = task?.status === 'running'
  return (
    <Overlay
      title={
        task ? (
          <>
            <Icon kind={task.kind} />
            {task.agent}
            <Status value={task.status} />
          </>
        ) : (
          '任务详情'
        )
      }
      onClose={close}
      size="results result-studio"
      footer={
        <>
          {error && <span className="form-error">{error}</span>}
          {detail && !active && (
            <>
              {record && (
                <button
                  className="secondary res-create"
                  onClick={() => record(detail.summary || detail.title)}
                >
                  <CircleAlert size={15} />
                  登记问题
                </button>
              )}
              <button className="secondary" onClick={() => reuse(detail, detail.kind)}>
                <RotateCw size={15} />
                {detail.payload.qualityId
                  ? '打开单表测试'
                  : detail.payload.extractId
                    ? '打开联调记录'
                    : '复用参数'}
              </button>
              {next && status !== 'failed' && (
                <button
                  className="secondary"
                  onClick={() => {
                    const sibling = batch.find((b) => b.kind === next)
                    if (sibling) select(sibling.id)
                    else reuse(detail, next)
                  }}
                >
                  {agents[next][0]}
                  <ArrowRight size={15} />
                </button>
              )}
              {access.can('accept') && waiting && k !== 'ssh' && (
                <button className="primary" disabled={busy} onClick={approve}>
                  <Check size={17} />
                  标记已复核
                </button>
              )}
              {access.can('confirm') && waiting && k === 'ssh' && r?.canConfirm && (
                <button className="primary" disabled={busy} onClick={() => setConfirming(true)}>
                  核对发布信息
                </button>
              )}
              {!waiting && r?.filename && (
                <button
                  className="primary"
                  onClick={() => download(detail, r.docxBase64 ? 'word' : 'output')}
                >
                  <Download size={16} />
                  下载成果
                </button>
              )}
            </>
          )}
        </>
      }
    >
      {batch.length > 1 && (
        <div className="flow res-batch" aria-label="同批次任务">
          {batch.map((b, i) => (
            <div key={b.id}>
              <button className={b.id === selected ? 'selected' : ''} onClick={() => select(b.id)}>
                <span className={'res-state ' + b.status} />
                {i + 1}. {b.agent}
              </button>
            </div>
          ))}
        </div>
      )}
      {task && (
        <>
          <h2 className="res-title">{task.title}</h2>
          <p className="res-meta">
            <Clock3 size={13} />
            {formatTime(task.created)}　{task.model}　
            {task.reviewed > 0 ? (k === 'ssh' ? '已确认发布' : '已人工复核') : ''}
          </p>
        </>
      )}
      {active || !detail || !r ? (
        <div className="loading">
          {!error && <Spinner />}
          {active ? '智能体正在执行，关闭窗口后可在任务中心查看进度' : error || '正在读取任务…'}
        </div>
      ) : (
        <>
          <div className={'res-summary' + (status === 'failed' ? ' failure' : '')}>{task?.summary}</div>
          {detail?.kind === 'policy' && detail.filename && (
            <button className="link" onClick={() => trace(detail.id)}>
              追踪监管要求 →
            </button>
          )}
          {!!r.metrics?.length && (
            <div className="res-metrics">
              {r.metrics.map((m) => (
                <div key={m.label}>
                  <span>{m.label}</span>
                  <strong
                    className={
                      /待确认|差异|异常|需跟进/.test(m.label) && Number(m.value) > 0 ? 'res-warning' : ''
                    }
                  >
                    {m.value}
                  </strong>
                </div>
              ))}
            </div>
          )}
          {k === 'deploy' && status === 'done' && (
            <div className="preview">
              {preview ? (
                <>
                  <div className="section-title">
                    <h3>当前沙箱版本　{preview.version}</h3>
                    <button className="link" onClick={() => setPreview(undefined)}>
                      收起预览
                    </button>
                  </div>
                  <iframe sandbox="allow-scripts" title="G01 核对应用" srcDoc={preview.html} />
                </>
              ) : (
                <button className="link" onClick={showPreview}>
                  打开已部署的沙箱应用 <ArrowRight size={16} />
                </button>
              )}
            </div>
          )}
          {r.advice && (
            <details className="res-ai">
              <summary>
                <Sparkles size={15} />
                AI 复核建议
                <ChevronDown size={15} />
              </summary>
              <p>
                {task?.summary && r.advice.startsWith(task.summary)
                  ? r.advice.slice(task.summary.length).trim() || r.advice
                  : r.advice}
              </p>
            </details>
          )}
          {r.modelError && <p className="sub">{r.modelError}</p>}
          <div className="tabs res-tabs">
            {['执行结果', ...(checks?.length ? ['字段验证'] : []), '成果文件', '执行记录', '输入参数'].map(
              (a) => (
                <button
                  key={a}
                  aria-pressed={tab === a}
                  className={a === tab ? 'selected' : ''}
                  onClick={() => setTab(a)}
                >
                  {a}
                  {a === '字段验证' && <span>{checks?.length}</span>}
                </button>
              ),
            )}
          </div>
          {table && ((tab === '执行结果' && !section) || tab === '成果文件') && (
            <label className="res-target">
              <Table2 size={16} />
              目标表
              <select value={target} onChange={(e) => setTarget(Number(e.target.value))}>
                {r.tables?.map((t, i) => (
                  <option key={t.name} value={i}>
                    {t.name}　{t.issues} 条异常
                  </option>
                ))}
              </select>
              <button type="button" className="link" onClick={() => saveCSV(table.name, table.generatedData)}>
                <Download size={15} />
                本表造数 CSV
              </button>
            </label>
          )}
          {tab === '执行结果' && !!sections?.length && (
            <div className="res-sections" aria-label="分析视图">
              <button aria-pressed={!section} onClick={() => setSectionIndex(-1)}>
                主结果
              </button>
              {sections.map((item, i) => (
                <button key={i} aria-pressed={i === sectionIndex} onClick={() => setSectionIndex(i)}>
                  {item.title} <span>{item.total}</span>
                </button>
              ))}
            </div>
          )}
          {tab === '执行结果' &&
            (section ? (
              <Ledger
                key={'section' + sectionIndex}
                title={section.title}
                kind={detail.kind}
                record={record}
                columns={section.columns}
                rows={section.rows.map((row) => row.map((v) => String(v ?? '')))}
                preview={section.total > section.rows.length}
                onFiles={() => setTab('成果文件')}
              />
            ) : table || (r.columns && r.rows) ? (
              <Ledger
                key={target}
                record={record}
                title={table?.name || detail.agent}
                kind={detail.kind}
                columns={table?.columns || r.columns!}
                rows={table?.rows || r.rows!}
                preview={!!r.filename && (table?.rows || r.rows!).length >= 100}
                onFiles={() => setTab('成果文件')}
              />
            ) : (
              <p className="res-empty">未产生结果，请检查输入后复用参数重试。</p>
            ))}
          {tab === '字段验证' && checks && (
            <Ledger
              record={record}
              title="字段验证"
              kind="etl"
              columns={[
                '目标表',
                '目标字段',
                '转换规则',
                '校验',
                '验证条数',
                '异常数',
                '首条异常',
                '原因',
                '工作表',
                '映射行号',
              ]}
              rows={checks.map((v) => [
                v.targetTable,
                v.targetField,
                v.transform,
                v.failed ? '异常' : '通过',
                String(v.checked),
                String(v.failed),
                v.firstFailed ? String(v.firstFailed) : '—',
                v.reason || '—',
                v.sheet,
                String(v.rowNo),
              ])}
              extra={(i) => <CheckEvidence check={checks[i]} tables={r.tables} snapshot={snapshot} />}
            />
          )}
          {tab === '成果文件' &&
            (r.content ? (
              <>
                <div className="file-buttons res-files">
                  <button className="link" onClick={() => download(detail)}>
                    <Download size={16} />
                    {r.filename}
                  </button>
                  {r.docxBase64 && (
                    <button className="link" onClick={() => download(detail, 'word')}>
                      <Download size={16} />
                      Word 文档
                    </button>
                  )}
                  {!table && r.generatedData && (
                    <button className="link" onClick={() => download(detail, 'csv')}>
                      <Download size={16} />
                      造数明细 CSV
                    </button>
                  )}
                </div>
                <pre className={r.filename?.endsWith('.sql') ? 'res-sql' : ''}>{r.content}</pre>
              </>
            ) : (
              <p className="res-empty">任务未生成文件。</p>
            ))}
          {tab === '执行记录' && (
            <div className="timeline">
              <small>任务 ID　{detail.id}</small>
              {r.steps?.map((s, i) => (
                <div key={i}>
                  <CircleCheck size={16} />
                  {s}
                </div>
              ))}
              <div>{task?.summary}</div>
              {task?.reviewed ? (
                <div>
                  {formatTime(task.reviewed)}　{task.kind === 'ssh' ? '已确认发布' : '已人工复核'}
                </div>
              ) : null}
            </div>
          )}
          {tab === '输入参数' && <Inputs detail={detail} snapshot={snapshot} />}
          {confirming && waiting && (
            <div
              ref={(e) => {
                e?.scrollIntoView({ block: 'nearest' })
              }}
              className="danger"
            >
              <b>
                <ShieldAlert size={18} />
                确认远程发布
              </b>
              <p>
                将向 {detail.payload.target} 发送版本 {detail.payload.version} 的 JAR
                并重启服务。请再次核对目标和摘要。
              </p>
              <pre>
                {r.rows
                  ?.slice(0, 2)
                  .map((row) => row[2])
                  .join('\n')}
              </pre>
              <div className="file-buttons">
                <button className="secondary" onClick={() => setConfirming(false)}>
                  取消
                </button>
                <button disabled={busy} className="primary" onClick={approve}>
                  确认并连接服务器
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </Overlay>
  )
}

type FieldCheck = {
  sheet: string
  rowNo: number
  targetTable: string
  targetField: string
  transform: string
  checked: number
  failed: number
  firstFailed: number | null
  reason: string
}
type TableResult = {
  name: string
  columns: string[]
  rows: string[][]
  generatedData: string
  issues: number
}
type ExtendedResult = Details['result'] & {
  verification?: FieldCheck[]
  tables?: TableResult[]
  sections?: { title: string; columns: string[]; rows: string[][]; total: number }[]
}

type Snapshot = { scope: string; rows: Record<string, unknown>[] }
function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function mappingSnapshot(value?: string): Snapshot | undefined {
  if (!value?.trimStart().startsWith('{')) return
  try {
    const data: unknown = JSON.parse(value)
    if (
      object(data) &&
      Array.isArray(data.rows) &&
      data.rows.every(
        (row) =>
          object(row) &&
          typeof row.targetField === 'string' &&
          typeof row.sheet === 'string' &&
          ['string', 'number'].includes(typeof row.rowNo),
      )
    )
      return { scope: typeof data.scope === 'string' ? data.scope : '', rows: data.rows }
  } catch {
    // Preserve malformed or historic mapping payloads in their original form.
  }
}

const mappingLabels: Record<string, string> = {
  sheet: '工作表',
  rowNo: '映射行号',
  targetTable: '目标表',
  targetField: '目标字段',
  targetName: '字段名称',
  targetType: '目标类型',
  sourceTable: '来源表',
  sourceField: '来源字段',
  rule: '转换规则',
}
const inputLabels: Record<string, string> = {
  mapping: 'IT-Mapping 字段映射',
  count: '造数行数',
  dictionary: '元数据字典',
  data: '输入数据',
  east: 'EAST 明细',
  history: '历史报送数据',
  rules: '检查规则',
  keys: '明细主键',
  dimensions: '汇总维度',
  amount: '金额字段与单位',
  tolerance: '每组容差（元）',
  document: '监管发文',
  start: '开始日期',
  end: '结束日期',
  owner: '负责人',
  notes: '补充说明',
  target: '目标环境',
  version: '版本',
  action: '操作',
}

function Inputs({ detail, snapshot }: { detail: Details; snapshot?: Snapshot }) {
  const keys = Object.keys(mappingLabels)
  return (
    <div className="res-inputs">
      {detail.prompt && <div className="res-summary">{detail.prompt}</div>}
      {Object.entries(detail.payload).map(([key, value]) => {
        const label = inputLabels[key] || key
        const origin = detail.origins?.find((t) => t.field === key)
        const mapping = key === 'mapping' && snapshot
        const csv =
          ['data', 'history', 'east', 'rules', 'dictionary', 'mapping'].includes(key) &&
          !value.trimStart().startsWith('{')
        return (
          <section key={key}>
            <h3>{label}</h3>
            {origin && <InputSource origin={origin} />}
            {!value.trim() ? (
              <p>未提供</p>
            ) : mapping ? (
              <>
                {mapping.scope && <p>{mapping.scope}</p>}
                <DataGrid
                  label={label}
                  value={toCSV([
                    Object.values(mappingLabels),
                    ...mapping.rows.map((r) => keys.map((k) => String(r[k] ?? ''))),
                  ])}
                />
              </>
            ) : csv ? (
              <DataGrid label={label} value={value} />
            ) : (
              <pre>{value || '—'}</pre>
            )}
          </section>
        )
      })}
    </div>
  )
}

function Facts({ labels, values }: { labels: string[]; values: string[] }) {
  return (
    <dl className="res-facts">
      {labels.map((label, i) => (
        <div key={i}>
          <dt>{label}</dt>
          <dd>{values[i] || '（空）'}</dd>
        </div>
      ))}
    </dl>
  )
}

function CheckEvidence({
  check,
  tables,
  snapshot,
}: {
  check: FieldCheck
  tables?: TableResult[]
  snapshot?: Snapshot
}) {
  const field = snapshot?.rows.find(
    (r) => r.sheet === check.sheet && Number(r.rowNo) === check.rowNo && r.targetField === check.targetField,
  )
  const table = tables?.find((t) => t.name === check.targetTable)
  let sample: string[] | undefined
  if (table && check.firstFailed) {
    try {
      sample = parseRows(table.generatedData).rows[check.firstFailed]
    } catch {
      // Some historic results only carry the preview.
    }
  }
  return (
    <>
      {field && (
        <>
          <h4>映射来源</h4>
          <Facts
            labels={['来源表', '来源字段', '原始转换规则', '目标类型']}
            values={['sourceTable', 'sourceField', 'rule', 'targetType'].map((k) => String(field[k] ?? ''))}
          />
        </>
      )}
      {table && sample && (
        <>
          <h4>首条异常样本 · 第 {check.firstFailed} 条造数</h4>
          <Facts labels={table.columns.slice(0, -1)} values={sample} />
        </>
      )}
    </>
  )
}

function saveCSV(name: string, csv: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob(['\uFEFF', csv], { type: 'text/csv;charset=utf-8' }))
  a.download = name + '.csv'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 10000)
}

// Export as plain text when a spreadsheet might otherwise interpret user content as formulas.
function safeCell(cell: string) {
  return /^\s*[=+@-]/.test(cell) && !/^[-+]?\d+(?:\.\d+)?$/.test(cell) ? "'" + cell : cell
}

const pageSize = 12
function compare(a: string, b: string) {
  const x = Number(a.replaceAll(',', '')),
    y = Number(b.replaceAll(',', ''))
  if (a.trim() && b.trim() && Number.isFinite(x) && Number.isFinite(y)) return x - y
  return a.localeCompare(b, 'zh-CN', { numeric: true })
}

function Ledger({
  title,
  kind,
  columns,
  rows,
  preview,
  onFiles,
  extra,
  record,
}: {
  record?: (evidence: string) => void
  title: string
  kind: Kind
  columns: string[]
  rows: string[][]
  preview?: boolean
  onFiles?: () => void
  extra?: (i: number) => ReactNode
}) {
  const [query, setQuery] = useState('')
  const [issuesOnly, setIssuesOnly] = useState(false)
  const [sort, setSort] = useState({ col: -1, dir: 1 })
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState(-1)
  const scroll = useRef<HTMLDivElement>(null)
  const statusColumn = columns.reduce(
    (prev, c, i) => (['结论', '校验', '状态', '核查意见', '变化类型', '差异特征'].includes(c) ? i : prev),
    -1,
  )
  function issue(row: string[]) {
    const status = row[statusColumn] || ''
    if (columns[statusColumn] === '核查意见') return status !== '匹配'
    if ((kind === 'compare' || kind === 'cross') && columns[statusColumn] === '结论')
      return !['一致', '容差内'].includes(status)
    if (['变化类型', '差异特征'].includes(columns[statusColumn])) return true
    return (
      /^(异常|不一致|未通过|阻止|未执行|失败|待复核|待确认)/.test(status) ||
      Number(row[columns.indexOf('问题数')]) > 0
    )
  }
  function reset(index = 0) {
    setSelected(-1)
    setPage(index)
    if (scroll.current) scroll.current.scrollTop = 0
  }
  const entries = rows.map((row, i) => ({ row, i, bad: issue(row) }))
  const count = entries.filter((e) => e.bad).length
  const filter = query.trim().toLowerCase()
  const result = entries.filter(
    (e) => (!issuesOnly || e.bad) && (!filter || e.row.some((v) => v.toLowerCase().includes(filter))),
  )
  if (sort.col >= 0) result.sort((a, b) => sort.dir * compare(a.row[sort.col], b.row[sort.col]))
  const pages = Math.max(1, Math.ceil(result.length / pageSize))
  const view = result.slice(page * pageSize, (page + 1) * pageSize)
  return (
    <div className="res-ledger">
      <div className="res-tools">
        <label>
          <Search size={15} />
          <input
            type="search"
            value={query}
            aria-label="搜索明细"
            placeholder="搜索明细内容"
            onChange={(e) => {
              setQuery(e.target.value)
              reset()
            }}
          />
        </label>
        {statusColumn >= 0 && (
          <button
            className="res-filter"
            aria-pressed={issuesOnly}
            disabled={!count}
            onClick={() => {
              setIssuesOnly(!issuesOnly)
              reset()
            }}
          >
            <Filter size={14} />
            仅看问题 <span>{count}</span>
          </button>
        )}
        <button
          className="res-export"
          disabled={!result.length}
          onClick={() =>
            saveCSV(
              title + '-明细',
              toCSV(
                [columns, ...result.map((e) => e.row)].map((r) => r.map(safeCell)),
                '\r\n',
              ),
            )
          }
        >
          <Download size={15} />
          导出 CSV
        </button>
      </div>
      <div className="res-grid" ref={scroll}>
        <table aria-label={title + '明细'}>
          <thead>
            <tr>
              <th className="res-no">序号</th>
              {columns.map((c, j) => (
                <th
                  key={j}
                  aria-sort={sort.col === j ? (sort.dir === 1 ? 'ascending' : 'descending') : 'none'}
                >
                  <button
                    onClick={() => {
                      setSort({ col: j, dir: sort.col === j ? -sort.dir : 1 })
                      reset()
                    }}
                  >
                    {c}
                    {sort.col !== j ? (
                      <ArrowUpDown size={12} />
                    ) : sort.dir === 1 ? (
                      <ArrowUp size={13} />
                    ) : (
                      <ArrowDown size={13} />
                    )}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.map(({ row, i, bad }) => {
              const open = selected === i
              const toggle = () => setSelected(open ? -1 : i)
              return (
                <Fragment key={i}>
                  <tr className={'res-record' + (open ? ' is-open' : '')} onClick={toggle}>
                    <td className="res-no">
                      <button aria-label={'查看第 ' + (i + 1) + ' 条明细'} aria-expanded={open}>
                        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                        {i + 1}
                      </button>
                    </td>
                    {row.map((cell, j) => (
                      <td key={j} title={cell}>
                        {j === statusColumn && (
                          <span className={'res-badge ' + (bad ? 'issue' : 'ok')}>
                            {bad ? <CircleAlert size={13} /> : <CircleCheck size={13} />}
                            {cell}
                          </span>
                        )}
                        {j !== statusColumn && <span>{cell}</span>}
                      </td>
                    ))}
                  </tr>
                  {open && (
                    <tr className="res-drill">
                      <td colSpan={columns.length + 1}>
                        <div>
                          <h4>第 {i + 1} 条记录</h4>
                          <Facts labels={columns} values={row} />
                          {extra?.(i)}
                          {record && (
                            <button
                              className="link"
                              onClick={() =>
                                record(
                                  [
                                    title + ' · 第 ' + (i + 1) + ' 条记录',
                                    ...columns.map((c, j) => c + '　' + row[j]),
                                  ].join('\n'),
                                )
                              }
                            >
                              <CircleAlert size={15} />
                              以本条记录登记问题
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
        {!view.length && <div className="res-empty">{rows.length ? '没有符合条件的记录' : '无明细记录'}</div>}
      </div>
      <div className="res-pager">
        <span>
          共 {result.length} 条{result.length !== rows.length && ' / ' + rows.length + ' 条'}
        </span>
        {preview && (
          <button className="link" onClick={onFiles}>
            当前仅为预览，查看完整成果 <ArrowRight size={13} />
          </button>
        )}
        <div>
          <button disabled={!page} aria-label="上一页" onClick={() => reset(page - 1)}>
            <ChevronLeft size={16} />
          </button>
          {page + 1} / {pages}
          <button disabled={page + 1 === pages} aria-label="下一页" onClick={() => reset(page + 1)}>
            <ChevronRight size={16} />
          </button>
        </div>
      </div>
    </div>
  )
}
