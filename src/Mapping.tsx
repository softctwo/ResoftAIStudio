import { MappingJoin, pairsLabel } from './MappingJoin'
import { mappingTests } from './mappingTests'
import { useAccess } from './Access'
import { lazy, Suspense, useEffect, useState, useMemo, useRef } from 'react'
import {
  ArrowRight,
  GitMerge,
  Grid2X2,
  BrainCircuit,
  BookOpen,
  ChevronRight,
  CheckCircle2,
  CodeXml,
  ClipboardList,
  Database,
  FileSpreadsheet,
  FileUp,
  History,
  KeyRound,
  Layers,
  Waypoints,
  LibraryBig,
  PanelRight,
  Play,
  Plus,
  Save,
  Search,
  Sparkles,
  Table2,
  TriangleAlert,
  Download,
  RotateCcw,
  X,
} from 'lucide-react'
import { api, formatTime, today, saveBlob, type State, type Job, initialJob } from './domain'
import { MappingVersions, type Version } from './MappingVersions'
import { Overlay, Spinner, Empty } from './common'
import { SheetGrid } from './SheetGrid'
import { toCSV } from './DataGrid'
import type { DeskProps } from './extract'
import './mapping.css'
const ProposalDesk = lazy(() => import('./ProposalDesk'))
const CompositionDesk = lazy(() => import('./CompositionDesk'))
const MappingMatrix = lazy(() => import('./MappingMatrix'))
const SourceDesk = lazy(() => import('./SourceDesk'))
const InterviewDesk = lazy(() => import('./InterviewDesk'))
const ExtractDesk = lazy(() => import('./ExtractDesk').then((m) => ({ default: m.ExtractDesk })))

type Sheet = { name: string; rows: string[][]; headerRow?: number; merges?: string[]; hidden?: boolean }
export type Book = { name: string; sheets: Sheet[] }
type Load = { book: Book | null; versions: Version[] }
type Inspection = {
  scope?: import('./extract').Plan
  layout?: Record<string, string>
  eligible: number[]
  sql: string
  fields: { rowNo: number; expression: string; transform: string }[]
  issues: { sheet?: string; rowNo: number; message: string; severity: string; suggestion: string }[]
}
type Row = { n: number; v: string[] }
const operations = [
  '直取',
  '去空格',
  '转大写',
  '转小写',
  '日期转换',
  '当期日期',
  '分转元',
  '常量',
  '字典转换',
  '优先级',
  '置空',
  '组合取值',
]
const items = (sheet?: Sheet): Row[] => sheet?.rows.slice(1).map((v, i) => ({ n: i + 1, v })) || []
const blank = (n: number) => Array<string>(n).fill('')
const defaultBook: Book = { name: '', sheets: [] }
export async function encodeFile(file: File) {
  if (file.size > 16 * 1024 * 1024) throw Error('文件超过 16 MiB')
  const encoded = await new Promise<string>((ok, fail) => {
    const r = new FileReader()
    r.onload = () => ok(String(r.result).split(',')[1])
    r.onerror = () => fail(Error('文件读取失败'))
    r.readAsDataURL(file)
  })
  return { encoded, name: file.name }
}
const getError = (e: unknown) => (e as Error).message
export function Mapping({
  standards,
  regimes,
  customer,
  actor,
  compare,
  test,
  edit: editTicket,
  refresh,
  caseRefresh,
  state,
  model,
  message,
  submit,
  changed,
  request,
  consumed,
  analyze,
}: {
  actor: string
  standards: () => void
  regimes?: () => void
  customer: () => void
  caseRefresh: number
  compare: DeskProps['compare']
  test: DeskProps['test']
  edit: DeskProps['edit']
  refresh: DeskProps['refresh']
  analyze: (mapping: string, dictionary: string) => void
  state: State
  model: boolean
  message: (msg: string) => void
  submit: (jobs: Job[], title: string) => void
  changed: (v: boolean) => void
  request?: {
    files?: File[]
    version?: number
    extractId?: string
    interviewId?: string
    sourceDesign?: boolean
    location?: { sheet: string; row?: number }
  }
  consumed: () => void
}) {
  const access = useAccess()
  const project = state.project
  const [book, setBook] = useState<Book>(defaultBook)
  const [versions, setVersions] = useState<Version[]>([])
  const [dirty, setDirty] = useState(false)
  const [interviewLink, linkInterview] = useState<string>()
  const [runLink, linkRun] = useState<string>()
  const [tab, setTab] = useState('字段设计')
  const [sheet, setSheet] = useState(0)
  const [sceneId, setScene] = useState('')
  const [selection, setSelection] = useState(0)
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('全部字段')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('读取工作簿')
  const [pendingFiles, setPendingFiles] = useState<File[]>()
  const [dialog, setDialog] = useState('')
  const [note, setNote] = useState('')
  const [date, setDate] = useState(today())
  const [count, setCount] = useState('24')
  const [next, setNext] = useState(false)
  const [original, setOriginal] = useState<number>()
  const [composeError, setComposeError] = useState('')
  const [check, setCheck] = useState<Inspection>()
  const [hint, setHint] = useState('')
  const [inspector, setInspector] = useState(() => window.innerWidth >= 1215)
  const [undo, setUndo] = useState<Book[]>([])
  const [selectedRules, setSelectedRules] = useState<number[]>([])
  const [searchSheet, setSearchSheet] = useState('')
  const [ai, setAI] = useState<{ index: number; reason: string; model: string }>()
  const [creating, create] = useState('')
  const [subject, subjectName] = useState('')
  const [physical, physicalName] = useState('')
  const [scenario, scenarioName] = useState('')
  useEffect(() => {
    const media = window.matchMedia('(min-width: 1215px)')
    const handler = () => setInspector(media.matches)
    media.addEventListener('change', handler)
    return () => media.removeEventListener('change', handler)
  }, [])
  const fileRef = useRef<HTMLInputElement>(null)
  const call = <T,>(op: string, data = {}) => api<T>('mapping/' + op, { project, ...data })
  const template = (blank = false) => call<Book>('sample', { blank })
  function mark(v: boolean) {
    setDirty(v)
    changed(v)
  }
  function reset(b: Book, modified: boolean) {
    setBook(b)
    mark(modified)
    setSelection(0)
    setScene('')
    setFilter('全部字段')
    setSearch('')
    setUndo([])
    setOriginal(undefined)
    setSheet(0)
    setSearchSheet('')
    setHint('')
    setTab(
      b.sheets.length >= 7 && b.sheets[0]?.name === '目标表目录' && b.sheets[3]?.name === '字段映射'
        ? '字段设计'
        : '工作簿',
    )
  }
  async function guard(label: string, fn: () => Promise<void>) {
    setBusy(label)
    setError('')
    try {
      await fn()
    } catch (e) {
      setError(getError(e))
    } finally {
      setBusy('')
    }
  }
  useEffect(() => {
    let active = true
    async function initialize() {
      try {
        const r = await call<Load>('load')
        if (!active) return
        setVersions(r.versions)
        const current = r.book || (await template(project !== 'huadong'))
        if (active) reset(current, false)
      } catch (e) {
        if (active) setError(getError(e))
      } finally {
        if (active) setBusy('')
      }
    }
    void initialize()
    return () => {
      active = false
    }
  }, [project])
  useEffect(() => {
    if (!dirty) return
    const onLeave = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = true
    }
    window.addEventListener('beforeunload', onLeave)
    return () => window.removeEventListener('beforeunload', onLeave)
  }, [dirty])
  function incoming(files: File[]) {
    if (!files.length) return
    if (dirty && !window.confirm('当前工作簿尚未保存。导入后会替换未保存的编辑。')) return
    void guard('识别工作表与取数场景', async () => {
      if (
        files.some((f) => !f.name.match(/\.(csv|xlsx)$/i)) ||
        (files.length > 1 && files.some((f) => !/\.csv$/i.test(f.name)))
      )
        throw Error('请选择一份 XLSX 或多份 CSV')
      if (files.reduce((s, f) => s + f.size, 0) > 16777216) throw Error('导入文件合计不能超过 16 MiB')
      const payload = files[0].name.match(/\.xlsx$/i)
        ? await encodeFile(files[0])
        : { files: await Promise.all(files.map(encodeFile)) }
      const r = await call<{ sheets: Sheet[]; warnings: string[] }>('read', payload)
      reset(
        {
          sheets: r.sheets,
          name: files.length === 1 ? files[0].name.replace(/\.csv$/i, '.xlsx') : '项目映射设计.xlsx',
        },
        true,
      )
      setHint(r.warnings.join(' '))
      message('已导入 ' + files.length + ' 个文件，保存版本后归档')
    })
  }
  function restore(version: number, location?: { sheet: string; row?: number }) {
    if (dirty && !window.confirm('载入历史版本将替换未保存的编辑。')) return
    void guard('读取版本', async () => {
      const r = await call<Load>('load', { version })
      if (r.book) {
        setVersions(r.versions)
        const copy = !location || version !== r.versions[0]?.version
        reset(r.book, copy)
        setNote(copy ? '恢复 V' + version : '')
        if (copy) setHint('已载入 V' + version + '，另存新版本后生效。')
        if (location) {
          const idx = r.book.sheets.findIndex((s) => s.name === location.sheet)
          if (idx >= 0) work(idx, location.row)
          else message('该归档版本未找到此工作表')
        }
      }
    })
  }
  useEffect(() => {
    if (busy) return
    // A file picker can finish while the project workbook or its blank template is still loading.
    if (pendingFiles) {
      setPendingFiles(undefined)
      incoming(pendingFiles)
      return
    }
    if (!request || !book.sheets.length) return
    consumed()
    if (request.files) incoming(request.files)
    else if (request.version) restore(request.version, request.location)
    else if (request.sourceDesign) setTab('智能对源')
    else if (request.interviewId !== undefined) {
      linkInterview(request.interviewId || undefined)
      setTab('访谈协同')
    } else if (request.extractId !== undefined) {
      linkRun(request.extractId || undefined)
      setTab('源表联调')
    }
  }, [request, busy, book, pendingFiles])
  const [tables, targets, scenes, mappings, sources, codes] = book.sheets
  const standard =
    book.sheets.length >= 7 &&
    tables?.name === '目标表目录' &&
    scenes?.name === '取数场景' &&
    mappings?.name === '字段映射'
  const sceneList = useMemo(() => (standard ? items(scenes) : []), [scenes, standard])
  const scene = sceneList.find((r) => r.v[0] === sceneId) || sceneList[0]
  const table = items(tables).find((r) => r.v[0] === scene?.v[1])
  const tablename = table?.v[1] || ''
  const src = useMemo(() => items(sources), [sources])
  const canonical = useMemo(() => {
    if (!standard || !scene) return []
    const fields = new Map(
      items(targets)
        .filter((r) => r.v[0] === scene.v[1])
        .map((r) => [r.v[1], r]),
    )
    const sourceMap = new Map(src.map((r) => [r.v.slice(0, 3).join('\0').toLowerCase(), r.v]))
    return items(mappings)
      .filter((r) => r.v[0] === scene.v[0])
      .map((m) => {
        const v = m.v
        const f = fields.get(v[1])
        const t = f?.v || blank(9)
        const s = sourceMap.get(v.slice(2, 5).join('\0').toLowerCase())
        const dict = v[7] ? items(codes).filter((r) => r.v[0] === v[7]) : []
        const row = {
          sheet: '字段映射',
          rowNo: m.n + 1,
          targetTable: tablename,
          targetField: t[2],
          targetName: t[3],
          targetType: t[4],
          key: t[5],
          required: t[6],
          sourceTable: v[3],
          sourceField: v[4],
          sourceName: s?.[3] || '',
          sourceType: s?.[4] || '',
          rule: v[5],
          defaultValue: !v[6] && /当期|数据日期/.test(v[5]) ? date.replaceAll('-', '') : v[6],
          dictionary: v[7],
          codes: Object.fromEntries(dict.map((r) => [r.v[1], r.v[2]])),
          relatedTable: v[8],
          relatedField: v[9],
          joinKey: v[10],
          relatedKey: v[11],
          remark: v[12],
          filter: scene.v[3] ? '待核对场景条件' : '',
        }
        return { m, f, t, v, row }
      })
  }, [standard, scene, targets, mappings, src, codes, date, tablename])
  const combined = useMemo(
    () =>
      !!scene &&
      (canonical.some((c) => c.v[5]?.trim() === '组合取值') ||
        book.sheets.some(
          (s) =>
            ['取数来源', '字段组成'].includes(s.name) &&
            s.rows.slice(1).some((v) => v[0]?.trim() === scene.v[0]?.trim()),
        )),
    [book, scene, canonical],
  )
  const composing = tab === '组合取数' || combined
  const selected = canonical.find((r) => r.m.n === selection) || canonical[0]
  const candidates = useMemo(() => {
    if (!selected) return []
    const norm = (x: string) => x.toUpperCase().replaceAll('_', '')
    return src
      .map(({ v }) => ({
        v,
        score:
          (v[3] && v[3] === selected.t[3] ? 5 : 0) +
          (v[2] && norm(v[2]) === norm(selected.t[2]) ? 4 : 0) +
          (v[3] && selected.t[3].includes(v[3]) ? 1 : 0),
      }))
      .filter((x) => x.score)
      .sort((a, b) => b.score - a.score)
      .slice(0, 6)
  }, [selected, src])
  useEffect(() => {
    setAI(undefined)
  }, [selected])
  const integrity = useMemo(() => {
    if (!standard) return ''
    const keys = [new Set(), new Set(), new Set(), new Set(), new Set(), new Set()]
    const cols = [1, 2, 1, 2, 3, 2]
    for (let i = 0; i < 6; i++)
      for (const { n, v } of items(book.sheets[i])) {
        if (!v.some(Boolean)) continue
        const id = i === 1 ? v[1] : v.slice(0, cols[i]).join('\0')
        if (!id || keys[i].has(id)) return book.sheets[i].name + ' 第 ' + (n + 1) + ' 行的标识为空或重复'
        keys[i].add(id)
      }
    if (!scene) return '请新增目标表并配置首个取数场景'
    if (!table) return '场景所引用的表ID不存在'
    const ids = new Set(canonical.map((c) => c.v[1]))
    const missed = items(targets).filter((f) => f.v[0] === scene.v[1] && !ids.has(f.v[1]))
    if (missed.length) return '此场景尚缺 ' + missed.length + ' 个目标字段的映射行，请补齐字段ID'
    if (canonical.some((c) => !c.f)) return '存在未关联的字段ID，请核对目标字段表'
    return ''
  }, [book, canonical, standard, scene, table?.n])
  useEffect(() => {
    setCheck(undefined)
    setSelectedRules([])
    setComposeError('')
    if (!scene || (!composing && (!canonical.length || integrity))) return
    let active = true
    const tm = setTimeout(
      () =>
        (composing
          ? call<Inspection>('combine', { book, scene: scene.v[0].trim(), date })
          : call<Inspection>('check', { rows: canonical.map((c) => c.row) })
        )
          .then((r) => {
            if (active) {
              setCheck(r)
              setSelectedRules(r.eligible)
            }
          })
          .catch((e) => {
            if (active) (composing ? setComposeError : setError)(getError(e))
          }),
      200,
    )
    return () => {
      active = false
      clearTimeout(tm)
    }
  }, [canonical, integrity, book, scene, date, composing])
  function edit(changes: Record<number, { n: number; patch: Record<number, string> }>) {
    const sheets = book.sheets.map((s, i) => {
      const change = changes[i]
      if (!change) return s
      const rows = s.rows.slice()
      rows[change.n] = Object.assign((rows[change.n] || blank(rows[0].length)).slice(), change.patch)
      return { ...s, rows }
    })
    update({ ...book, sheets })
  }
  function update(b: Book) {
    setUndo((old) => [...old.slice(-29), book])
    setBook(b)
    mark(true)
  }
  function newGroup() {
    const tableNew = creating === '新增目标表'
    const seed = Date.now().toString(36)
    const sid = 'S' + seed
    const tid = tableNew ? 'T' + seed : scene.v[1]
    const sheets = book.sheets.slice()
    if (tableNew)
      sheets[0] = { ...tables, rows: [...tables.rows, [tid, physical.trim(), subject.trim(), '', '']] }
    sheets[2] = { ...scenes, rows: [...scenes.rows, [sid, tid, scenario.trim(), '', '']] }
    const newRows = items(targets)
      .filter((f) => f.v[0] === tid)
      .map((f) => [sid, f.v[1], ...blank(13)])
    sheets[3] = { ...mappings, rows: [...mappings.rows, ...newRows] }
    update({ ...book, sheets })
    selectScene(sid)
    setTab('字段设计')
    create('')
    physicalName('')
    subjectName('')
    scenarioName('')
  }
  function analysis() {
    const rows = canonical.map((c) => c.row)
    const tables = new Set(rows.flatMap((r) => [r.sourceTable, r.relatedTable]).filter(Boolean))
    const data = src
      .filter((r) => tables.has(r.v[1]))
      .map((r) => [r.v[1], r.v[2], r.v[4], r.v[3], r.v[8] || '待确认'])
    if (!data.length) {
      setError('请在源字段目录补充当前场景的来源字段')
      return
    }
    analyze(
      JSON.stringify({ format: 'mapping-v1', scope: scene.v[2], rows }),
      toCSV([['table', 'field', 'type', 'label', 'nullable'], ...data]),
    )
  }
  function add() {
    if (!scene || !table) return
    const fid = 'F' + (targets.rows.length + 1) + '_' + Date.now().toString(36)
    const sheets = book.sheets.slice()
    for (const [i, v] of [
      [1, [scene.v[1], fid, '', '', 'VARCHAR(64)', 'N', 'N', '', '']],
      [3, [scene.v[0], fid, ...blank(13)]],
    ] as [number, string[]][]) {
      const s = sheets[i]
      sheets[i] = { ...s, rows: [...s.rows, v] }
    }
    for (const other of sceneList.filter((s) => s.v[1] === scene.v[1] && s.v[0] !== scene.v[0]))
      sheets[3].rows.push([other.v[0], fid, ...blank(13)])
    update({ ...book, sheets })
    setSearch('')
    setFilter('全部字段')
    setSelection(mappings.rows.length)
    setInspector(true)
    requestAnimationFrame(() =>
      document.querySelector('.mp-results .on')?.scrollIntoView({ block: 'nearest' }),
    )
  }
  function work(i: number, n?: number) {
    setSheet(i)
    setOriginal(n)
    setSearchSheet('')
    setTab('工作簿')
  }
  function selectScene(id: string) {
    setScene(id)
    setSelection(0)
    setSearch('')
    setFilter('全部字段')
  }
  function save() {
    void guard('保存项目版本', async () => {
      const r = await call<Load>('save', { book, base: versions[0]?.version || 0, note })
      setVersions(r.versions)
      mark(false)
      setHint('')
      setDialog('')
      setNote('')
      message('工作簿已归档至 V' + r.versions[0].version + (access.team ? '，送测前须由另一位成员复核' : ''))
    })
  }
  function exportBook(sample = false) {
    void guard('生成 Excel', async () => {
      const b = sample ? await template(true) : book
      const r = await call<{ encoded: string }>('export', { sheets: b.sheets })
      saveBlob(
        new Blob([Uint8Array.from(atob(r.encoded), (c) => c.charCodeAt(0))], {
          type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        }),
        sample ? '监管映射标准模板.xlsx' : b.name,
      )
    })
  }
  const options = canonical.filter(
    (c) =>
      c.t.concat(c.v).join(' ').toLowerCase().includes(search.trim().toLowerCase()) &&
      (filter === '全部字段' ||
        (filter === '待完善'
          ? !check?.eligible.includes(c.row.rowNo)
          : check?.eligible.includes(c.row.rowNo))),
  )
  function execute() {
    if (combined) {
      setDialog('')
      setTab('组合取数')
      return
    }
    const rows = canonical.filter((c) => selectedRules.includes(c.row.rowNo)).map((c) => c.row)
    const scope = [
      table?.v[2],
      scene.v[2],
      rows.length + '/' + canonical.length + ' 字段投影',
      date,
      scene.v[3] ? '未执行书面过滤条件' : '',
      dirty ? '未保存快照' : versions.length ? 'V' + versions[0].version : '示例模板',
    ]
      .filter(Boolean)
      .join(' · ')
    const mapping = JSON.stringify({ format: 'mapping-v1', scope, rows })
    const jobs: Job[] = [{ kind: 'etl', payload: { mapping, count } }]
    if (next && requiredCount)
      jobs.push(initialJob(state.templates, 'test', { rules: mappingTests(mapping) }))
    setDialog('')
    submit(jobs, ('ETL · ' + scope).slice(0, 99))
  }
  const requiredCount = canonical.filter(
    (c) => selectedRules.includes(c.row.rowNo) && (c.row.required === 'Y' || c.row.key === 'Y'),
  ).length
  const eligible = check?.eligible.length || 0
  const issues = check?.issues.filter(
    (i) => (!i.sheet || i.sheet === '字段映射') && i.rowNo === selected?.row.rowNo,
  )
  function inspectorPanel() {
    if (!selected || !inspector) return null
    const { v, t, m, f, row } = selected
    const change = (col: number, value: string) =>
      edit({
        3: {
          n: m.n,
          patch: col === 5 ? { 5: value, 6: '', 7: '', 9: '' } : { [col]: value },
        },
      })
    const field = (col: number, value: string) => f && edit({ 1: { n: f.n, patch: { [col]: value } } })
    const input = (label: string, col: number, target = false, opts?: string[]) => {
      const list = 'col' + col + (target ? 't' : 'm')
      return (
        <label key={list}>
          {label}
          <input
            value={(target ? t : v)[col] || ''}
            list={opts ? list : undefined}
            placeholder="待补充"
            onChange={(e) => (target ? field(col, e.target.value) : change(col, e.target.value))}
          />
          {opts && (
            <datalist id={list}>
              {[...new Set(opts)]
                .filter(Boolean)
                .slice(0, 500)
                .map((x) => (
                  <option key={x} value={x} />
                ))}
            </datalist>
          )}
        </label>
      )
    }
    return (
      <div className="mp-inspect">
        <div className="mp-subtitle">
          <Layers size={17} />
          字段配置 <span>第 {row.rowNo} 行</span>
          <button title="关闭配置" onClick={() => setInspector(false)}>
            <X size={17} />
          </button>
        </div>
        <div className="mp-fields">
          <div className="mp-pair">
            {input('目标字段', 2, true)}
            {input('中文名', 3, true)}
          </div>
          <div className="mp-pair">
            {input('目标类型', 4, true)}
            <label>
              必填
              <select value={t[6]} onChange={(e) => field(6, e.target.value)}>
                <option value="">未定</option>
                <option value="Y">是</option>
                <option value="N">否</option>
                <option value="C">条件必填</option>
              </select>
            </label>
          </div>
          <div className="mp-pair">
            {input(
              '源系统',
              2,
              false,
              src.map((r) => r.v[0]),
            )}
            {input(
              '源表',
              3,
              false,
              src.filter((r) => r.v[0] === v[2]).map((r) => r.v[1]),
            )}
          </div>
          {input(
            '源字段',
            4,
            false,
            src.filter((r) => r.v[1] === v[3] && (!v[2] || r.v[0] === v[2])).map((r) => r.v[2]),
          )}
          <label>
            加工逻辑
            <select
              aria-label="规则类型"
              value={operations.includes(v[5]) ? v[5] : ''}
              onChange={(e) => change(5, e.target.value)}
            >
              <option value="">自定义 / 待确认</option>
              {operations.map((o) => (
                <option key={o}>{o}</option>
              ))}
            </select>
          </label>
          {!operations.includes(v[5]) && (
            <textarea
              aria-label="加工逻辑原文"
              rows={4}
              value={v[5]}
              onChange={(e) => change(5, e.target.value)}
            />
          )}
          {['常量', '字典转换'].includes(v[5])
            ? input(v[5] === '常量' ? '常量值' : '字典默认值', 6)
            : (v[6] ||
                (t[5] !== 'Y' &&
                  operations.includes(v[5]) &&
                  !['当期日期', '优先级', '置空', '组合取值'].includes(v[5]))) && (
                <details className="mj-default" open={!!v[6]}>
                  <summary>空值处理{v[6] ? ' · 已填写默认值' : ' · 保留 NULL'}</summary>
                  {input('默认值（输出口径）', 6)}
                  <small>仅当源值为 NULL 时补入，需保留业务依据。错误的日期和金额仍会拦截。</small>
                </details>
              )}
          {v[5] === '字典转换' && (
            <>
              {input(
                '字典 ID',
                7,
                false,
                items(codes).map((r) => r.v[0]),
              )}
              <button className="link" onClick={() => work(5)}>
                查看码值转换 <ChevronRight size={14} />
              </button>
            </>
          )}
          {combined ? (
            <button className="link" onClick={() => setTab('组合取数')}>
              <GitMerge size={14} />
              组合取数与关联键
            </button>
          ) : (
            <MappingJoin
              key={m.n}
              row={m}
              inputs={src}
              rows={canonical.map((c) => c.m)}
              patch={(patch) => edit({ 3: { n: m.n, patch } })}
              focus={setSelection}
            />
          )}
          <label>
            访谈纪要
            <textarea
              rows={2}
              value={v[12]}
              onChange={(e) => change(12, e.target.value)}
              placeholder="记录业务口径或待确认事项"
            />
          </label>
          {issues?.map((i, n) => (
            <div key={n} className="mp-issue">
              {i.message} · {i.suggestion}
            </div>
          ))}
          {v[5] !== '组合取值' && (
            <div className="mp-assist">
              <strong>
                <Sparkles size={15} /> 取数建议
              </strong>
              {candidates.length ? (
                <>
                  {model && (
                    <button
                      className="link"
                      onClick={() =>
                        void guard('分析源字段', async () => {
                          const r = await call<{ index: number; reason: string; model: string }>('suggest', {
                            target: t.slice(2, 5).join(' '),
                            options: candidates.map((c) => c.v.slice(0, 5).join(' ')),
                          })
                          setAI(r)
                        })
                      }
                    >
                      本地模型复核
                    </button>
                  )}
                  {ai && (
                    <p>
                      {ai.model} · {ai.reason}
                    </p>
                  )}
                  {candidates.map(({ v: s }, i) => (
                    <button
                      key={i}
                      title="采用来源"
                      onClick={() =>
                        edit({ 3: { n: m.n, patch: { 2: s[0], 3: s[1], 4: s[2], 5: v[5] || '直取' } } })
                      }
                    >
                      {ai?.index === i ? '推荐 · ' : ''}
                      {s[0]} / {s[1]}.{s[2]} <ArrowRight size={13} />
                    </button>
                  ))}
                </>
              ) : (
                <small>未找到同名字段，请维护源字段目录。</small>
              )}
            </div>
          )}
          {v[13] && book.sheets.some((s) => s.name === v[13]) && (
            <button
              className="link"
              onClick={() =>
                work(
                  book.sheets.findIndex((s) => s.name === v[13]),
                  +v[14],
                )
              }
            >
              定位访谈原表 · 第 {v[14]} 行
            </button>
          )}
        </div>
      </div>
    )
  }
  return (
    <section className="mp">
      <div className="rp-title">
        <div>
          <h1>ETL 开发</h1>
          <small>
            <FileSpreadsheet size={16} />
            {book.name} {dirty ? '· 未保存' : versions.length ? '· V' + versions[0].version : '· 示例'}
          </small>
        </div>
        <div className="rp-buttons">
          <input
            hidden
            ref={fileRef}
            multiple
            type="file"
            accept=".xlsx,.csv"
            onChange={(e) => {
              if (e.target.files?.length) setPendingFiles(Array.from(e.target.files))
              e.target.value = ''
            }}
          />
          <button
            className="secondary"
            disabled={!access.can('mapping')}
            onClick={() => fileRef.current?.click()}
          >
            <FileUp size={16} />
            导入
          </button>
          <button className="secondary" disabled={!access.can('internal')} onClick={() => exportBook()}>
            <Download size={16} />
            导出 Excel
          </button>
          <button
            className="secondary"
            disabled={!access.can('mapping')}
            onClick={() => setDialog('保存版本')}
          >
            <Save size={16} />
            保存版本
          </button>
          <button
            className="primary"
            disabled={combined ? !access.can('read') : !access.can('analysis') || !eligible || !!integrity}
            onClick={() =>
              combined
                ? !eligible || integrity
                  ? setTab('组合取数')
                  : dirty || !versions.length
                    ? setDialog('保存版本')
                    : setTab('源表联调')
                : setDialog('生成 ETL 并验证')
            }
          >
            <Play size={15} />
            {combined
              ? !eligible || integrity
                ? '检查组合'
                : dirty || !versions.length
                  ? '保存联调版本'
                  : '进入联调'
              : tab === '源表联调'
                ? '造数验证'
                : '生成与验证'}
          </button>
        </div>
      </div>
      {(error || hint) && !dialog && (
        <div className="mp-hint">
          {error || hint}
          <button
            onClick={() => {
              setError('')
              setHint('')
            }}
          >
            <X size={15} />
          </button>
        </div>
      )}
      <div className="mp-box">
        <div className="mp-tabs">
          {[
            '字段设计',
            '业务分析',
            '多场景矩阵',
            '组合取数',
            '工作簿',
            'SQL 预览',
            '智能对源',
            '访谈协同',
            '源表联调',
            '版本记录',
          ].map((x, i) => {
            const I = [
              Layers,
              BrainCircuit,
              Grid2X2,
              GitMerge,
              Table2,
              CodeXml,
              Waypoints,
              ClipboardList,
              Database,
              History,
            ][i]
            return (
              <button
                disabled={!standard && (i === 0 || i === 1 || i === 2 || i === 3 || i === 5)}
                key={x}
                className={x === tab ? 'on' : ''}
                onClick={() => setTab(x)}
              >
                <I size={16} />
                {x}
              </button>
            )
          })}
          <div className="mp-right" />
          <button onClick={standards}>
            <LibraryBig size={15} />
            标准接口库
          </button>
          {regimes && (
            <button onClick={regimes}>
              监管口径
            </button>
          )}
          <button onClick={() => exportBook(true)}>
            <BookOpen size={15} />
            标准模板
          </button>
          <button
            title="撤销"
            disabled={!undo.length}
            onClick={() => {
              setBook(undo[undo.length - 1])
              setUndo(undo.slice(0, -1))
              mark(true)
            }}
          >
            <RotateCcw size={16} />
          </button>
        </div>
        {tab === '业务分析' && standard && (
          <Suspense fallback={<Spinner />}>
            <ProposalDesk
              key={[project, scene?.v[1], versions[0]?.version].join('-')}
              {...{ model, actor, project, customer, dirty, standards }}
              adopted={(id) =>
                void guard('同步专家评审版', async () => {
                  const v = await call<Load>('load')
                  if (v.book) {
                    setVersions(v.versions)
                    reset(v.book, false)
                    selectScene(id)
                    setTab('多场景矩阵')
                    message('已生成 Mapping V' + v.versions[0].version + '，请核对各场景并补齐待访项')
                  }
                })
              }
              archive={() => setDialog('保存版本')}
              tables={items(tables).map((t) => t.v)}
              target={scene?.v[1] || ''}
              version={versions[0]?.version || 0}
              change={(id) => selectScene(sceneList.find((r) => r.v[1] === id)?.v[0] || '')}
            />
          </Suspense>
        )}
        {tab === '组合取数' && standard && (
          <Suspense fallback={<Spinner />}>
            <CompositionDesk
              key={scene?.v[0]}
              {...{ book, date, setDate, project, update, work, dirty }}
              current={scene?.v[0] || ''}
              select={selectScene}
              target={selected?.v[5] === '组合取值' ? selected.v[1] : ''}
              scope={check?.scope}
              layout={check?.layout}
              error={composeError || integrity}
              version={versions[0]?.version || 0}
              sample={
                !dirty && !versions.length
                  ? () =>
                      void guard('准备三路演练', async () => {
                        const b = await call<Book>('sample', { composition: true })
                        reset(b, true)
                        setTab('组合取数')
                        setDate('2026-11-30')
                      })
                  : undefined
              }
              navigate={setTab}
              archive={() => setDialog('保存版本')}
            />
          </Suspense>
        )}
        {tab === '多场景矩阵' && standard && (
          <Suspense fallback={<Spinner />}>
            <MappingMatrix
              {...{ book, date, update, work, call }}
              current={scene?.v[1] || ''}
              revision={dirty ? '当前工作稿' : versions.length ? 'V' + versions[0].version : '演练'}
              activate={selectScene}
              edit={(id, n) => {
                selectScene(id)
                if (n) {
                  setSelection(n - 1)
                  setInspector(true)
                }
                setTab('字段设计')
                requestAnimationFrame(() =>
                  document.querySelector('.mp-results .on')?.scrollIntoView({ block: 'nearest' }),
                )
              }}
            />
          </Suspense>
        )}
        {!['访谈协同', '源表联调', '智能对源', '多场景矩阵', '业务分析', '组合取数'].includes(tab) &&
          scene &&
          integrity && <div className="mp-hint">{integrity}</div>}
        {['字段设计', 'SQL 预览'].includes(tab) && (scene || items(tables).length > 0) && (
          <div className="mp-toolbar">
            <Database size={16} />
            <select
              aria-label="目标表"
              value={scene?.v[1] || ''}
              onChange={(e) => selectScene(sceneList.find((r) => r.v[1] === e.target.value)?.v[0] || '')}
            >
              {items(tables).map((r) => (
                <option key={r.n} value={r.v[0]}>
                  {r.v[2]}　{r.v[1]}
                </option>
              ))}
            </select>
            <button className="icon-btn" title="新增目标表" onClick={() => create('新增目标表')}>
              <Plus size={15} />
            </button>
            <select
              aria-label="取数场景"
              value={scene?.v[0] || ''}
              onChange={(e) => selectScene(e.target.value)}
            >
              {sceneList
                .filter((r) => r.v[1] === scene?.v[1])
                .map((r) => (
                  <option key={r.n} value={r.v[0]}>
                    {r.v[2]}
                  </option>
                ))}
            </select>

            <button disabled={!table || !scene} className="link" onClick={() => create('新增取数场景')}>
              <Plus size={13} />
              场景
            </button>
            <button onClick={() => work(2, scene?.n && scene.n + 1)} className="link">
              取数条件
            </button>
            <div className="mp-right" />
            <button
              disabled={!canonical.length}
              className="link"
              onClick={combined ? () => setTab('组合取数') : analysis}
            >
              {combined ? '组合取数' : '元数据分析'}
            </button>
            <label>
              数据日 <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
            </label>
          </div>
        )}
        {tab === '工作簿' && (
          <>
            <div className="mp-toolbar">
              <input
                placeholder="筛选工作表"
                aria-label="筛选工作表"
                value={searchSheet}
                onChange={(e) => setSearchSheet(e.target.value)}
              />
              <select aria-label="工作表" value={sheet} onChange={(e) => work(Number(e.target.value))}>
                {book.sheets
                  .map((s, i) => ({ s, i }))
                  .filter(({ s }) => s.name.includes(searchSheet))
                  .map(({ s, i }) => (
                    <option key={i} value={i}>
                      {i + 1}　{s.name}
                      {s.hidden ? '（隐藏）' : ''}
                    </option>
                  ))}
              </select>
              <small>
                {book.sheets[sheet]?.rows.length} 行 · 共 {book.sheets.length} 张表
              </small>
            </div>
            <div className="mp-original">
              {book.sheets[sheet] && (
                <SheetGrid
                  key={sheet}
                  sheet={book.sheets[sheet]}
                  headerRow={book.sheets[sheet].headerRow || 1}
                  focusRow={original}
                  change={(rows) =>
                    update({ ...book, sheets: book.sheets.map((s, i) => (i === sheet ? { ...s, rows } : s)) })
                  }
                />
              )}
            </div>
          </>
        )}
        {tab === '字段设计' && !scene && !items(tables).length && (
          <div className="mp-fresh">
            <FileSpreadsheet size={32} />
            <h2>建立项目的首张映射表</h2>
            <p>
              导入标准 Excel 或一批访谈 CSV，也可从目标表开始填写。
              <br />
              当前是空白工作簿，保存后将按版本归档。
            </p>
            {access.can('mapping') && (
              <div>
                <button className="primary" onClick={() => fileRef.current?.click()}>
                  <FileUp size={16} />
                  导入映射资料
                </button>
                <button className="secondary" onClick={standards}>
                  <LibraryBig size={16} />
                  从标准接口建立
                </button>
                <button className="secondary" onClick={() => create('新增目标表')}>
                  <Plus size={16} />
                  新增目标表
                </button>
                <button
                  className="link"
                  disabled={dirty || !!versions.length}
                  title="仅用于没有归档和修改的空白项目"
                  onClick={() =>
                    void guard('载入示例', async () => {
                      const b = await template()
                      reset({ ...b, name: '合成示例工作簿.xlsx' }, true)
                      setHint('已载入演练材料，请勿用于实际报送。')
                    })
                  }
                >
                  载入合成示例
                </button>
              </div>
            )}
          </div>
        )}
        {tab === '字段设计' && (scene || items(tables).length > 0) && (
          <div className="mp-design">
            <div className="mp-main">
              <div className="mp-toolbar">
                <div className="mp-search">
                  <Search size={15} />
                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="查找字段、源表或逻辑"
                  />
                </div>
                <select aria-label="映射状态" value={filter} onChange={(e) => setFilter(e.target.value)}>
                  {['全部字段', '可执行', '待完善'].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
                <div className="mp-right" />
                <button disabled={!table} className="link" onClick={add}>
                  <Plus size={15} />
                  新增字段
                </button>
                <button title="切换字段配置" onClick={() => setInspector(!inspector)}>
                  <PanelRight size={17} />
                </button>
              </div>
              <div className="mp-results">
                <table>
                  <thead>
                    <tr>
                      <th>行</th>
                      <th>目标字段</th>
                      <th>数据类型</th>
                      <th>加工逻辑</th>
                      <th>源字段 / 表</th>
                      <th>校验</th>
                    </tr>
                  </thead>
                  <tbody>
                    {options.map((c) => {
                      const r = c.row,
                        ok = check?.eligible.includes(r.rowNo),
                        terms = check?.scope?.terms?.filter((t) => t.mapping === r.rowNo)
                      return (
                        <tr
                          key={c.m.n}
                          className={selected === c ? 'on' : ''}
                          tabIndex={0}
                          onClick={() => {
                            setSelection(c.m.n)
                            setInspector(true)
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              setSelection(c.m.n)
                              setInspector(true)
                            }
                          }}
                        >
                          <td>{r.rowNo}</td>
                          <td>
                            <strong>
                              {r.key === 'Y' && <KeyRound size={12} />}
                              {r.targetName || '未命名字段'}
                              {r.required === 'Y' && <em>*</em>}
                            </strong>
                            <small>{r.targetField || '—'}</small>
                          </td>
                          <td>{r.targetType}</td>
                          <td>
                            <span
                              title={r.rule}
                              className={
                                'mp-type t' +
                                (r.rule === '直取'
                                  ? 1
                                  : r.rule === '字典转换'
                                    ? 2
                                    : r.rule === '常量'
                                      ? 3
                                      : r.rule
                                        ? 4
                                        : 0)
                              }
                            >
                              {r.rule || '待配置'}
                            </span>
                          </td>
                          <td title={r.sourceTable}>
                            {r.rule === '组合取值' ? (
                              <>
                                <button
                                  className="link"
                                  onClick={() => {
                                    setSelection(c.m.n)
                                    setTab('组合取数')
                                  }}
                                >
                                  <GitMerge size={13} />
                                  {terms?.length ? terms.length + ' 项组合' : '核对组成'}
                                </button>
                                <small>
                                  {terms
                                    ?.map(
                                      (t, i) =>
                                        (t.sign < 0 ? '− ' : i ? ' + ' : '') +
                                        check?.scope?.sources[t.lane]?.table,
                                    )
                                    .join('') || '逐项核实来源'}
                                </small>
                              </>
                            ) : (
                              <>
                                <b>{r.sourceField || c.v[6] || '—'}</b>
                                <small>
                                  {r.sourceTable && combined
                                    ? c.v[2] + ' / ' + r.sourceTable
                                    : r.sourceTable || '—'}
                                </small>
                              </>
                            )}
                            {r.relatedTable && (
                              <small className="mj-source" title={pairsLabel([r.joinKey, r.relatedKey])}>
                                ↳ {r.relatedTable} ·{' '}
                                {r.joinKey ? r.joinKey.split(/[,，、]/).length + ' 键' : '沿用'}
                              </small>
                            )}
                          </td>
                          <td>
                            {check ? (
                              ok ? (
                                <CheckCircle2 size={16} color="#0ca77a" />
                              ) : (
                                <TriangleAlert size={16} color="#d98a23" />
                              )
                            ) : (
                              '—'
                            )}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
                {!options.length && <Empty>没有匹配的字段</Empty>}
              </div>
              <div className="mp-foot">
                共 {canonical.length} 个字段 <b>{eligible} 可执行</b>
                <button onClick={() => setFilter('待完善')}>{canonical.length - eligible} 待完善</button>
                <div className="mp-right" />
                <small>* 必填</small>
              </div>
            </div>
            {inspectorPanel()}
          </div>
        )}
        {tab === 'SQL 预览' && (
          <div className="mp-scroll">
            <p>
              {combined ? (
                '组合场景 · SQLite 沙箱执行计划 · 运行前核验流水键、范围及来源类型，分路汇总后关联 · ' + date
              ) : (
                <>
                  SQLite 合成数据演练 · {eligible} / {canonical.length} 个字段 ·
                  书面过滤条件、未解析逻辑不执行
                </>
              )}
              {composeError && <span role="alert">{composeError}</span>}
            </p>
            {check?.issues.map((i, j) => (
              <button
                key={j}
                className="mp-issue"
                onClick={() => {
                  setSearch('')
                  setFilter('全部字段')
                  if (combined && i.sheet) {
                    const index = book.sheets.findIndex((s) => s.name === i.sheet)
                    if (index !== -1) {
                      work(index, i.rowNo)
                      return
                    }
                  }
                  setSelection(i.rowNo - 1)
                  setInspector(true)
                  setTab('字段设计')
                }}
              >
                {combined && i.sheet} 第 {i.rowNo} 行　{i.message} · {i.suggestion}
              </button>
            ))}
            <pre>{check?.sql || '暂无可执行 SQL，请完善字段配置。'}</pre>
          </div>
        )}
        {tab === '智能对源' && (
          <Suspense fallback={<Spinner />}>
            <SourceDesk
              key={project + ':' + (versions[0]?.version || 0)}
              project={project}
              actor={actor}
              dirty={dirty}
              model={model}
              standards={standards}
              customer={customer}
              version={versions[0]?.version || 0}
              scene={scene?.v[0] || ''}
              change={selectScene}
              archive={() => setDialog('保存版本')}
              link={() => setTab('源表联调')}
              history={() => {
                linkInterview('adoptions')
                setTab('访谈协同')
              }}
              message={message}
              reload={(id) =>
                void guard('同步对源版本', async () => {
                  const v = await call<Load>('load')
                  if (v.book) {
                    setVersions(v.versions)
                    reset(v.book, false)
                    selectScene(id)
                    setTab('智能对源')
                  }
                })
              }
            />
          </Suspense>
        )}
        {tab === '访谈协同' && (
          <Suspense fallback={<Spinner />}>
            <InterviewDesk
              start={interviewLink}
              consumed={() => linkInterview(undefined)}
              actor={actor}
              project={project}
              dirty={dirty}
              version={versions[0]?.version || 0}
              archive={() => setDialog('保存版本')}
              link={() => setTab('源表联调')}
              precheck={() =>
                void guard('进入源表联调预检', async () => {
                  const r = await call<Load>('load')
                  if (r.book) {
                    setVersions(r.versions)
                    reset(r.book, false)
                    setTab('源表联调')
                  }
                })
              }
              message={message}
              locate={(name, row) => {
                const i = book.sheets.findIndex((s) => s.name === name)
                if (i !== -1) work(i, row)
              }}
              reload={() =>
                void guard('同步归档版本', async () => {
                  const r = await call<Load>('load')
                  if (r.book) {
                    setVersions(r.versions)
                    reset(r.book, false)
                    setTab('访谈协同')
                  }
                })
              }
            />
          </Suspense>
        )}
        {tab === '版本记录' && (
          <div className="mp-scroll">
            <MappingVersions
              project={state.project}
              versions={versions}
              restore={restore}
              changed={setVersions}
            />
          </div>
        )}
        {tab === '源表联调' && (
          <Suspense fallback={<Spinner />}>
            <ExtractDesk
              initial={combined ? { scene: scene?.v[0] || '', date } : undefined}
              state={state}
              versions={versions}
              caseRefresh={caseRefresh}
              dirty={dirty}
              actor={actor}
              archive={() => setDialog('保存版本')}
              request={runLink}
              complete={() => linkRun(undefined)}
              message={message}
              compare={compare}
              test={test}
              edit={editTicket}
              refresh={refresh}
              locate={(p) => {
                const i = book.sheets.findIndex((s) => s.name === p.sheet)
                if (i !== -1) work(i, p.rowNo)
                else message('工作簿中未找到' + p.sheet)
              }}
              design={(id) => {
                selectScene(id)
                setTab('字段设计')
              }}
              setFilter={(s, v) => {
                if (!standard || scenes.rows[s.sourceRow - 1]?.[0]?.trim() !== s.id) {
                  message('场景编号或行号发生变化，请刷新工作簿')
                  return
                }
                const sheets = book.sheets.slice()
                const rows = scenes.rows.slice()
                const row = rows[s.sourceRow - 1].slice()
                while (row.length < 4) row.push('')
                row[3] = v
                rows[s.sourceRow - 1] = row
                sheets[2] = { ...scenes, rows }
                update({ ...book, sheets })
                selectScene(s.id)
                setHint('已更新 ' + s.id + ' 主表条件，保存新版本后生效。')
              }}
            />
          </Suspense>
        )}
        {!['版本记录', '源表联调', '访谈协同', '智能对源', '多场景矩阵', '业务分析', '组合取数'].includes(
          tab,
        ) && (
          <div className="mp-sheets">
            {book.sheets.map((s, i) => (
              <button key={i} className={tab === '工作簿' && i === sheet ? 'on' : ''} onClick={() => work(i)}>
                <Table2 size={14} />
                {s.name}
              </button>
            ))}
          </div>
        )}
      </div>
      {busy && (
        <div className="mp-busy">
          <Spinner />
          {busy}…
        </div>
      )}
      {creating && (
        <Overlay
          title={creating}
          onClose={() => create('')}
          footer={
            <button
              className="primary"
              disabled={
                !scenario.trim() ||
                (creating === '新增目标表' &&
                  (!physical.trim() ||
                    !subject.trim() ||
                    items(tables).some((t) => t.v[1].toLowerCase() === physical.trim().toLowerCase())))
              }
              onClick={newGroup}
            >
              确认新增
            </button>
          }
        >
          {creating === '新增目标表' ? (
            <>
              <label className="field">
                目标表中文名
                <input value={subject} onChange={(e) => subjectName(e.target.value)} />
              </label>
              <label className="field">
                物理表名（不可重复）
                <input value={physical} onChange={(e) => physicalName(e.target.value)} />
              </label>
            </>
          ) : (
            <div className="hint">将沿用「{table?.v[2]}」的目标字段，另建一组取数配置。</div>
          )}
          <label className="field">
            取数场景名称
            <input value={scenario} onChange={(e) => scenarioName(e.target.value)} />
          </label>
        </Overlay>
      )}
      {dialog && (
        <Overlay
          title={dialog}
          onClose={() => setDialog('')}
          footer={
            <>
              <button className="secondary" onClick={() => setDialog('')}>
                取消
              </button>
              {dialog === '保存版本' ? (
                <button className="primary" disabled={!!busy} onClick={save}>
                  {busy || '确认保存'}
                </button>
              ) : (
                <button
                  className="primary"
                  disabled={
                    !selectedRules.length || !Number.isInteger(+count) || +count < 1 || +count > 500 || !date
                  }
                  onClick={execute}
                >
                  运行 {selectedRules.length} 个字段
                </button>
              )}
            </>
          }
        >
          {dialog === '保存版本' ? (
            <>
              <label className="field">
                工作簿名称
                <input
                  value={book.name}
                  onChange={(e) => {
                    setBook({ ...book, name: e.target.value })
                    mark(true)
                  }}
                />
              </label>
              <label className="field">
                变更说明
                <input
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  maxLength={160}
                  placeholder="本次调整的字段和取数口径"
                />
              </label>
            </>
          ) : (
            <>
              <div className="hint">
                {scene?.v[2]} · 仅验证字段投影。{canonical.length - eligible}{' '}
                个待完善字段和书面过滤条件不执行。源类型缺失时按目标类型和规则推断。
              </div>
              <label className="field">
                每表造数行数
                <input
                  type="number"
                  value={count}
                  min="1"
                  max="500"
                  onChange={(e) => setCount(e.target.value)}
                />
              </label>
              <label className="mp-option">
                <input
                  type="checkbox"
                  disabled={!requiredCount}
                  checked={next && !!requiredCount}
                  onChange={(e) => setNext(e.target.checked)}
                />
                继续监管数据测试（生成 {Math.min(48, requiredCount)} 条必填规则，最多 48 条）
              </label>
              {canonical.map((c) => (
                <label className="mp-option" key={c.row.rowNo}>
                  <input
                    type="checkbox"
                    disabled={!check?.eligible.includes(c.row.rowNo)}
                    checked={selectedRules.includes(c.row.rowNo)}
                    onChange={(e) =>
                      setSelectedRules(
                        e.target.checked
                          ? [...selectedRules, c.row.rowNo]
                          : selectedRules.filter((n) => n !== c.row.rowNo),
                      )
                    }
                  />
                  {c.row.targetName} · {c.row.targetField}
                  <small>{c.row.rule || '待完善'}</small>
                </label>
              ))}
            </>
          )}
          {error && <div className="form-error">{error}</div>}
        </Overlay>
      )}
    </section>
  )
}
