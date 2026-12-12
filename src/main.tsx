import { useEffect, useRef, useState } from 'react'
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
  Download,
  FileText,
  FlaskConical,
  Folder,
  FolderClosed,
  House,
  Layers3,
  Menu,
  Paperclip,
  Plus,
  Rocket,
  Search,
  Server,
  Settings,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react'
import {
  agents,
  api,
  download,
  filename,
  formatTime,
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
import { Empty, Filter, Grid, GroupList, Icon, Overlay, Spinner, Status, TaskTable } from './common'
import { bindInputs, Run } from './Run'
import { Result } from './Result'
import './style.css'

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
const pages = ['工作台', '任务中心', '项目文件', ...Object.keys(groups)]
const intro: Record<string, string> = {
  法规与需求: '从发文原文定位要求，结合数据字典确认来源字段和转换口径。',
  'ETL 开发': '根据 IT-Mapping 生成 SQL，在独立数据库中造数、执行并验证。',
  数据测试: '检查必填、唯一性、金额与日期等规则，定位异常记录。',
  数据比对: '从报表汇总下钻到逐笔明细，追踪源字段和映射差异。',
  合规校验: '核对合规清单，按报告日、机构与币种检查跨制度一致性。',
  项目交付: '汇总实施记录和待处理问题，生成可编辑的交付文档与项目周报。',
  应用部署: '在本地沙箱验证演示应用，或对已登记的 SSH 环境进行发布预检。',
}
const includes = (q: string, ...fields: string[]) =>
  fields.join(' ').toLowerCase().includes(q.trim().toLowerCase())
function App() {
  const [state, setState] = useState<State>()
  const [page, setPage] = useState('工作台')
  const [collapsed, setCollapsed] = useState(false)
  const [mobileNav, setMobileNav] = useState(false)
  const [modal, setModal] = useState('')
  const [popup, setPopup] = useState('')
  const [prompt, setPrompt] = useState('')
  const [files, setFiles] = useState<Attach[]>([])
  const [agent, setAgent] = useState<Kind>()
  const [planning, setPlanning] = useState(false)
  const [draft, setDraft] = useState<Draft>()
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
  const running = state?.tasks.some((t) => t.status === 'running')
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
    if (planning) {
      planRequest.current++
      setPlanning(false)
    }
    close()
    setPage(key)
    setStatus('')
    setQuery('')
    window.scrollTo(0, 0)
  }
  async function load(id: string) {
    const token = ++req.current
    try {
      const result = await api<State>('state?project=' + encodeURIComponent(id))
      if (token !== req.current) return
      localStorage.setItem('project', result.project)
      setState(result)
      setError('')
    } catch (e) {
      if (token === req.current) setError((e as Error).message)
    }
  }
  async function refresh() {
    const tasks = await api<Task[]>('tasks?project=' + encodeURIComponent(project))
    setState((s) => (s && s.project === project ? { ...s, tasks } : s))
  }
  useEffect(() => {
    void load(project)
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
    resetPrompt()
    setDraft(undefined)
    setProjectName('')
    goto('工作台')
    await load(id)
  }
  function open(id: string) {
    setSelected(id)
    show('详情')
  }
  function choose(kind: Kind) {
    prepare({ kinds: [kind], mode: '指定智能体', values: {} }, false)
  }
  function prepare(plan: Plan, fromPrompt: boolean) {
    if (!state) return
    const materials = fromPrompt ? files : []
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
    const job = initialJob(state.templates, k, d.payload)
    if ((d.kind === 'test' && k === 'compliance') || k === 'delivery')
      Object.assign(
        job.payload,
        k === 'delivery'
          ? { owner: name }
          : { rules: state.templates.compliance.find((f) => f.key === 'rules')!.value },
      )
    if (k === 'test' && d.result.generatedData) job.payload.data = d.result.generatedData
    const same = k === d.kind
    setDraft({
      jobs: [job],
      mode: '关联任务 · ' + d.agent,
      files: [],
      title: same ? d.title : agents[k][0],
      prompt: same ? d.prompt : '',
    })
    show('执行')
  }
  async function send() {
    if (planning || reading) return
    if (agent) return prepare({ kinds: [agent], mode: '指定智能体', values: {} }, true)
    if (!prompt.trim()) {
      return show('选择智能体')
    }
    const current = ++planRequest.current
    setPlanning(true)
    setPopup('')
    try {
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
  const queue = state.tasks.filter((t) => t.status === 'waiting' || t.status === 'failed')
  const scoped = groups[page] || kinds
  const rows = state.tasks.filter(
    (t) =>
      scoped.includes(t.kind) &&
      (!status || t.status === status) &&
      includes(query, t.title, t.agent, t.filename),
  )
  const filterTasks = (
    <div className="filters">
      <Filter value={query} change={setQuery} />
      <select aria-label="筛选任务状态" value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">全部状态</option>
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
      </button>
    )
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
  const foundTasks = (modal === '搜索' ? state.tasks : queue).filter((t) =>
    includes(search, t.title, t.agent, t.filename),
  )
  return (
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
          {pages.slice(0, 3).map(nav)}
          <div className="nav-divider">
            <span>实施空间</span>
            <i />
          </div>
          {pages.slice(3).map((p, i) => nav(p, i + 3))}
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
                <button className="link" onClick={() => show('新建项目')}>
                  <Plus size={16} />
                  新建项目
                </button>
              </div>
            )}
          </div>
          <button className="search-btn" onClick={() => show('搜索')} aria-label="搜索任务、文件">
            <Search size={18} />
            <span>搜索任务、文件</span>
            <kbd>⌘ K</kbd>
          </button>
          <button aria-label="通知中心" className="icon-btn bell" onClick={() => show('通知中心')}>
            <Bell size={21} />
            {queue.length > 0 && <i />}
          </button>
          <i className="sep" />
          <button className="profile" onClick={() => show('系统设置')}>
            <span>{name.charAt(0)}</span>
            <strong>{name}</strong>
          </button>
        </header>
        <main>
          {error && !modal && (
            <div className="form-error">
              {error}
              <button className="link" onClick={() => load(project)}>
                重新连接
              </button>
            </div>
          )}
          {page === '工作台' ? (
            <>
              <section className="hero">
                <div className="art" />
                <div className="hero-inner">
                  <h1>监管报送实施工作台</h1>
                  <p>从监管解读到应用部署，AI 智能体协同完成项目实施。</p>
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
                            : '描述任务，或输入 / 选择智能体…'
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
                        title="支持 DOCX、XLSX、CSV、TXT 和 Markdown，办公文件将交由服务端沙箱解析"
                      >
                        <Paperclip size={18} />
                        添加附件
                        <input
                          type="file"
                          multiple
                          disabled={planning || reading}
                          accept={inputTypes}
                          onChange={async (e) => {
                            const added = Array.from(e.target.files || [])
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
                </div>
              </section>
              <div className="section-title agent-heading">
                <h2>场景智能体</h2>
                <button className="link" onClick={() => goto('全部智能体')}>
                  全部智能体 <ArrowRight size={16} />
                </button>
              </div>
              <Grid list={kinds.slice(0, 8)} choose={choose} />
              {table(true)}
            </>
          ) : (
            <>
              <div className="page-title">
                <h1>{page}</h1>
                {page === '任务中心' && (
                  <button className="primary" onClick={() => show('新建任务')}>
                    <Plus size={18} />
                    新建任务
                  </button>
                )}
              </div>
              {page === '项目文件' ? (
                <>
                  <div className="section-title">
                    <p className="sub">共 {outputs.length} 份成果文件</p>
                    <Filter value={query} change={setQuery} placeholder="搜索文件或任务名称" />
                  </div>
                  <section className="card files">
                    {outputs.length ? (
                      outputs.map(({ t, ext, file }) => (
                        <div className="file-row" key={t.id + ext}>
                          <button onClick={() => open(t.id)}>
                            <Icon kind={t.kind} />
                            <div>
                              <strong>{file}</strong>
                              <small>{t.title}</small>
                            </div>
                          </button>
                          <time>{formatTime(t.created)}</time>
                          <button
                            className="link"
                            onClick={() =>
                              getTask(t)
                                .then((d) => download(d, ext))
                                .catch((e) => message(e.message))
                            }
                          >
                            <Download size={17} />
                            下载
                          </button>
                        </div>
                      ))
                    ) : (
                      <Empty>未找到项目成果</Empty>
                    )}
                  </section>
                </>
              ) : page === '全部智能体' ? (
                <>
                  {Object.entries(groups).map(([group, list]) => (
                    <section className="agent-section" key={group}>
                      <h3>{group}</h3>
                      <Grid list={list} choose={choose} />
                    </section>
                  ))}
                </>
              ) : (
                <>
                  {page !== '任务中心' && (
                    <>
                      <p className="sub">{intro[page]}</p>
                      <Grid list={scoped} choose={choose} />
                    </>
                  )}
                  <div className="section-title task-heading">
                    {page !== '任务中心' && <h2>执行记录</h2>}
                    {filterTasks}
                  </div>
                  {table(false)}
                </>
              )}
            </>
          )}
        </main>
      </div>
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
        />
      )}
      {['新建任务', '选择智能体', '搜索', '通知中心'].includes(modal) && (
        <Overlay title={modal} onClose={close}>
          {modal !== '通知中心' && (
            <Filter
              value={search}
              change={setSearch}
              placeholder={modal === '搜索' ? '搜索任务、文件、智能体' : '搜索智能体'}
            />
          )}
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
          {(modal === '搜索' || modal === '通知中心') && (
            <div className="choice-list">
              <h3>{modal === '搜索' ? '任务与文件' : '待处理任务'}</h3>
              {foundTasks.map((t) => (
                <button key={t.id} onClick={() => open(t.id)}>
                  <FileText size={18} />
                  <div>
                    <strong>{t.title}</strong>
                    <small>{t.filename || t.summary}</small>
                  </div>
                  <Status value={t.status} />
                </button>
              ))}
              {!foundTasks.length && (
                <Empty>{modal === '通知中心' ? '没有待处理的任务' : '没有匹配的任务或文件'}</Empty>
              )}
            </div>
          )}
          {modal !== '通知中心' && (
            <>
              {modal === '搜索' && <h3>场景智能体</h3>}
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
            </>
          )}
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
            <p className="sub">项目分别保存任务、成果文件和沙箱应用版本。</p>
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
                setName(editedName.trim())
                localStorage.setItem('displayName', editedName.trim())
                close()
                message('已保存设置')
              }}
            >
              保存设置
            </button>
          }
        >
          <label className="field">
            <strong>显示名称</strong>
            <input maxLength={12} value={editedName} onChange={(e) => setEditedName(e.target.value)} />
            <small>用作交付文档与周报的默认编制人</small>
          </label>
          <label className="switch-row">
            <span>
              <strong>本地模型规划与复核</strong>
              <small>{state.model.available ? state.model.model : state.model.reason}</small>
            </span>
            <input type="checkbox" checked={editedModel} onChange={(e) => setEditedModel(e.target.checked)} />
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
            <button className="secondary" onClick={() => load(project)}>
              刷新状态
            </button>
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
              ['执行环境', 'Python · SQLite 内存库'],
              ['远程发布', 'SSH 本地预检后人工确认'],
            ].map(([l, v]) => (
              <div key={l}>
                <dt>{l}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
          <p className="sub">
            支持 DOCX、XLSX、CSV 与 UTF-8 文本材料。项目文件及输入快照保存在服务端，未接入银行生产库。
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
  )
}
createRoot(document.getElementById('root')!).render(<App />)
