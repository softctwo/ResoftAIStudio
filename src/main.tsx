import { SourceNotice } from './SourceNotice'
import { useEffect, useRef, useState, lazy, Suspense } from 'react'
import { isPdf } from './notice'
import { ReadNotice } from './NoticeLink'
import { mappingTests } from './mappingTests'
import { queryAssistant, type Answer, type Ask, type Destination } from './assistant'
import type { Request as QualityRequest } from './quality'
import { Overview, ModuleDesk } from './Project'
import { CaseDesk, CaseForm } from './Cases'
import { PublishForm, Library, type Publish } from './Knowledge'
import type { BatchPreset } from './batch'
import { Worklist, useBadge, type Target } from './Worklist'
import { Team, TeamLogin, logout } from './Team'
import { AccessContext } from './Access'
import type { Ticket, Values, Job } from './domain'
import { CircleAlert, LibraryBig, ListTodo, ListChecks, FileSearch2, BookOpenCheck } from 'lucide-react'
import { createRoot } from 'react-dom/client'
import {
  ArrowRight,
  ArrowUp,
  Bell,
  BookOpen,
  Box,
  Check,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  ClipboardList,
  CodeXml,
  FlaskConical,
  Folder,
  FolderClosed,
  GitCompareArrows,
  House,
  Layers3,
  MessagesSquare,
  Menu,
  Paperclip,
  Plus,
  Rocket,
  Search,
  Server,
  Settings,
  ShieldCheck,
  Cpu,
  Sparkles,
  UsersRound,
  X,
} from 'lucide-react'
import {
  agents,
  api,
  download,
  filename,
  getTask,
  groups,
  initialJob,
  inputTypes,
  kinds,
  readFile,
  statuses,
  type Attach,
  type Details,
  type Draft,
  type Ext,
  type Kind,
  type Plan,
  type State,
  type Task,
} from './domain'
import { Empty, Filter, Grid, GroupList, Overlay, Spinner, TaskTable } from './common'
import { bindInputs, Run } from './Run'
import { Result } from './Result'
import './batches.css'
import './style.css'
import './studio.css'

const LedgerDesk = lazy(() => import('./LedgerDesk'))
const DeltaDesk = lazy(() => import('./DeltaDesk'))
const RuleDesk = lazy(() => import('./RuleDesk'))
const MeetingDesk = lazy(() => import('./MeetingDesk'))
const ModelDesk = lazy(() => import('./ModelDesk'))
const StandardsDesk = lazy(() => import('./StandardsDesk'))
const RegimeDesk = lazy(() => import('./RegimeDesk'))
const VaultDesk = lazy(() => import('./VaultDesk'))
const ReleaseDesk = lazy(() => import('./ReleaseDesk'))
const Assets = lazy(async () => ({ default: (await import('./Assets')).Assets }))
const ProductDesk = lazy(async () => ({ default: (await import('./ProductDesk')).ProductDesk }))
const AssistantDesk = lazy(() => import('./AssistantDesk'))
const Batches = lazy(async () => ({ default: (await import('./Batches')).Batches }))
const Mapping = lazy(async () => ({ default: (await import('./Mapping')).Mapping }))

const navIcons = [
  House,
  ClipboardList,
  Folder,
  BookOpen,
  CodeXml,
  FlaskConical,
  Layers3,
  ShieldCheck,
  Box,
  Rocket,
]
const pages = [
  '工作台',
  '任务中心',
  '项目资产',
  ...Object.keys(groups),
  '问题台账',
  '交付经验库',
  '产品需求池',
]
navIcons.push(CircleAlert, LibraryBig, ListTodo, GitCompareArrows)
navIcons.push(UsersRound, MessagesSquare, ListChecks, FileSearch2, BookOpenCheck, Cpu)
const includes = (q: string, ...fields: string[]) =>
  fields.join(' ').toLowerCase().includes(q.trim().toLowerCase())
function App() {
  const [state, setState] = useState<State>()
  const [login, lock] = useState(false)
  const [ticket, setTicket] = useState<Partial<Ticket>>({})
  const [publication, publish] = useState<Publish>({})
  const [libraryRevision, bump] = useState(0)
  const [ledgerMounted, showLedger] = useState(false)
  const [ledgerDirty, markLedger] = useState(false)
  const [ledgerFocus, pickLedger] = useState<import('./ledgers').Link>()
  function ledgerLink(link: import('./ledgers').Link) {
    goto('补录台账')
    pickLedger(link)
  }
  const [deltaMounted, showDelta] = useState(false)
  const [deltaDirty, markDelta] = useState(false)
  const [deltaFocus, chooseDelta] = useState<import('./deltas').Origin>()
  function deltaLink(link: import('./deltas').Origin) {
    goto('差异调查')
    chooseDelta(link)
  }
  const [ruleMounted, showRule] = useState(false)
  const [ruleDirty, markRule] = useState(false)
  const [ruleFocus, setRuleFocus] = useState<{ id?: string; asset?: string }>()
  function ruleLink(link: { id?: string; asset?: string }) {
    goto('质量规则')
    setRuleFocus(link)
  }
  const [meetingFocus, pickMeeting] = useState<{ id: string; brief?: boolean }>()
  const [meetingMounted, showMeeting] = useState(false)
  const [meetingDirty, markMeeting] = useState(false)
  const [mappingMounted, mount] = useState(false)
  const [mappingKey, remountMapping] = useState(0)
  const [standardLink, setStandardLink] = useState<{ id: string; review: boolean }>()
  const standards = () => {
    setStandardLink(undefined)
    show('标准接口库')
  }
  const regimes = () => show('监管口径')
  const [dirty, setDirty] = useState(false)
  const [batchRequest, sendBatch] = useState<{
    id?: string
    files?: File[]
    preset?: BatchPreset
    rerun?: string
  }>()
  const [releaseFocus, beginRelease] = useState('')
  const [qualityFocus, sendQuality] = useState<QualityRequest>()
  const [qualityKey, bumpQuality] = useState(0)
  const [caseRefresh, updatedIssue] = useState(0)
  const [request, sendMapping] = useState<{
    files?: File[]
    version?: number
    extractId?: string
    interviewId?: string
    sourceDesign?: boolean
    location?: { sheet: string; row?: number }
  }>()
  const [page, setPage] = useState('工作台')
  const [collapsed, setCollapsed] = useState(false)
  const [mobileNav, setMobileNav] = useState(false)
  const [modal, setModal] = useState('')
  const [focus, locate] = useState<Target>()
  const badge = useBadge(state, page, modal, login)
  const [popup, setPopup] = useState('')
  const [assessment, displayAnswer] = useState<{ answer: Answer; request: Ask }>()
  const [prompt, setPrompt] = useState('')
  const [files, setFiles] = useState<Attach[]>([])
  const [agent, setAgent] = useState<Kind>()
  const [planning, setPlanning] = useState(false)
  const [draft, setDraft] = useState<Draft>()
  const [pdfInput, readNotice] = useState<{ file: File; fromHome?: boolean }>()
  const [selected, setSelected] = useState('')
  const [status, setStatus] = useState('')
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [projectName, setProjectName] = useState('')
  const [name, setName] = useState(localStorage.getItem('displayName') || '陈明')
  const [editedName, setEditedName] = useState(name)
  const [editedModel, setEditedModel] = useState(false)
  const [reading, setReading] = useState(false)
  const [modelOn, setModelOn] = useState(localStorage.getItem('model') !== 'off')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const msgTimer = useRef(0)
  const promptRef = useRef<HTMLTextAreaElement>(null)
  const req = useRef(0)
  const planRequest = useRef(0)
  const project = state?.project || localStorage.getItem('project') || 'huadong'
  const model = !!(modelOn && state?.model.available)
  const running = state?.tasks.some((t) => t.status === 'running') || !!state?.batchStats?.running
  function message(s: string) {
    setNotice(s)
    window.clearTimeout(msgTimer.current)
    msgTimer.current = window.setTimeout(() => setNotice(''), 4000)
  }
  const close = () => {
    setModal('')
    setPopup('')
    setMobileNav(false)
    setError('')
  }
  function show(key: string) {
    if (planning) {
      planRequest.current++
      setPlanning(false)
    }
    close()
    setSearch('')
    setModal(key)
    setEditedName(name)
    setEditedModel(modelOn)
  }
  function goto(key: string) {
    locate(undefined)
    sendQuality(undefined)
    beginRelease('')
    if (planning) {
      planRequest.current++
      setPlanning(false)
    }
    close()
    if (key === '补录台账') showLedger(true)
    if (key === '差异调查') showDelta(true)
    if (key === '质量规则') showRule(true)
    if (key === '需求访谈') showMeeting(true)
    if (key === 'ETL 开发') mount(true)
    setPage(key === '待处理任务' ? '任务中心' : key)
    setStatus(key === '待处理任务' ? 'open' : '')
    setQuery('')
    window.scrollTo(0, 0)
  }
  async function load(id: string) {
    const token = ++req.current
    try {
      const result = await api<State>('state?project=' + encodeURIComponent(id))
      if (token !== req.current) return
      localStorage.setItem('project', result.project)
      if (result.session?.team && result.session.name) setName(result.session.name)
      setState(result)
      setError('')
    } catch (e) {
      if (token === req.current) setError((e as Error).message)
    }
  }
  async function refresh() {
    const [tasks, issueState] = await Promise.all([
      api<Task[]>('tasks?project=' + encodeURIComponent(project)),
      api<Pick<State, 'cases' | 'caseStats' | 'batchStats'>>('cases?project=' + encodeURIComponent(project)),
    ])
    setState((s) => (s && s.project === project ? { ...s, tasks, ...issueState } : s))
  }
  useEffect(() => {
    const expire = () => lock(true)
    window.addEventListener('regpilot-login', expire)
    void load(project)
    return () => window.removeEventListener('regpilot-login', expire)
  }, [])
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => refresh().catch(() => message('连接中断，正在重试')), 1100)
    return () => window.clearInterval(timer)
  }, [project, running])
  useEffect(() => {
    function keyboard(e: KeyboardEvent) {
      if (
        (e.metaKey || e.ctrlKey) &&
        e.key.toLowerCase() === 'k' &&
        !document.querySelector('dialog[open]')
      ) {
        e.preventDefault()
        show('搜索')
      }
      if (e.key === 'Escape') {
        setPopup('')
        setMobileNav(false)
      }
    }
    function outside(e: MouseEvent) {
      if (!(e.target as Element).closest('.has-pop')) setPopup('')
    }
    window.addEventListener('keydown', keyboard)
    window.addEventListener('click', outside)
    return () => {
      window.removeEventListener('keydown', keyboard)
      window.removeEventListener('click', outside)
    }
  }, [])
  function resetPrompt() {
    planRequest.current++
    setPlanning(false)
    setPrompt('')
    setFiles([])
    setAgent(undefined)
  }
  async function switchProject(id: string) {
    if (
      (dirty || meetingDirty || ruleDirty || deltaDirty || ledgerDirty) &&
      !window.confirm('切换项目将丢弃尚未保存的访谈、规则、调查、台账或工作簿修改。')
    )
      return
    markLedger(false)
    showLedger(false)
    pickLedger(undefined)
    markDelta(false)
    showDelta(false)
    chooseDelta(undefined)
    markRule(false)
    showRule(false)
    setRuleFocus(undefined)
    showMeeting(false)
    pickMeeting(undefined)
    markMeeting(false)
    setDirty(false)
    mount(false)
    sendMapping(undefined)
    sendBatch(undefined)
    resetPrompt()
    setDraft(undefined)
    readNotice(undefined)
    displayAnswer(undefined)
    setProjectName('')
    goto('工作台')
    await load(id)
  }
  function open(id: string) {
    setSelected(id)
    show('详情')
  }
  function edit(item: Partial<Ticket>) {
    setTicket(item)
    show('问题详情')
  }
  function share(item: Publish) {
    publish(item)
    show('发布知识')
  }
  function flow(ks: Kind[], title: string, values: Values = {}) {
    if (!state) return
    const jobs = ks.map((k) => initialJob(state.templates, k, values))
    setDraft({ jobs, mode: '项目工作流', title, prompt: '', files: [] })
    show('执行')
  }
  async function launch(jobs: Job[], title: string) {
    try {
      const data = await api<{ ids: string[] }>('run', {
        jobs,
        project,
        title,
        model,
        prompt: '按当前工作簿字段映射生成并在隔离沙箱内验证',
      })
      await refresh()
      open(data.ids[0])
    } catch (e) {
      message((e as Error).message)
    }
  }
  function choose(kind: Kind) {
    if (kind === 'etl') return goto('ETL 开发')
    prepare({ kinds: [kind], mode: '指定智能体', values: {} }, false)
  }
  function prepare(plan: Plan, fromPrompt: boolean) {
    if (!state) return
    const materials = fromPrompt ? files : []
    if (plan.kinds.length === 1 && plan.kinds[0] === 'etl' && !materials.length && !plan.values.count) {
      goto('ETL 开发')
      return
    }
    const jobs = plan.kinds.map((k) => {
      const job = initialJob(state.templates, k, plan.values)
      if ('owner' in job.payload) job.payload.owner = name
      return job
    })
    bindInputs(jobs, materials)
    const instruction = fromPrompt ? prompt.trim() : ''
    if (/^etl$/i.test(jobs[0].kind)) {
      const count = instruction.match(/(\d+)\s*(?:行|条|笔)/)
      if (count) jobs[0].payload.count = count[1]
    }
    if (instruction && jobs[0].kind === 'policy' && !materials.length && instruction.includes('\n')) {
      jobs[0].payload.document = instruction.substring(instruction.indexOf('\n') + 1)
    }
    setDraft({
      jobs,
      files: materials,
      mode: plan.mode,
      prompt: instruction,
      title: instruction.split('\n')[0].slice(0, 85) || agents[jobs[0].kind][0],
    })
    show('执行')
  }
  function reuse(d: Details, k: Kind) {
    if (!state) return
    if (d.releaseId) {
      goto('应用部署')
      beginRelease(d.id)
      bumpQuality((v) => v + 1)
      return
    }
    if (d.payload.matrixId && d.kind === 'cross') {
      goto('合规校验')
      sendQuality({ id: d.id, matrix: true })
      bumpQuality((v) => v + 1)
      return
    }
    if (d.payload.martId && d.kind === 'test') {
      goto('数据测试')
      sendQuality({ id: d.id, mart: true })
      bumpQuality((v) => v + 1)
      return
    }
    if (d.payload.qualityId && (d.kind === 'test' || d.kind === 'compliance')) {
      goto(d.kind === 'test' ? '数据测试' : '合规校验')
      sendQuality({ id: d.id })
      bumpQuality((v) => v + 1)
      return
    }
    if (d.kind === 'etl' && d.payload.extractId) {
      sendMapping({ extractId: d.id })
      goto('ETL 开发')
      return
    }
    if (k === 'etl' && d.payload.mapping?.startsWith('{')) {
      const prev = JSON.parse(d.payload.mapping)
      if (prev.format === 'mapping-v1') {
        setDraft({
          jobs: [{ kind: k, payload: d.payload }],
          title: d.title,
          prompt: d.prompt,
          mode: '复用工作簿快照',
          files: [],
        })
        show('执行')
        return
      }
    }
    const job = initialJob(state.templates, k, d.payload)
    if (k === 'test' && d.payload.mapping?.startsWith('{')) {
      try {
        job.payload.rules = mappingTests(d.payload.mapping)
      } catch {
        message('无法读取映射快照，请检查输入')
      }
    }
    if ((d.kind === 'test' && k === 'compliance') || k === 'delivery')
      Object.assign(
        job.payload,
        k === 'delivery'
          ? { owner: name }
          : { rules: state.templates.compliance.find((f) => f.key === 'rules')!.value },
      )
    if (k === 'test' && d.result.generatedData) job.payload.data = d.result.generatedData
    if (d.pdfSource && job.payload.document === d.payload.document) job.pdfSource = d.pdfSource
    const same = k === d.kind
    job.origins = d.origins?.filter(
      (t) => job.payload[t.field] && job.payload[t.field] === d.payload[t.field],
    )
    setDraft({
      jobs: [job],
      mode: '关联任务 · ' + d.agent,
      files: [],
      title: same ? d.title : agents[k][0],
      prompt: same ? d.prompt : '',
    })
    show('执行')
  }
  async function examine(request: Ask, session: number) {
    const answer = await queryAssistant(project, name, model, request)
    if (session !== planRequest.current) return true
    if (!answer) return false
    displayAnswer({ answer, request })
    if (request.prompt) setPrompt('')
    show('项目研判')
    return true
  }
  async function brief(scope: Ask['scope']) {
    if (planning || reading) return
    const session = ++planRequest.current
    setPlanning(true)
    try {
      await examine({ scope }, session)
    } catch (e) {
      if (session === planRequest.current) message((e as Error).message)
    } finally {
      if (session === planRequest.current) setPlanning(false)
    }
  }
  async function send() {
    if (planning || reading) return
    if (agent) return prepare({ kinds: [agent], mode: '指定智能体', values: {} }, true)
    if (!prompt.trim()) {
      return show('选择智能体')
    }
    const dbx = /^(?:数据库问数|问数|dbx\b)[\s:：,，]*/i
    if (!files.length && dbx.test(prompt.trim())) {
      const question = prompt.trim().replace(dbx, '')
      if (question.length > 240) return message('数据库问题请限制在 240 字以内。')
      resetPrompt()
      goto('数据测试')
      sendQuality({ question })
      bumpQuality((v) => v + 1)
      return
    }
    const current = ++planRequest.current
    setPlanning(true)
    setPopup('')
    try {
      if (!files.length && (await examine({ prompt }, current))) return
      const plan = await api<Plan>('plan', { prompt, model })
      if (current === planRequest.current) prepare(plan, true)
    } catch (err) {
      if (current === planRequest.current) message((err as Error).message)
    } finally {
      if (current === planRequest.current) setPlanning(false)
    }
  }
  async function more(t: Task, action: string) {
    if (action === '查看详情') return open(t.id)
    try {
      const d = await getTask(t)
      if (action === '复用参数') reuse(d, t.kind)
      else download(d, d.result.docxBase64 ? 'word' : 'output')
    } catch (e) {
      message((e as Error).message)
    }
  }
  if (login) return <TeamLogin />
  if (!state)
    return (
      <div className="loading initial">
        {error ? (
          <>
            {error}
            <button className="secondary" onClick={() => load(project)}>
              重新连接
            </button>
          </>
        ) : (
          <>
            <Spinner />
            正在连接服务端沙箱…
          </>
        )}
      </div>
    )
  const current = state.projects.find((p) => p.id === project)!
  const scoped = groups[page] || kinds
  const rows = state.tasks.filter(
    (t) =>
      scoped.includes(t.kind) &&
      (!status || t.status === status || (status === 'open' && ['failed', 'waiting'].includes(t.status))) &&
      includes(query, t.title, t.agent, t.filename),
  )
  const filterTasks = (
    <div className="filters">
      <Filter value={query} change={setQuery} />
      <select aria-label="筛选任务状态" value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">全部状态</option>
        <option value="open">待处理</option>
        {Object.entries(statuses).map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </div>
  )
  const table = (home: boolean) => (
    <TaskTable
      list={home ? rows.slice(0, 4) : rows}
      open={(t) => open(t.id)}
      more={more}
      all={home ? () => goto('任务中心') : undefined}
    />
  )
  const nav = (key: string, i: number) => {
    const Glyph = navIcons[i]
    return (
      <button
        className={'nav-item ' + (page === key ? 'active' : '')}
        key={key}
        title={key}
        onClick={() => goto(key)}
      >
        <Glyph size={19} />
        <span>{key}</span>
        {key === '问题台账' && state.caseStats.total > state.caseStats.closed && (
          <span className="rp-count">{state.caseStats.total - state.caseStats.closed}</span>
        )}
      </button>
    )
  }
  const projectProps = { state, goto, open, choose, flow }
  const repeat = (id: string) => {
    const t = state.tasks.find((t) => t.id === id)
    if (t) void more(t, '复用参数')
  }
  const toggle = (key: string) => setPopup(popup === key ? '' : key)
  const outputs = state.tasks
    .flatMap((t) => {
      const exts: Ext[] = t.filename ? ['output'] : []
      if (t.generated) exts.push('csv')
      if (t.has_word) exts.push('word')
      return exts.map((ext) => ({ t, ext, file: filename(t, ext) }))
    })
    .filter(({ t, file }) => includes(query, file, t.title, t.agent))
  const foundAgents = kinds.filter((k) => includes(search, agents[k][0], agents[k][1]))
  async function followAdvice({ kind, id }: Destination) {
    switch (kind) {
      case 'register':
        return locateTarget({ kind: 'register', id })
      case 'govern-test':
      case 'govern-compliance':
        return locateTarget({ kind: 'govern', id, group: kind === 'govern-test' ? 'test' : 'compliance' })
      case 'rerun':
        sendBatch({ rerun: id })
        return goto('交付批次')
      case 'portfolio':
      case 'schedule':
        return locateTarget({ kind: 'schedule', id: kind === 'portfolio' ? 'portfolio' : id || 'plan' })
      case 'issues':
        return goto('问题台账')
      case 'handover':
        return goto('项目交付')
      case 'dictionary':
        return locateTarget({ kind: 'customer', id })
      case 'report':
        return open(id)
      case 'policy':
        goto('法规与需求')
        locate({ kind: 'requirement', id: '', term: id })
        bump((v) => v + 1)
        return
      case 'ledger':
      case 'delta':
      case 'rulebook':
      case 'meeting':
        return locateTarget({ kind, id })
      case 'source':
        sendMapping({ sourceDesign: true })
        return goto('ETL 开发')
      case 'standard':
        return standards()
      case 'pg':
        return locateTarget({ kind: 'pg', id })
      case 'extract':
      case 'interview':
        sendMapping(kind === 'extract' ? { extractId: id } : { interviewId: id })
        return goto('ETL 开发')
      case 'mapping':
        if (id && !dirty) sendMapping({ version: Number(id) })
        if (dirty) message('当前工作簿有未保存内容，请先核实版本')
        return goto('ETL 开发')
      case 'test':
      case 'compliance':
      case 'cross':
        goto(kind === 'test' ? '数据测试' : '合规校验')
        sendQuality({ id: id || undefined, matrix: kind === 'cross' })
        bumpQuality((v) => v + 1)
        return
      case 'release':
        goto('应用部署')
        beginRelease(id)
        bumpQuality((v) => v + 1)
        return
      case 'batch':
      case 'case':
      case 'diagnosis':
      case 'knowledge':
      case 'product':
      case 'task':
        return locateTarget({ kind, id })
      default:
        throw Error('请从项目工作台核实当前记录')
    }
  }
  async function locateTarget(item: Target) {
    if (item.kind === 'task') return open(item.id)
    if (item.kind === 'govern') {
      goto(item.group === 'compliance' ? '合规校验' : '数据测试')
      sendQuality({ id: item.id, govern: true })
      bumpQuality((v) => v + 1)
      return
    }
    if (item.kind === 'diagnosis') {
      goto('问题台账')
      locate(item)
      bump((n) => n + 1)
      return
    }
    if (item.kind === 'schedule') {
      goto('工作台')
      locate(item)
      bump((v) => v + 1)
      return
    }
    if (item.kind === 'meeting' || item.kind === 'brief') {
      if (item.id || item.kind === 'brief') pickMeeting({ id: item.id, brief: item.kind === 'brief' })
      return goto('需求访谈')
    }
    if (item.kind === 'rulebook') return item.id ? ruleLink({ id: item.id }) : goto('质量规则')
    if (item.kind === 'delta') return item.id ? deltaLink({ id: item.id }) : goto('差异调查')
    if (item.kind === 'ledger') return item.id ? ledgerLink({ id: item.id }) : goto('补录台账')
    if (item.kind === 'dossier' || item.kind === 'register') {
      goto('项目交付')
      bumpQuality((v) => v + 1)
      locate(item)
      return
    }
    if (item.kind === 'standard' || item.kind === 'standardReview') {
      setStandardLink({ id: item.id, review: item.kind === 'standardReview' })
      return show('标准接口库')
    }
    if (item.kind === 'pg') {
      sendMapping({ extractId: 'pg:' + item.id })
      return goto('ETL 开发')
    }
    if (item.kind === 'interview') {
      sendMapping({ interviewId: item.id })
      return goto('ETL 开发')
    }
    if (item.kind === 'requirement') {
      goto('法规与需求')
      bump((v) => v + 1)
      locate(item)
      return
    }
    if (item.kind === 'agent') return choose(item.id as Kind)
    if (item.kind === 'case') {
      const data = await api<Ticket>('case-detail', { project, id: item.id })
      edit(data)
      return
    }
    if (item.kind === 'batch') {
      sendBatch({ id: item.id })
      return goto('交付批次')
    }
    goto(
      item.kind === 'field' || item.kind === 'customer'
        ? '项目资产'
        : item.kind === 'product'
          ? '产品需求池'
          : '交付经验库',
    )
    bump((v) => v + 1)
    locate(item)
  }
  return (
    <AccessContext.Provider value={state.session || { team: false }}>
      <div className={'shell ' + (collapsed ? 'collapsed ' : '') + (mobileNav ? 'mobile-nav' : '')}>
        {mobileNav && (
          <button className="mobile-cover" onClick={() => setMobileNav(false)} aria-label="关闭导航" />
        )}
        <aside>
          <button className="brand" onClick={() => goto('工作台')}>
            <img src="/mark.svg" alt="" />
            <span>RegPilot</span>
          </button>
          <button className="primary new-task" title="新建任务" onClick={() => show('新建任务')}>
            <Plus size={20} />
            <span>新建任务</span>
          </button>
          <nav>
            {nav('工作台', 0)}
            {nav('交付批次', 13)}
            {nav('任务中心', 1)}
            {nav('项目资产', 2)}
            {nav('问题台账', 10)}
            <div className="nav-divider">
              <span>实施空间</span>
              <i />
            </div>
            {nav(pages[3], 3)}
            {nav('需求访谈', 15)}
            {nav(pages[4], 4)}
            {nav('质量规则', 16)}
            {nav(pages[5], 5)}
            {nav(pages[6], 6)}
            {nav('差异调查', 17)}
            {nav('补录台账', 18)}
            {pages.slice(7, 10).map((p, i) => nav(p, i + 7))}
            <div className="nav-divider">
              <span>组织协作</span>
              <i />
            </div>
            {nav('交付经验库', 11)}
            {nav('产品需求池', 12)}
            {nav('团队与审计', 14)}
            {nav('模型与语音', 19)}
          </nav>
          <div className="bottom-nav">
            <button
              className="nav-item"
              title="服务端沙箱"
              onClick={() => {
                show('服务端沙箱')
                void load(project)
              }}
            >
              <i className="online" />
              <span>服务端沙箱</span>
            </button>
            <button className="nav-item" title="系统设置" onClick={() => show('系统设置')}>
              <Settings size={19} />
              <span>系统设置</span>
            </button>
            <SourceNotice />
          </div>
        </aside>
        <div className="workspace">
          <header className="topbar">
            <button
              aria-label="切换导航"
              className="icon-btn menu-btn"
              onClick={() => (window.innerWidth < 901 ? setMobileNav(!mobileNav) : setCollapsed(!collapsed))}
            >
              <Menu size={22} />
            </button>
            <i className="sep" />
            <div className="has-pop project">
              <button className="project-switch" onClick={() => toggle('project')}>
                <FolderClosed size={20} />
                <span>{current.name}</span>
                <ChevronDown size={16} />
              </button>
              {popup === 'project' && (
                <div className="popup project-pop">
                  <small>切换项目</small>
                  {state.projects.map((p) => (
                    <button key={p.id} onClick={() => switchProject(p.id)}>
                      {p.name}
                      {project === p.id && <Check size={16} />}
                    </button>
                  ))}
                  {(!state.session?.team || state.session.admin) && (
                    <button className="link" onClick={() => show('新建项目')}>
                      <Plus size={16} />
                      新建项目
                    </button>
                  )}
                </div>
              )}
            </div>
            <a
              className="ref-open"
              aria-label="专业知识库"
              title="在独立窗口打开专业知识库"
              href={'/references.html#' + encodeURIComponent(project)}
              target="_blank"
              rel="noopener"
            >
              <BookOpenCheck size={17} />
              <span>专业知识库</span>
            </a>
            <button className="search-btn" onClick={() => show('搜索')} aria-label="搜索项目与知识">
              <Search size={18} />
              <span>搜索项目与知识</span>
              <kbd>⌘ K</kbd>
            </button>
            <button aria-label="通知中心" className="icon-btn bell" onClick={() => show('通知中心')}>
              <Bell size={21} />
              {badge && <i />}
            </button>
            <i className="sep" />
            <button className="profile" onClick={() => show('系统设置')}>
              <span>{name.charAt(0)}</span>
              <strong>{name}</strong>
            </button>
          </header>
          <main key={project}>
            <Suspense
              fallback={
                <div role="status" className="hint">
                  <Spinner />
                  正在加载工作区
                </div>
              }
            >
              {error && !modal && (
                <div className="form-error">
                  {error}
                  <button className="link" onClick={() => load(project)}>
                    重新连接
                  </button>
                </div>
              )}
              {ledgerMounted && (
                <div hidden={page !== '补录台账'}>
                  <LedgerDesk
                    project={project}
                    actor={name}
                    model={model}
                    active={page === '补录台账'}
                    focus={ledgerFocus}
                    changed={markLedger}
                    message={message}
                    investigate={(id) => (id ? deltaLink({ id }) : goto('差异调查'))}
                    batch={(preset, id) => {
                      sendBatch({ id, preset })
                      goto('交付批次')
                    }}
                    quality={(source) => {
                      goto('数据测试')
                      sendQuality({ source })
                      bumpQuality((n) => n + 1)
                    }}
                  />
                </div>
              )}
              {deltaMounted && (
                <div hidden={page !== '差异调查'}>
                  <DeltaDesk
                    project={project}
                    actor={name}
                    active={page === '差异调查'}
                    model={model}
                    ledger={ledgerLink}
                    focus={deltaFocus}
                    extract={(extractId) => {
                      sendMapping({ extractId })
                      goto('ETL 开发')
                    }}
                    reuse={(kind, id) => void locateTarget({ kind, id }).catch((e) => message(e.message))}
                    changed={markDelta}
                    message={message}
                    refresh={refresh}
                    issue={(id) => void locateTarget({ kind: 'case', id }).catch((e) => message(e.message))}
                    batch={(id) => {
                      sendBatch(id ? { id } : undefined)
                      goto('交付批次')
                    }}
                  />
                </div>
              )}
              {ruleMounted && (
                <div hidden={page !== '质量规则'}>
                  <RuleDesk
                    project={project}
                    actor={name}
                    active={page === '质量规则'}
                    model={model}
                    focus={ruleFocus}
                    changed={markRule}
                    message={message}
                    sourceTask={(id) => void open(id)}
                    openIssue={(id) =>
                      void locateTarget({ kind: 'case', id }).catch((e) => message(e.message))
                    }
                    test={(request) => {
                      goto('合规校验')
                      sendQuality(request)
                      bumpQuality((v) => v + 1)
                    }}
                  />
                </div>
              )}
              {meetingMounted && (
                <div hidden={page !== '需求访谈'}>
                  <MeetingDesk
                    project={project}
                    name={name}
                    active={page === '需求访谈'}
                    focus={meetingFocus}
                    model={model}
                    message={message}
                    dirty={dirty}
                    changed={markMeeting}
                    refresh={refresh}
                    open={(kind, id = '') => void followAdvice({ kind, id })}
                  />
                </div>
              )}
              {mappingMounted && (
                <div hidden={page !== 'ETL 开发'}>
                  <Mapping
                    customer={() => void locateTarget({ kind: 'customer', id: '' })}
                    standards={standards}
                    regimes={regimes}
                    key={state.project + ':' + mappingKey}
                    actor={name}
                    caseRefresh={caseRefresh}
                    edit={edit}
                    refresh={refresh}
                    test={(source) => {
                      goto('数据测试')
                      sendQuality({ source })
                      bumpQuality((v) => v + 1)
                    }}
                    compare={(preset) => {
                      sendBatch({ preset })
                      goto('交付批次')
                    }}
                    analyze={(mapping, dictionary) =>
                      flow(['metadata'], '工作簿字段影响分析', { mapping, dictionary })
                    }
                    state={state}
                    model={model}
                    message={message}
                    submit={launch}
                    changed={setDirty}
                    request={request}
                    consumed={() => sendMapping(undefined)}
                  />
                </div>
              )}
              {page === '工作台' ? (
                <Overview
                  {...projectProps}
                  workItem={locateTarget}
                  inbox={() => show('通知中心')}
                  key={project}
                  switchProject={switchProject}
                  actor={name}
                  focus={focus?.kind === 'schedule' ? focus.id : undefined}
                  dismiss={() => locate(undefined)}
                  issue={(id) => locateTarget({ kind: 'case', id }).catch((e) => message(e.message))}
                  customer={() => void locateTarget({ kind: 'customer', id: '' })}
                  edit={edit}
                  outputs={outputs.length}
                >
                  <section className="hero">
                    <div className="art" />
                    <div className="hero-inner">
                      <h2>
                        <Sparkles size={19} /> AI 实施助手
                      </h2>
                      <p>{model ? '本地模型 · ' + state.model.model : '内置调度 · 13 个智能体'}</p>
                      <div className="prompt">
                        {files.length > 0 && (
                          <div className="chips">
                            {files.map((f, i) => (
                              <button
                                key={i}
                                disabled={planning || reading}
                                onClick={() => setFiles(files.filter((_, y) => y !== i))}
                              >
                                {f.name}
                                <X size={13} />
                              </button>
                            ))}
                          </div>
                        )}
                        <textarea
                          ref={promptRef}
                          maxLength={1800}
                          disabled={planning || reading}
                          placeholder={
                            reading
                              ? '正在读取附件…'
                              : planning
                                ? '正在分析任务，编排智能体…'
                                : '描述任务、询问项目风险，或输入 / 选择智能体…'
                          }
                          value={prompt}
                          onChange={(e) => {
                            if (e.target.value === '/') show('选择智能体')
                            else setPrompt(e.target.value)
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                              e.preventDefault()
                              void send()
                            }
                          }}
                        />
                        <div className="prompt-actions">
                          <label
                            className="upload"
                            title="PDF 发文在本机核对。支持 DOCX、XLSX、CSV、TXT 和 Markdown"
                          >
                            <Paperclip size={18} />
                            添加附件
                            <input
                              type="file"
                              multiple
                              disabled={planning || reading}
                              accept={inputTypes + ',.pdf'}
                              onChange={async (e) => {
                                const added = Array.from(e.target.files || [])
                                if (added.some(isPdf)) {
                                  e.target.value = ''
                                  if (added.length !== 1 || files.length)
                                    return message('请单独添加一份 PDF 发文，核对后可继续补充字典和映射')
                                  if (agent && agent !== 'policy')
                                    return message('PDF 发文请切换到监管发文解读，或在法规与需求中导入')
                                  readNotice({ file: added[0], fromHome: true })
                                  return
                                }
                                if (
                                  added.length &&
                                  (agent === 'etl' ||
                                    added.some((f) => /mapping|字段映射|映射设计/i.test(f.name))) &&
                                  added.every((f) => /\.(xlsx|csv)$/i.test(f.name))
                                ) {
                                  e.target.value = ''
                                  sendMapping({ files: added })
                                  goto('ETL 开发')
                                  return
                                }
                                if (
                                  added.length > 0 &&
                                  added.length <= 2 &&
                                  added.every((f) => /\.(xlsx|csv|tsv|txt)$/i.test(f.name)) &&
                                  (added.some((f) => f.size > (/\.xlsx$/i.test(f.name) ? 2097152 : 600000)) ||
                                    (added.length === 2 && /交付批次|复测|历史报送核对/.test(prompt)))
                                ) {
                                  e.target.value = ''
                                  sendBatch({ files: added })
                                  goto('交付批次')
                                  return
                                }
                                e.target.value = ''
                                if (added.length + files.length > 4) return message('最多可添加 4 份材料')
                                const turn = planRequest.current
                                setReading(true)
                                try {
                                  const loaded = await Promise.all(added.map(readFile))
                                  if (turn === planRequest.current) setFiles([...files, ...loaded])
                                } catch (err) {
                                  message((err as Error).message)
                                } finally {
                                  setReading(false)
                                }
                              }}
                            />
                          </label>
                          <i className="sep" />
                          <button disabled={planning || reading} onClick={() => show('选择智能体')}>
                            <Sparkles size={19} />
                            {agent ? agents[agent][0] : '智能调度'}
                            <ChevronDown size={15} />
                          </button>
                          <button
                            className="primary send"
                            aria-label="发送任务"
                            disabled={planning || reading}
                            onClick={send}
                          >
                            {planning ? <Spinner /> : <ArrowUp size={23} />}
                          </button>
                        </div>
                      </div>
                      <div className="as-start">
                        <button disabled={planning || reading} onClick={() => brief('overview')}>
                          项目研判
                        </button>
                        <button disabled={planning || reading} onClick={() => brief('delivery')}>
                          交付缺口
                        </button>
                        <button disabled={planning || reading} onClick={() => brief('knowledge')}>
                          经验检索
                        </button>
                        <button disabled={planning || reading} onClick={() => brief('tools')}>
                          实施工具
                        </button>
                      </div>
                    </div>
                  </section>
                </Overview>
              ) : page === '团队与审计' ? (
                <Team state={state} message={message} />
              ) : page === '模型与语音' ? (
                <ModelDesk message={message} />
              ) : page === '交付批次' ? (
                <Batches
                  testWire={(run) => {
                    goto('数据测试')
                    sendQuality({ wire: { run, side: 'left' } })
                    bumpQuality((v) => v + 1)
                  }}
                  investigate={deltaLink}
                  key={project}
                  openCheck={(kind, id) => {
                    goto(kind === 'test' ? '数据测试' : '合规校验')
                    sendQuality({ id, matrix: kind === 'cross' })
                    bumpQuality((v) => v + 1)
                  }}
                  openExtract={(extractId) => {
                    sendMapping({ extractId })
                    goto('ETL 开发')
                  }}
                  project={project}
                  actor={name}
                  message={message}
                  edit={edit}
                  refresh={refresh}
                  model={model}
                  request={batchRequest}
                  consumed={() => sendBatch(undefined)}
                  caseRefresh={caseRefresh}
                />
              ) : page === 'ETL 开发' ||
                page === '需求访谈' ||
                page === '质量规则' ||
                page === '补录台账' ||
                page === '差异调查' ? null : page === '项目资产' ? (
                <Assets
                  key={libraryRevision}
                  focus={focus?.kind === 'field' ? focus : undefined}
                  customerProps={{
                    project,
                    actor: name,
                    dirty,
                    edit,
                    refresh,
                    caseRefresh,
                    message,
                    focus: focus?.kind === 'customer' ? focus : undefined,
                    visit: (version, sheet, row) => {
                      if (dirty) {
                        message('请先保存工作簿修改')
                        return
                      }
                      sendMapping({ version, location: { sheet, row } })
                      goto('ETL 开发')
                    },
                  }}
                  state={state}
                  open={open}
                  workbook={(version) => {
                    sendMapping({ version })
                    goto('ETL 开发')
                  }}
                  reuse={repeat}
                  share={(task) => share({ task })}
                />
              ) : page === '问题台账' ? (
                <CaseDesk
                  meeting={(id) => void followAdvice({ kind: 'meeting', id })}
                  inquiry={deltaLink}
                  key={focus?.kind === 'diagnosis' ? focus.id + libraryRevision : project}
                  focus={focus?.kind === 'diagnosis' ? focus.id : undefined}
                  actor={name}
                  publish={share}
                  message={message}
                  model={model}
                  revision={caseRefresh}
                  changed={(s) => {
                    message(s)
                    void refresh()
                    updatedIssue((n) => n + 1)
                  }}
                  pg={(id) => {
                    sendMapping({ extractId: 'pg:' + id })
                    goto('ETL 开发')
                  }}
                  policy={(ref) =>
                    void locateTarget({
                      kind: 'requirement',
                      id: '',
                      term: ref.current,
                      baseline: ref.baseline,
                      group: ref.group,
                    })
                  }
                  customer={(ref) =>
                    void locateTarget({
                      kind: 'customer',
                      id: ref.id,
                      term: ref.term,
                      removed: ref.status === '移除',
                      collection: ref.collection,
                    })
                  }
                  batch={(id) => {
                    sendBatch({ id })
                    goto('交付批次')
                  }}
                  state={state}
                  open={open}
                  edit={edit}
                  reuse={repeat}
                  share={(t, kind) => share({ ticket: t.id, task: t.task, kind })}
                />
              ) : page === '产品需求池' ? (
                <ProductDesk
                  investigate={(id) => deltaLink({ id })}
                  key={page + libraryRevision}
                  initial={focus?.kind === 'product' ? focus.id : ''}
                  state={state}
                  message={message}
                  edit={share}
                  source={edit}
                  open={open}
                  cases={() => goto('问题台账')}
                  batch={(id) => {
                    sendBatch({ id })
                    goto('交付批次')
                  }}
                />
              ) : page === '交付经验库' ? (
                <Library
                  investigate={(id) => deltaLink({ id })}
                  standards={standards}
                  regimes={regimes}
                  initial={focus?.kind === 'knowledge' ? focus.id : ''}
                  review={focus?.kind === 'review' ? focus.id : ''}
                  key={page + libraryRevision}
                  state={state}
                  message={message}
                  edit={share}
                  open={open}
                  source={edit}
                  apply={(rules) => flow(['test'], '复用公司测试规则', { rules })}
                />
              ) : page === '全部智能体' ? (
                <>
                  <div className="rp-title">
                    <h1>全部智能体</h1>
                  </div>
                  {Object.entries(groups).map(([group, list]) => (
                    <section className="agent-section" key={group}>
                      <h3>{group}</h3>
                      <Grid list={list} choose={choose} />
                    </section>
                  ))}
                </>
              ) : page === '任务中心' ? (
                <>
                  <div className="rp-title">
                    <h1>任务中心</h1>
                    <button className="primary" onClick={() => show('新建任务')}>
                      <Plus size={16} />
                      新建任务
                    </button>
                  </div>
                  <div className="rp-bar">
                    {filterTasks}
                    <small>共 {rows.length} 项任务</small>
                  </div>
                  {table(false)}
                </>
              ) : page === '应用部署' ? (
                <ReleaseDesk
                  key={project + qualityKey}
                  actor={name}
                  project={project}
                  model={model}
                  focus={releaseFocus}
                  changed={() => {
                    refresh().catch((e) => message(e.message))
                  }}
                  visit={(kind, id) => {
                    locateTarget({ kind, id }).catch((e) => message(e.message))
                  }}
                />
              ) : (
                <ModuleDesk
                  readNotice={(file) => readNotice({ file })}
                  key={project + page + (focus?.kind === 'requirement' ? libraryRevision : qualityKey)}
                  dossierProps={
                    page === '项目交付'
                      ? {
                          project,
                          actor: name,
                          model,
                          goto,
                          message,
                          focus: focus?.kind === 'dossier' ? focus.id : undefined,
                          register: focus?.kind === 'register' ? focus.id : undefined,
                          visit: ({ kind, id }) => {
                            switch (kind) {
                              case 'scope':
                                goto('项目交付')
                                break
                              case 'release':
                                goto('应用部署')
                                beginRelease(id)
                                break
                              case 'pg':
                              case 'extract':
                                sendMapping({ extractId: kind === 'pg' ? 'pg:' + id : id })
                                goto('ETL 开发')
                                break
                              case 'mapping':
                                goto('ETL 开发')
                                break
                              case 'test':
                              case 'cross':
                              case 'compliance':
                                goto(kind === 'test' ? '数据测试' : '合规校验')
                                sendQuality({ id, matrix: kind === 'cross' })
                                bumpQuality((v) => v + 1)
                                break
                              case 'policy':
                                void locateTarget({
                                  kind: 'requirement',
                                  id: id.split(':')[1] || '',
                                  term: id.split(':')[0],
                                })
                                break
                              case 'dictionary':
                                void locateTarget({ kind: 'customer', id })
                                break
                              case 'report':
                                void open(id)
                                break
                              default:
                                locateTarget({ kind, id }).catch((e) => message(e.message))
                            }
                          },
                        }
                      : undefined
                  }
                  qualityProps={
                    page === '数据测试' || page === '合规校验'
                      ? {
                          project,
                          actor: name,
                          kind: page === '数据测试' ? 'test' : 'compliance',
                          focus: qualityFocus,
                          investigate: deltaLink,
                          showWire: (id) => {
                            sendBatch({ id })
                            goto('交付批次')
                          },
                          showRulebook: (id) => ruleLink({ id }),
                          model,
                          revision: caseRefresh,
                          open,
                          changed: () => {
                            refresh().catch((e) => message(e.message))
                          },
                          visit: (id) => {
                            locateTarget({ kind: 'case', id }).catch((e) => message(e.message))
                          },
                        }
                      : undefined
                  }
                  {...projectProps}
                  page={page}
                  more={more}
                  traceProps={
                    page === '法规与需求'
                      ? {
                          project,
                          actor: name,
                          tasks: state.tasks,
                          open,
                          model,
                          designRules: (asset) => ruleLink({ asset }),
                          focus: focus?.kind === 'requirement' ? focus : undefined,
                          changed: () => {
                            refresh().catch((e) => message(e.message))
                          },
                          visit: (version, row) => {
                            if (dirty) {
                              message('请先保存工作簿修改')
                              return
                            }
                            sendMapping({ version, location: { sheet: '字段映射', row } })
                            goto('ETL 开发')
                          },
                          follow: async (kind, id) =>
                            locateTarget({
                              kind: kind === 'case' ? 'case' : kind === 'batch' ? 'batch' : 'task',
                              id,
                            }),
                        }
                      : undefined
                  }
                />
              )}
            </Suspense>
          </main>
        </div>
        {modal === '项目研判' && assessment && assessment.answer.project === project && (
          <Suspense fallback={<Spinner />}>
            <AssistantDesk
              initial={assessment.answer}
              request={assessment.request}
              project={project}
              actor={name}
              model={model}
              open={followAdvice}
              close={close}
            />
          </Suspense>
        )}
        {modal === '问题详情' && (
          <CaseForm
            state={state}
            item={ticket}
            actor={name}
            close={close}
            open={open}
            saved={() => {
              close()
              void refresh()
              updatedIssue((n) => n + 1)
              message('问题已保存')
            }}
          />
        )}
        {modal === '发布知识' && (
          <PublishForm
            state={state}
            item={publication}
            close={close}
            saved={(kind, note) => {
              bump((x) => x + 1)
              goto(kind === '产品需求' ? '产品需求池' : '交付经验库')
              message(note)
            }}
          />
        )}
        {pdfInput && (
          <ReadNotice
            file={pdfInput.file}
            close={() => readNotice(undefined)}
            apply={(document, source) => {
              const job = initialJob(state.templates, 'policy', { document, mapping: '', dictionary: '' })
              job.pdfSource = source
              setDraft({
                jobs: [job],
                mode: '原件页码核对',
                prompt: pdfInput.fromHome ? prompt : '',
                title: '发文解读 · ' + source.name.slice(0, -4).slice(0, 60),
                files: [],
              })
              readNotice(undefined)
              show('执行')
            }}
          />
        )}
        {modal === '执行' && draft && (
          <Run
            key={draft.jobs.map((j) => j.kind).join()}
            state={state}
            model={model}
            draft={draft}
            close={close}
            submitted={async (ids) => {
              resetPrompt()
              await refresh()
                .then(() => open(ids[0]))
                .catch(() => {
                  close()
                  message('已提交，请在任务中心检查状态')
                })
            }}
          />
        )}
        {modal === '详情' && (
          <Result
            key={selected}
            selected={selected}
            tasks={state.tasks}
            select={open}
            close={close}
            refresh={refresh}
            reuse={reuse}
            trace={(id) => void locateTarget({ kind: 'requirement', id: '', task: id })}
            createCase={(d, evidence) =>
              edit({ task: d.id, title: d.title.slice(0, 120), evidence: evidence.slice(0, 4000) })
            }
          />
        )}
        {(modal === '通知中心' || modal === '搜索') && (
          <Worklist state={state} inbox={modal === '通知中心'} onSelect={locateTarget} close={close} />
        )}
        {['新建任务', '选择智能体'].includes(modal) && (
          <Overlay title={modal} onClose={close}>
            <Filter value={search} change={setSearch} placeholder="搜索智能体" />
            {modal === '选择智能体' && (
              <button
                className="auto-choose"
                onClick={() => {
                  setAgent(undefined)
                  close()
                  promptRef.current?.focus()
                }}
              >
                <Sparkles size={18} />
                智能调度{!agent && <Check size={17} />}
              </button>
            )}
            {modal === '新建任务' && (
              <button
                className="auto-choose"
                onClick={() => {
                  goto('工作台')
                  resetPrompt()
                  requestAnimationFrame(() => promptRef.current?.focus())
                }}
              >
                <Sparkles size={18} />
                用自然语言描述任务
                <ArrowRight size={16} />
              </button>
            )}
            {!foundAgents.length && <Empty>没有匹配的智能体</Empty>}
            <GroupList
              list={foundAgents}
              choose={(k) => {
                if (modal === '选择智能体') {
                  setAgent(k)
                  close()
                  promptRef.current?.focus()
                } else choose(k)
              }}
            />
          </Overlay>
        )}
        {modal === '新建项目' && (
          <Overlay
            title="新建项目"
            onClose={close}
            footer={
              <button form="project" className="primary">
                创建项目
              </button>
            }
          >
            <form
              id="project"
              onSubmit={async (e) => {
                e.preventDefault()
                try {
                  const { id } = await api<{ id: string }>('projects', { name: projectName })
                  await switchProject(id)
                } catch (err) {
                  setError((err as Error).message)
                }
              }}
            >
              <label className="field">
                <strong>项目名称</strong>
                <input
                  autoFocus
                  required
                  value={projectName}
                  onChange={(e) => setProjectName(e.target.value)}
                  placeholder="输入银行与项目名称"
                  maxLength={50}
                />
              </label>
              <p className="sub">新项目从空白材料开始。导入时请核对项目名称、数据权限与留存范围。</p>
              {error && <div className="form-error">{error}</div>}
            </form>
          </Overlay>
        )}
        {modal === '系统设置' && (
          <Overlay
            title={modal}
            onClose={close}
            footer={
              <button
                className="primary"
                disabled={!editedName.trim()}
                onClick={() => {
                  setModelOn(editedModel)
                  localStorage.setItem('model', editedModel ? 'on' : 'off')
                  if (!state.session?.team) {
                    setName(editedName.trim())
                    localStorage.setItem('displayName', editedName.trim())
                  }
                  close()
                  message('已保存设置')
                }}
              >
                保存设置
              </button>
            }
          >
            <label className="field">
              <strong>{state.session?.team ? '团队成员 · ' + state.session.label : '显示名称'}</strong>
              <input
                disabled={state.session?.team}
                maxLength={12}
                value={editedName}
                onChange={(e) => setEditedName(e.target.value)}
              />
              <small>
                {state.session?.team ? '署名和项目权限由团队管理员分配' : '用作交付文档与周报的默认编制人'}
              </small>
            </label>
            {state.session?.browser && (
              <button className="link" onClick={() => logout().catch((e) => message(e.message))}>
                退出团队登录
              </button>
            )}
            <label className="switch-row">
              <span>
                <strong>本地模型规划与复核</strong>
                <small>{state.model.available ? state.model.model : state.model.reason}</small>
              </span>
              <input
                type="checkbox"
                checked={editedModel}
                onChange={(e) => setEditedModel(e.target.checked)}
              />
            </label>
            <div className="hint">
              <ShieldCheck size={17} />
              模型只在沙箱本机推理。关闭或不可用时，使用内置意图识别与数据工具。监管规则和合规结果均需人工复核。
            </div>
            <button className="link" onClick={() => show('服务端沙箱')}>
              <Server size={17} />
              查看沙箱状态
              <ChevronRight size={16} />
            </button>
          </Overlay>
        )}
        {modal === '监管口径' && (
          <Suspense
            fallback={
              <Overlay title="监管口径" onClose={close}>
                <Spinner />
              </Overlay>
            }
          >
            <RegimeDesk key={project} project={project} close={close} />
          </Suspense>
        )}
        {modal === '标准接口库' && (
          <Suspense
            fallback={
              <Overlay title="标准接口库" onClose={close}>
                <Spinner />
              </Overlay>
            }
          >
            <StandardsDesk
              entry={standardLink}
              key={project}
              project={project}
              actor={name}
              dirty={dirty}
              close={(changed) => {
                if (changed) {
                  sendMapping(undefined)
                  remountMapping((v) => v + 1)
                  void refresh()
                }
                close()
              }}
              openBook={() => {
                if (dirty) return message('请先保存当前工作簿')
                sendMapping(undefined)
                remountMapping((v) => v + 1)
                goto('ETL 开发')
                void refresh()
              }}
            />
          </Suspense>
        )}
        {modal === '备份与恢复' && (
          <Suspense
            fallback={
              <Overlay title="工作区备份与恢复" onClose={close}>
                <Spinner />
              </Overlay>
            }
          >
            <VaultDesk
              close={close}
              unsaved={dirty || meetingDirty || ruleDirty || deltaDirty || ledgerDirty}
            />
          </Suspense>
        )}
        {modal === '服务端沙箱' && (
          <Overlay
            title={
              <>
                <Server size={20} />
                服务端沙箱
              </>
            }
            onClose={close}
            footer={
              <>
                {(!state.session?.team || state.session.admin) && (
                  <button className="secondary" onClick={() => show('备份与恢复')}>
                    备份与恢复
                  </button>
                )}
                {window.regpilotConnections && (
                  <button
                    className="secondary"
                    onClick={async () => {
                      try {
                        const result = await window.regpilotConnections?.open()
                        if (!result?.ok) message(result?.error || '无法打开连接中心')
                      } catch {
                        message('无法打开连接中心，请使用工作空间菜单')
                      }
                    }}
                  >
                    连接中心
                  </button>
                )}
                <button className="secondary" onClick={() => load(project)}>
                  刷新状态
                </button>
              </>
            }
          >
            <div className="hint">
              <CircleCheck size={18} />
              已连接　{location.host}
            </div>
            <dl>
              {[
                ['当前项目', current.name],
                ['项目 ID', current.id],
                ['运行中任务', state.tasks.filter((t) => t.status === 'running').length + ' 项'],
                ['可用工具', kinds.length + ' 个'],
                ['模型服务', model ? state.model.model : '内置意图识别'],
                ['执行环境', 'Python · SQLite 项目库与独立证据库'],
                ['远程发布', 'SSH 本地预检后人工确认'],
              ].map(([l, v]) => (
                <div key={l}>
                  <dt>{l}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
            <p className="sub">
              项目材料、核对文字与输入快照保存在沙箱。PDF 原件由项目组自行保管，未接入银行生产库。
            </p>
            <button className="link" onClick={() => choose('ssh')}>
              进入 SSH 预检 <ArrowRight size={15} />
            </button>
          </Overlay>
        )}
        {notice && (
          <div className="toast" role="status">
            {notice}
          </div>
        )}
      </div>
    </AccessContext.Provider>
  )
}
createRoot(document.getElementById('root')!).render(<App />)
