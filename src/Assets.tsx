import { lazy, Suspense, Fragment, useEffect, useMemo, useState, type ReactNode } from 'react'
import {
  ArrowUpRight,
  ArrowRightLeft,
  BookOpen,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Database,
  DatabaseZap,
  Download,
  FileCode2,
  Files,
  FileSpreadsheet,
  FileUp,
  FileText,
  FolderOpen,
  GitCompareArrows,
  History,
  LockKeyhole,
  RefreshCw,
  RotateCcw,
  Search,
  TableProperties,
  X,
} from 'lucide-react'
import { api, download, filename, formatTime, getTask, type Ext, type State, type Task } from './domain'
import { Spinner, Status } from './common'
import type { CustomerProps } from './customer'
import { useAccess } from './Access'
import './assets.css'
const CustomerDesk = lazy(() => import('./CustomerDesk'))

const kinds = { metadata: '数据字典', policy: '监管发文', mapping: '映射工作簿' }
const tabs = ['资产目录', '客户元数据', '字段字典', '版本对比', '成果文件'] as const
type Kind = keyof typeof kinds
type Asset = { id: string; title: string; kind: Kind; task: string; version: number; created: number }
type Field = {
  asset: string
  table: string
  field: string
  name: string
  type: string
  nullable: string
  source: string
}
type Catalog = { assets: Asset[]; fields: Field[] }
type Props = {
  customerProps: CustomerProps
  focus?: { id: string; term?: string }
  state: State
  open: (taskId: string) => void
  workbook: (version: number) => void
  reuse: (taskId: string) => void
  share: (taskId: string) => void
}
type Output = { task: Task; ext: Ext; file: string; format: string }
const pageSize = 25
const matches = (q: string, ...values: string[]) =>
  !q.trim() || values.some((v) => v.toLowerCase().includes(q.trim().toLowerCase()))
const sourceField = (f: Field) => f.source.startsWith('源字段')
const versionName = (a: Asset) => kinds[a.kind] + ' · V' + a.version + ' · ' + a.title
const icons = { metadata: Database, policy: FileText, mapping: FileSpreadsheet }

function outputFiles(tasks: Task[]): Output[] {
  return tasks.flatMap((task) => {
    const exts: Ext[] = []
    if (task.filename) exts.push('output')
    if (task.generated) exts.push('csv')
    if (task.has_word) exts.push('word')
    return exts.map((ext) => {
      const file = filename(task, ext)
      return { task, ext, file, format: file.split('.').pop()?.toUpperCase() || '文件' }
    })
  })
}

function SearchBox({ hint, value, set }: { hint: string; value: string; set: (s: string) => void }) {
  return (
    <label className="pa-search">
      <Search size={15} />
      <input aria-label={hint} placeholder={hint} value={value} onChange={(e) => set(e.target.value)} />
      {value && (
        <button aria-label="清空搜索" onClick={() => set('')}>
          <X size={14} />
        </button>
      )}
    </label>
  )
}

function List<T>({
  items,
  columns,
  render,
  empty,
}: {
  items: T[]
  columns: string[]
  render: (item: T, index: number) => ReactNode
  empty: string
}) {
  const [page, setPage] = useState(0)
  const pages = Math.max(1, Math.ceil(items.length / pageSize))
  const position = Math.min(page, pages - 1)
  const offset = position * pageSize
  if (!items.length)
    return (
      <div className="pa-empty">
        <FolderOpen size={29} />
        {empty}
      </div>
    )
  return (
    <>
      <div className="pa-scroll" key={position}>
        <table>
          <thead>
            <tr>
              {columns.map((s) => (
                <th key={s}>{s}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {items.slice(offset, offset + pageSize).map((item, i) => (
              <Fragment key={offset + i}>{render(item, offset + i)}</Fragment>
            ))}
          </tbody>
        </table>
      </div>
      <div className="pa-footer">
        <span>共 {items.length.toLocaleString()} 条</span>
        {pages > 1 && (
          <>
            <button aria-label="上一页" disabled={position === 0} onClick={() => setPage(position - 1)}>
              <ChevronLeft size={15} />
            </button>
            <span>
              {position + 1} / {pages}
            </span>
            <button
              aria-label="下一页"
              disabled={position + 1 >= pages}
              onClick={() => setPage(position + 1)}
            >
              <ChevronRight size={15} />
            </button>
          </>
        )}
      </div>
    </>
  )
}

function Directory({
  assets,
  fields,
  visit,
  inspect,
  compare,
  reuse,
  share,
}: Catalog &
  Pick<Props, 'reuse' | 'share'> & {
    visit: (a: Asset) => void
    inspect: (a: Asset) => void
    compare: (a: Asset) => void
  }) {
  const [query, setQuery] = useState('')
  const [kind, setKind] = useState('')
  const counts = useMemo(() => {
    const totals = new Map<string, number>()
    for (const f of fields) totals.set(f.asset, (totals.get(f.asset) || 0) + 1)
    return totals
  }, [fields])
  const list = assets.filter((a) => (!kind || a.kind === kind) && matches(query, versionName(a)))
  return (
    <>
      <div className="pa-controls">
        <SearchBox hint="搜索资产名称、版本" value={query} set={setQuery} />
        <select aria-label="资产类型" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">全部类型</option>
          {Object.entries(kinds).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </div>
      <List
        key={query + kind}
        items={list}
        columns={['资产名称', '类型', '版本', '字段数', '归档时间', '操作']}
        empty={
          assets.length
            ? '没有符合筛选条件的资产'
            : '完成发文解读、元数据分析或保存工作簿后，可在此查看项目资产。'
        }
        render={(a) => {
          const Icon = icons[a.kind]
          const count = counts.get(a.id) || 0
          const previous = assets.some((b) => b.kind === a.kind && b.version < a.version)
          return (
            <tr>
              <td className="pa-main">
                <button className="pa-name" onClick={() => visit(a)} title={a.title}>
                  <span className={'pa-symbol pa-' + a.kind}>
                    <Icon size={18} />
                  </span>
                  <span>{a.title}</span>
                </button>
              </td>
              <td>{kinds[a.kind]}</td>
              <td>
                <span className="pa-version">V{a.version}</span>
              </td>
              <td>
                {count ? (
                  <button className="pa-link" onClick={() => inspect(a)}>
                    {count.toLocaleString()} <ArrowUpRight size={13} />
                  </button>
                ) : (
                  '—'
                )}
              </td>
              <td className="pa-time">{formatTime(a.created)}</td>
              <td>
                <div className="pa-actions">
                  {count > 0 && <button onClick={() => inspect(a)}>查看字段</button>}
                  <button onClick={() => visit(a)}>{a.task ? '来源任务' : '打开工作簿'}</button>
                  {previous && <button onClick={() => compare(a)}>版本对比</button>}
                  {a.task && (
                    <>
                      <button onClick={() => reuse(a.task)} title="复用任务材料" aria-label="复用任务材料">
                        <RotateCcw size={15} />
                      </button>
                      <button
                        onClick={() => share(a.task)}
                        title="分享为解决方案"
                        aria-label="分享为解决方案"
                      >
                        <BookOpen size={15} />
                      </button>
                    </>
                  )}
                </div>
              </td>
            </tr>
          )
        }}
      />
    </>
  )
}

function currentFields(assets: Asset[], fields: Field[]) {
  const newest = new Map<Kind, Asset>()
  for (const a of assets) if ((newest.get(a.kind)?.version || 0) < a.version) newest.set(a.kind, a)
  const ids = new Set(Array.from(newest.values(), (a) => a.id))
  return fields.filter((f) => ids.has(f.asset))
}

function Dictionary({
  assets,
  fields,
  visit,
  initial,
  term,
}: Catalog & { visit: (a: Asset) => void; initial: string; term?: string }) {
  const [query, setQuery] = useState(term || '')
  const [role, setRole] = useState('')
  const [asset, setAsset] = useState(initial)
  const [table, setTable] = useState('')
  const [detail, setDetail] = useState<Field>()
  const versions = useMemo(() => assets.filter((a) => a.kind !== 'policy'), [assets])
  const byId = useMemo(() => new Map(versions.map((a) => [a.id, a])), [versions])
  const active = useMemo(() => {
    if (asset) return fields.filter((f) => f.asset === asset)
    return currentFields(versions, fields)
  }, [asset, versions, fields])
  const tables = useMemo(
    () => Array.from(new Set(active.map((f) => f.table).filter(Boolean))).sort(),
    [active],
  )
  const items = useMemo(
    () =>
      active.filter(
        (f) =>
          (!table || table === f.table) &&
          (!role || f.source.startsWith(role)) &&
          matches(query, f.name, f.table, f.field, f.type, f.source, [f.table, f.field].join('.')),
      ),
    [active, query, table, role],
  )
  return (
    <>
      <div className="pa-controls">
        <SearchBox hint="搜索表、字段、中英文名或来源" value={query} set={setQuery} />
        <select
          aria-label="字段所属资产"
          className="pa-wide"
          value={asset}
          onChange={(e) => {
            setAsset(e.target.value)
            setTable('')
          }}
        >
          <option value="">各类资产最新版本</option>
          {versions.map((a) => (
            <option value={a.id} key={a.id}>
              {versionName(a)}
            </option>
          ))}
        </select>
        <select aria-label="数据表" value={table} onChange={(e) => setTable(e.target.value)}>
          <option value="">全部表</option>
          {tables.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <select aria-label="字段角色" value={role} onChange={(e) => setRole(e.target.value)}>
          <option value="">全部字段</option>
          <option>源字段</option>
          <option>目标字段</option>
        </select>
      </div>
      <List
        key={JSON.stringify([query, asset, table, role])}
        items={items}
        columns={['字段名', '中文名', '所属表', '类型', '可空', '字段来源', '版本']}
        empty={
          fields.length
            ? '未找到符合条件的字段'
            : '当前项目未归档字段。请先分析数据字典或保存标准映射工作簿。'
        }
        render={(f) => {
          const a = byId.get(f.asset)
          if (!a) return null
          const opened = detail === f
          return (
            <>
              <tr className={opened ? 'pa-open' : ''}>
                <td>
                  <button
                    className="pa-field"
                    aria-expanded={opened}
                    onClick={() => setDetail(opened ? undefined : f)}
                  >
                    {opened ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                    <code>{f.field}</code>
                  </button>
                </td>
                <td>{f.name || '—'}</td>
                <td>
                  <code>{f.table || '—'}</code>
                </td>
                <td>
                  <code>{f.type || '—'}</code>
                </td>
                <td>{f.nullable || '—'}</td>
                <td>
                  <span className="pa-source" title={f.source}>
                    {f.source}
                  </span>
                </td>
                <td>
                  <button className="pa-link" onClick={() => visit(a)} title={a.title}>
                    {kinds[a.kind]} V{a.version}
                    <ArrowUpRight size={13} />
                  </button>
                </td>
              </tr>
              {opened && (
                <tr className="pa-open">
                  <td colSpan={7}>
                    <div className="pa-trace">
                      <div>
                        <strong>{[f.table, f.field].filter(Boolean).join('.')}</strong>
                        <p>{f.source}</p>
                        <small>
                          {versionName(a)}　{formatTime(a.created)}
                        </small>
                      </div>
                      <button className="secondary" onClick={() => visit(a)}>
                        {a.task ? '查看来源任务' : '查看映射工作簿'}
                        <ArrowUpRight size={14} />
                      </button>
                    </div>
                  </td>
                </tr>
              )}
            </>
          )
        }}
      />
    </>
  )
}

type Change = { kind: string; key: string; property: string; before: string; after: string }
function changes(fields: Field[], before: string, after: string): Change[] {
  function index(id: string) {
    const byKey = new Map<string, Field>()
    for (const f of fields) {
      if (f.asset !== id) continue
      const key = JSON.stringify([sourceField(f) ? f.source : '目标字段', f.table, f.field])
      byKey.set(key, f)
    }
    return byKey
  }
  const left = index(before),
    right = index(after)
  const values: Change[] = []
  const attributes = { name: '中文名', type: '类型', nullable: '可空性', source: '字段来源' }
  for (const id of new Set([...left.keys(), ...right.keys()])) {
    const older = left.get(id),
      newer = right.get(id)
    const field = (older || newer)!
    const key =
      (sourceField(field) ? field.source : '目标字段') +
      ' · ' +
      [field.table, field.field].filter(Boolean).join('.')
    if (!older || !newer) {
      const info = [field.name, field.type, field.nullable && '可空 ' + field.nullable, field.source]
        .filter(Boolean)
        .join(' · ')
      values.push({
        kind: older ? '移除' : '新增',
        key,
        property: '字段',
        before: older ? info : '—',
        after: newer ? info : '—',
      })
    } else {
      for (const prop of Object.keys(attributes) as (keyof typeof attributes)[]) {
        if (older[prop] !== newer[prop])
          values.push({
            kind: '修改',
            key,
            property: attributes[prop],
            before: older[prop] || '—',
            after: newer[prop] || '—',
          })
      }
    }
  }
  return values
}

// Policy analysis accepts at most 500 non-empty fragments. Align equal lines
// first so one inserted paragraph does not mark every later clause as changed.
function policyChanges(before: string, after: string): Change[] {
  function lines(value: string) {
    const result = value
      .split(/\r\n?|\n/)
      .map((line, index) => ({ text: line.trim(), line: index + 1 }))
      .filter((r) => r.text)
    if (result.length > 500) throw new Error('单份发文最多支持 500 条非空行，请缩小比对范围。')
    return result
  }
  const old = lines(before),
    next = lines(after)
  const lcs = Array.from({ length: old.length + 1 }, () => new Uint16Array(next.length + 1))
  for (let i = old.length - 1; i >= 0; i--) {
    for (let j = next.length - 1; j >= 0; j--) {
      lcs[i][j] =
        old[i].text === next[j].text ? 1 + lcs[i + 1][j + 1] : Math.max(lcs[i + 1][j], lcs[i][j + 1])
    }
  }
  const diff: Change[] = []
  let i = 0,
    j = 0
  while (i < old.length || j < next.length) {
    if (old[i]?.text === next[j]?.text) {
      i++
      j++
      continue
    }
    let left = i,
      right = j
    while (i < old.length && j < next.length && old[i].text !== next[j].text) {
      if (lcs[i + 1][j] >= lcs[i][j + 1]) i++
      else j++
    }
    if (i === old.length) j = next.length
    if (j === next.length) i = old.length
    while (left < i || right < j) {
      const older = left < i ? old[left++] : null
      const newer = right < j ? next[right++] : null
      diff.push({
        kind: !older ? '新增' : !newer ? '移除' : '修改',
        key: [older && '原第 ' + older.line + ' 行', newer && '新第 ' + newer.line + ' 行']
          .filter(Boolean)
          .join(' · '),
        property: '发文原文',
        before: older?.text || '—',
        after: newer?.text || '—',
      })
    }
  }
  return diff
}

function Compare({
  assets,
  fields,
  initial,
  visit,
  projectId,
}: Catalog & { projectId: string; initial: string; visit: (a: Asset) => void }) {
  const chosen = assets.find((a) => a.id === initial)
  const [kind, setKind] = useState<Kind>(
    chosen?.kind ||
      (['mapping', 'metadata', 'policy'] as Kind[]).find(
        (k) => assets.filter((a) => a.kind === k).length >= 2,
      ) ||
      'metadata',
  )
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('')
  const [before, setBefore] = useState('')
  const [after, setAfter] = useState(initial)
  const versions = assets.filter((a) => a.kind === kind).sort((a, b) => b.version - a.version)
  const right = versions.find((a) => a.id === after) || versions[0]
  const left =
    versions.find((a) => a.id === before && a !== right) ||
    versions.find((a) => a.version < right.version) ||
    versions.find((a) => a !== right)
  const [docs, setDocs] = useState<{ pair: string; diff: Change[]; error?: string }>()
  const pair = left && right ? left.id + right.id : ''
  useEffect(() => {
    if (kind !== 'policy' || !left || !right) return
    let live = true
    Promise.all([left, right].map((a) => getTask({ id: a.task, project: projectId })))
      .then(([a, b]) => {
        const diff = policyChanges(a.payload.document, b.payload.document)
        if (live) setDocs({ pair, diff })
      })
      .catch((e) => {
        if (live) setDocs({ pair, diff: [], error: e.message })
      })
    return () => {
      live = false
    }
  }, [kind, pair, projectId])
  const diff = useMemo(
    () =>
      kind === 'policy'
        ? docs?.pair === pair
          ? docs.diff
          : []
        : left && right
          ? changes(fields, left.id, right.id)
          : [],
    [pair, docs, fields, kind],
  )
  const filtered = diff.filter(
    (c) => (!filter || c.kind === filter) && matches(query, c.key, c.property, c.before, c.after),
  )
  const selectVersion = (value: string, set: (id: string) => void) => (
    <select
      className="pa-wide"
      value={value}
      aria-label={set === setBefore ? '基准版本' : '对比版本'}
      onChange={(e) => set(e.target.value)}
    >
      {versions.map((a) => (
        <option key={a.id} value={a.id} disabled={(set === setBefore ? right : left) === a}>
          {'V' + a.version + ' · ' + a.title}
        </option>
      ))}
    </select>
  )
  return (
    <>
      <div className="pa-controls">
        <select
          aria-label="对比材料类型"
          value={kind}
          onChange={(e) => {
            setKind(e.target.value as Kind)
            setBefore('')
            setAfter('')
            setQuery('')
            setFilter('')
          }}
        >
          {Object.entries(kinds).map(([k, v]) => (
            <option key={k} value={k}>
              {v}（{assets.filter((a) => a.kind === k).length}）
            </option>
          ))}
        </select>
        {left && right && (
          <>
            {selectVersion(left.id, setBefore)}
            <button
              aria-label="交换两个版本"
              className="pa-link"
              onClick={() => {
                setBefore(right.id)
                setAfter(left.id)
              }}
            >
              <ArrowRightLeft size={16} />
            </button>
            {selectVersion(right.id, setAfter)}
            <button className="pa-link" onClick={() => visit(right)}>
              打开对比版本 <ArrowUpRight size={14} />
            </button>
          </>
        )}
      </div>
      {left && right ? (
        <>
          <div className="pa-controls pa-comparison">
            <SearchBox hint="搜索版本变更" value={query} set={setQuery} />
            {['', '新增', '修改', '移除'].map((k) => (
              <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>
                {k || '全部'} {k ? diff.filter((x) => x.kind === k).length : diff.length}
              </button>
            ))}
            <small>
              {kind === 'policy' ? '按非空段落对齐，标注新旧行号' : '按角色、表名和字段名比对字段定义'}
            </small>
          </div>
          {kind === 'policy' && docs?.pair !== pair ? (
            <div className="pa-empty">
              <Spinner />
              读取发文
            </div>
          ) : kind === 'policy' && docs?.error ? (
            <p className="pa-error">{docs.error}</p>
          ) : (
            <List
              key={pair + query + filter}
              columns={[
                '变更',
                kind === 'policy' ? '位置' : '字段',
                '属性',
                '基准版 V' + left.version,
                '对比版 V' + right.version,
              ]}
              items={filtered}
              empty={
                diff.length
                  ? '没有符合筛选条件的变更'
                  : kind === 'policy'
                    ? '两个版本的非空段落内容相同'
                    : '未发现字段定义变化。加工规则及其他工作表未纳入对比。'
              }
              render={(c) => (
                <tr>
                  <td>
                    <span className={'pa-change pa-' + c.kind}>{c.kind}</span>
                  </td>
                  <td>{c.key}</td>
                  <td>{c.property}</td>
                  <td className="pa-old">{c.before}</td>
                  <td>{c.after}</td>
                </tr>
              )}
            />
          )}
        </>
      ) : (
        <div className="pa-empty">
          <History size={27} />
          至少需要两个{kinds[kind]}版本。可切换资产类型或归档新版材料。
        </div>
      )}
    </>
  )
}

function Outputs({
  items,
  open,
  share,
  reuse,
}: { items: Output[] } & Pick<Props, 'open' | 'share' | 'reuse'>) {
  const [query, setQuery] = useState('')
  const [format, setFormat] = useState('')
  const [agent, setAgent] = useState('')
  const [loading, setLoading] = useState('')
  const [error, setError] = useState('')
  const formats = Array.from(new Set(items.map((x) => x.format)))
  const agentNames = Array.from(new Set(items.map((x) => x.task.agent)))
  const list = items.filter(
    ({ file, task, format: fmt }) =>
      (!format || fmt === format) &&
      (!agent || task.agent === agent) &&
      matches(query, file, task.title, task.agent),
  )
  async function save(item: Output) {
    setLoading(item.task.id + item.ext)
    setError('')
    try {
      const task = await getTask(item.task)
      if (task.project !== item.task.project) throw new Error('任务所属项目已变化，请刷新。')
      if (
        !(item.ext === 'word'
          ? task.result.docxBase64
          : item.ext === 'csv'
            ? task.result.generatedData
            : task.result.content)
      )
        throw new Error('当前任务没有可下载的内容，请重新执行。')
      download(task, item.ext)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading('')
    }
  }
  return (
    <>
      <div className="pa-controls">
        <SearchBox hint="搜索文件名、来源任务或智能体" value={query} set={setQuery} />
        <select aria-label="成果格式" value={format} onChange={(e) => setFormat(e.target.value)}>
          <option value="">全部格式</option>
          {formats.map((v) => (
            <option key={v}>{v}</option>
          ))}
        </select>
        <select aria-label="来源智能体" value={agent} onChange={(e) => setAgent(e.target.value)}>
          <option value="">全部智能体</option>
          {agentNames.map((v) => (
            <option key={v}>{v}</option>
          ))}
        </select>
      </div>
      {error && (
        <p role="alert" className="pa-error">
          {error}
        </p>
      )}
      <List
        key={query + format + agent}
        items={list}
        empty={items.length ? '未找到符合条件的文件' : '项目任务生成的成果文件将显示在这里。'}
        columns={['文件名', '来源任务', '状态', '创建时间', '操作']}
        render={(item) => {
          const { task, file, format } = item
          const Icon = format === 'CSV' ? FileSpreadsheet : format === 'SQL' ? FileCode2 : FileText
          return (
            <tr>
              <td className="pa-main">
                <button className="pa-name" onClick={() => open(task.id)} title={file}>
                  <span className={'pa-symbol pa-' + format}>
                    <Icon size={17} />
                  </span>
                  <span>{file}</span>
                </button>
              </td>
              <td className="pa-origin">
                <button title={task.title} onClick={() => open(task.id)}>
                  {task.title}
                </button>
                <small>{task.agent}</small>
              </td>
              <td>
                <Status value={task.status} />
              </td>
              <td className="pa-time">{formatTime(task.created)}</td>
              <td>
                <div className="pa-actions">
                  <button disabled={!!loading} onClick={() => save(item)}>
                    {loading === task.id + item.ext ? <Spinner /> : <Download size={14} />}下载{' '}
                    {format === 'DOCX' ? 'Word' : format}
                  </button>
                  <button onClick={() => reuse(task.id)}>复用</button>
                  <button onClick={() => share(task.id)}>
                    <BookOpen size={14} />
                    分享为解决方案
                  </button>
                </div>
              </td>
            </tr>
          )
        }}
      />
    </>
  )
}

export function Assets(props: Props) {
  return <ProjectAssets key={props.state.project} {...props} />
}

function ProjectAssets({ state, open, workbook, reuse, share, focus, customerProps }: Props) {
  const rights = useAccess()
  const [importing, requestImport] = useState<'' | 'new' | 'collect' | 'batch'>('')
  const [tab, setTab] = useState<(typeof tabs)[number]>(
    customerProps.focus ? '客户元数据' : focus ? '字段字典' : '资产目录',
  )
  const [initial, setInitial] = useState(focus?.id || '')
  const [catalog, setCatalog] = useState<Catalog>({ assets: [], fields: [] })
  const [loading, setLoading] = useState(true)
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const project = state.projects.find((p) => p.id === state.project)
  const outputs = useMemo(
    () => outputFiles(state.tasks.filter((t) => t.project === state.project)),
    [state.tasks, state.project],
  )
  const updated = state.tasks
    .filter((t) => (t.kind === 'metadata' || t.kind === 'policy') && t.filename)
    .map((t) => t.id)
    .join(',')
  useEffect(() => {
    let live = true
    setLoading(true)
    setError('')
    api<Catalog>('catalog?project=' + encodeURIComponent(state.project))
      .then((result) => {
        if (live) setCatalog(result)
      })
      .catch((e) => {
        if (live) setError(e.message)
      })
      .finally(() => {
        if (live) setLoading(false)
      })
    return () => {
      live = false
    }
  }, [state.project, revision, updated])
  function show(next: typeof tab, id = '') {
    setTab(next)
    setInitial(id)
  }
  function visit(a: Asset) {
    if (a.task) open(a.task)
    else workbook(a.version)
  }
  const fieldCount = useMemo(() => currentFields(catalog.assets, catalog.fields).length, [catalog])
  const counts = [catalog.assets.length, undefined, fieldCount, undefined, outputs.length]
  const glyphs = [FolderOpen, Database, TableProperties, GitCompareArrows, Files]
  return (
    <section className="pa-root">
      <div className="rp-title">
        <div>
          <h1>项目资产</h1>
          <small>
            <LockKeyhole size={13} />
            {project?.name || state.project}　仅显示当前项目的材料与成果
          </small>
        </div>
        <div className="pa-header-actions">
          <button
            className="secondary"
            onClick={() => {
              show('客户元数据')
              requestImport('collect')
            }}
          >
            <DatabaseZap size={15} />
            采集任务
          </button>
          {rights.can('mapping') && (
            <button
              className="primary"
              onClick={() => {
                show('客户元数据')
                requestImport('new')
              }}
            >
              <FileUp size={15} />
              导入客户字典
            </button>
          )}
          {rights.can('mapping') && (
            <button
              className="secondary"
              onClick={() => {
                show('客户元数据')
                requestImport('batch')
              }}
            >
              <Database size={15} />
              批量登记
            </button>
          )}
          <button className="secondary" disabled={loading} onClick={() => setRevision((v) => v + 1)}>
            <RefreshCw className={loading ? 'spin' : ''} size={14} />
            刷新目录
          </button>
        </div>
      </div>
      <div className="pa-panel">
        <nav className="pa-tabs" aria-label="项目资产视图">
          {tabs.map((t, i) => {
            const Icon = glyphs[i]
            return (
              <button key={t} aria-pressed={tab === t} onClick={() => show(t)}>
                <Icon size={16} />
                {t}
                {counts[i] !== undefined && <span>{counts[i]?.toLocaleString()}</span>}
              </button>
            )
          })}
        </nav>
        {error && (
          <p className="pa-error" role="alert">
            {error}
          </p>
        )}
        {tab === '客户元数据' ? (
          <Suspense
            fallback={
              <div className="pa-empty">
                <Spinner />
                读取元数据
              </div>
            }
          >
            <CustomerDesk
              {...customerProps}
              request={importing}
              consumed={() => requestImport('')}
              revision={revision}
            />
          </Suspense>
        ) : tab === '成果文件' ? (
          <Outputs items={outputs} open={open} share={share} reuse={reuse} />
        ) : loading && !catalog.assets.length ? (
          <div className="pa-empty">
            <Spinner />
            读取项目资产
          </div>
        ) : error && !catalog.assets.length ? null : tab === '资产目录' ? (
          <Directory
            {...catalog}
            visit={visit}
            compare={(a) => show('版本对比', a.id)}
            inspect={(a) => show('字段字典', a.id)}
            share={share}
            reuse={reuse}
          />
        ) : tab === '字段字典' ? (
          <Dictionary
            {...catalog}
            term={focus?.id === initial ? focus.term : undefined}
            initial={initial}
            visit={visit}
          />
        ) : (
          <Compare {...catalog} initial={initial} visit={visit} projectId={state.project} />
        )}
      </div>
    </section>
  )
}
