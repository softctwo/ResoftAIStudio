import { BatchCoverage } from './BatchCoverage'
import { useAccess } from './Access'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import {
  ArrowUpRight,
  ChevronDown,
  CircleAlert,
  ClipboardCheck,
  Copy,
  Download,
  FileArchive,
  FileCheck2,
  FileSpreadsheet,
  Files,
  FolderOpen,
  GitCompareArrows,
  History,
  Layers3,
  ListRestart,
  Plus,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Sheet,
  Rows3,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { formatTime } from './domain'
import {
  batchApi,
  count,
  running,
  sizes,
  statusText,
  type Batch,
  type BatchHead,
  type BatchPreset,
  type BatchesProps,
  type Material,
} from './batch'
import { BatchWizard } from './BatchWizard'
import { filingLabel } from './BatchFiling'
import { Badge, BatchRecords, Analyze, type Focus, type View } from './BatchRecords'
import { Acceptance, Basis, ExportBundle } from './BatchReview'
import './quality.css'

const WireWizard = lazy(() => import('./WireWizard'))
const WireSpecDesk = lazy(() => import('./WireSpecDesk'))
const WirePanel = lazy(() => import('./WirePanel'))
const ReportGrid = lazy(() => import('./MatrixWizard'))
const RerunDesk = lazy(() => import('./RerunDesk'))

function HistoryList({
  items,
  selected,
  open,
  close,
}: {
  items: BatchHead[]
  selected: string
  open: (key: string) => void
  close: () => void
}) {
  const [q, set] = useState('')
  const [only, scope] = useState(false)
  const family = items.find((r) => r.id === selected)?.family
  const found = items.filter(
    (r) =>
      (!only || family === r.family) &&
      [r.name, r.actor, r.date, r.scheme, r.family.slice(0, 8), filingLabel(r)]
        .join(' ')
        .toLowerCase()
        .includes(q.toLowerCase().trim()),
  )
  return (
    <Overlay
      title={
        <>
          <History size={18} />
          批次记录
        </>
      }
      onClose={close}
      size="results"
    >
      <div className="bw">
        <div className="bw-actions">
          <label className="bc-search">
            <Search size={16} />
            <input
              placeholder="查找名称、日期、编号、经办人"
              value={q}
              onChange={(e) => set(e.target.value)}
            />
          </label>
          <label className="bw-check">
            <input type="checkbox" checked={only} onChange={(e) => scope(e.target.checked)} />
            仅看当前批次版本
          </label>
        </div>
        <div className="bc-history">
          {found.map((r) => (
            <button key={r.id} className={r.id === selected ? 'active' : ''} onClick={() => open(r.id)}>
              <Layers3 size={18} />
              <div>
                <b>
                  {r.name} · V{r.revision}
                </b>
                <small>
                  {r.family.slice(0, 8).toUpperCase()} · {r.date} · {r.scheme} · {filingLabel(r)}
                  {!!r.demo && ' · 演练'}
                </small>
              </div>
              <div>
                {r.state === 'ready' ? count(r.diff || 0) + ' 项差异' : r.step}
                <small>
                  {r.actor}　{formatTime(r.created)}
                </small>
              </div>
              <Badge text={statusText(r)} />
              <ArrowUpRight size={15} />
            </button>
          ))}
          {!found.length && <div className="bc-empty-cell">没有符合条件的批次</div>}
        </div>
      </div>
    </Overlay>
  )
}

function Materials({ project, close }: { project: string; close: () => void }) {
  const access = useAccess()
  const [docs, set] = useState<Material[]>()
  const [q, search] = useState('')
  const [error, fail] = useState('')
  const [pending, choose] = useState('')
  useEffect(() => {
    batchApi<{ items: Material[] }>(project, 'materials', { includeXml: true })
      .then((r) => set(r.items))
      .catch((e) => fail(e.message))
  }, [project])
  async function drop(id: string) {
    try {
      await batchApi(project, 'drop', { id })
      set((d) => d?.filter((item) => item.id !== id))
      choose('')
    } catch (e) {
      fail((e as Error).message)
    }
  }
  return (
    <Overlay
      title={
        <>
          <FolderOpen size={18} />
          项目材料
        </>
      }
      onClose={close}
      size="wide"
    >
      <div className="bw bc-form">
        <small>当前项目的原始材料。已核对文件保留校验指纹及版本引用，未使用的材料可以移除。</small>
        <label className="bc-search">
          <Search size={15} />
          <input placeholder="搜索文件名或 SHA-256" value={q} onChange={(e) => search(e.target.value)} />
        </label>
        {error && <div className="bw-error">{error}</div>}
        {!docs && !error && <Spinner />}
        {docs?.length === 0 && (
          <div className="bc-empty-cell">
            <Files size={24} />
            在新建批次中上传文件后可供复用
          </div>
        )}
        {docs
          ?.filter((x) => (x.name + x.sha).toLowerCase().includes(q.toLowerCase()))
          .map((d) => (
            <div className="bc-material" key={d.id}>
              <FileSpreadsheet size={20} />
              <div>
                <b>{d.name}</b>
                <small>
                  {sizes(d.size)}　{formatTime(d.created)}　引用 {d.uses} 次
                </small>
                <code>{d.sha}</code>
              </div>
              {access.can('batch') &&
                !d.uses &&
                (pending !== d.id ? (
                  <button className="icon-btn" title="移除未使用材料" onClick={() => choose(d.id)}>
                    <Trash2 size={15} />
                  </button>
                ) : (
                  <div className="rp-buttons">
                    <button className="link" onClick={() => choose('')}>
                      取消
                    </button>
                    <button className="link" onClick={() => drop(d.id)}>
                      确定移除
                    </button>
                  </div>
                ))}
            </div>
          ))}
      </div>
    </Overlay>
  )
}

function SummaryBar({ run, move }: { run: Batch; move: (f: Focus) => void }) {
  const s = run.summary
  const held = run.checks.some((c) => c.label === '条件覆盖' && c.status !== 'ok')
  const matched = s.total ? (s.matched * 100) / s.total : 0
  return (
    <div className="bc-stat-row">
      <button onClick={() => move({ view: 'results', filter: '' })}>
        <small>{run.mode === 'total' ? '核对组数' : '业务主键数'}</small>
        <strong>{count(s.total)}</strong>
      </button>
      <button onClick={() => move({ view: 'results', filter: 'diff' })}>
        <small>差异项</small>
        <strong className={s.diff ? 'bc-delta' : ''}>{count(s.diff)}</strong>
      </button>
      {s.wire ? (
        <>
          <button onClick={() => move({ view: 'wire' })}>
            <small>字段异常</small>
            <strong>{count(s.wire.diff + s.wire.hold + s.wire.invalid)}</strong>
          </button>
          <button onClick={() => move({ view: 'wire', filter: 'format' })}>
            <small>规范后一致</small>
            <strong>{count(s.wire.format)}</strong>
          </button>
        </>
      ) : run.parent ? (
        <>
          <button onClick={() => move({ view: 'changes', filter: '未再检出' })}>
            <small>未再检出</small>
            <strong className="bc-green">{count(s.changes['未再检出'])}</strong>
          </button>
          <button onClick={() => move({ view: 'changes', filter: '新增' })}>
            <small>新增差异</small>
            <strong>{count(s.changes['新增'])}</strong>
          </button>
        </>
      ) : (
        <>
          <button
            onClick={() =>
              move({
                view: run.mode === 'detail' ? 'rollups' : 'checks',
                filter: run.mode === 'detail' ? 'diff' : '',
              })
            }
          >
            <small>{run.mode === 'detail' ? '异常分组' : '规则异常'}</small>
            <strong>{count(run.mode === 'detail' ? s.groupDiff : s.failures)}</strong>
          </button>
          <button onClick={() => move({ view: 'accept' })}>
            <small>关联问题</small>
            <strong>{count(run.links.length)}</strong>
          </button>
        </>
      )}
      {held ? (
        <button className="bc-meter" onClick={() => move({ view: 'accept' })}>
          <small>
            匹配 {count(s.matched)} / {count(s.total)} · 验收
          </small>
          <div>
            <strong className="bc-delta">条件待核</strong>
          </div>
        </button>
      ) : (
        <button className="bc-meter" onClick={() => move({ view: 'results', filter: 'ok' })}>
          <small>
            匹配率 · {count(s.matched)} / {count(s.total)}
          </small>
          <div>
            <strong>{s.diff && matched > 99.99 ? '<100' : matched.toFixed(2)}%</strong>
            <span>
              <i style={{ width: matched + '%' }} />
            </span>
          </div>
        </button>
      )}
    </div>
  )
}

function Start({
  demo,
  open,
  exercise,
  busy,
}: {
  demo: boolean
  open: () => void
  exercise: () => void
  busy: boolean
}) {
  const items = [
    [FileSpreadsheet, '接入项目材料', '本次与基准支持异名字段、不同金额单位和多列主键。'],
    [GitCompareArrows, '核对与追溯', '联查异常分组、原始行和规则结果，按同类问题派单。'],
    [ClipboardCheck, '锁定口径复测', '保留每版证据，区分持续、新增、移除与未再检出。'],
    [FileArchive, '复核与交付', '逐项确认验收范围，分开导出客户摘要与内部底稿。'],
  ] as const
  return (
    <div className="card bc-start">
      <div className="bc-start-main">
        <div>
          <small>报送验证与验收</small>
          <h2>创建首个交付批次</h2>
          <p>选择同一报送日的两份数据，完成历史报送、跨制度或双轨并行核对。</p>
          <div className="rp-buttons">
            <button className="primary" onClick={open}>
              <Upload size={15} />
              导入两侧数据
            </button>
            {demo && (
              <button className="secondary" disabled={busy} onClick={exercise}>
                {busy ? <Spinner /> : <Sparkles size={15} />}运行合成演练
              </button>
            )}
          </div>
          {demo && <small>演练将在本示例项目生成核对记录与问题，可继续体验两轮复测。</small>}
        </div>
        <div className="bc-schema" aria-hidden="true">
          <div>
            <FileSpreadsheet size={19} />
            初始化数据
          </div>
          <div>
            <FileSpreadsheet size={19} />
            历史基准
          </div>
          <span>
            <GitCompareArrows size={23} />
          </span>
          <b>
            <FileCheck2 size={24} />
            验收清单
          </b>
        </div>
      </div>
      <div className="bc-how">
        {items.map(([Icon, title, copy], i) => (
          <div key={title}>
            <Icon size={19} />
            <h3>
              {i + 1}. {title}
            </h3>
            <small>{copy}</small>
          </div>
        ))}
      </div>
    </div>
  )
}

type Request = { id?: string; files?: File[]; preset?: BatchPreset; rerun?: string }
export function Batches(
  props: BatchesProps & {
    testWire: (run: string) => void
    openExtract: (id: string) => void
    openCheck: (kind: string, id: string) => void
    request?: Request
    consumed: () => void
    caseRefresh: number
  },
) {
  const { project, actor, message, refresh, request, consumed, caseRefresh } = props
  const access = useAccess()
  const [items, index] = useState<BatchHead[]>()
  const [key, pick] = useState(request?.id || '')
  const [run, set] = useState<Batch>()
  const [direct, visitGroup] = useState(request?.rerun)
  const [modal, open] = useState(
    request?.rerun !== undefined
      ? 'reruns'
      : access.can('batch') && (request?.files || request?.preset)
        ? request?.id && request?.preset
          ? 'retest'
          : 'new'
        : '',
  )
  const [files, initial] = useState(request?.files)
  const [preset, preload] = useState(request?.preset)
  const [focus, select] = useState<Focus>({ view: 'results' })
  const [reload, bump] = useState(0)
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const state = useRef('')
  const onClose = () => {
    open('')
    visitGroup(undefined)
    initial(undefined)
    preload(undefined)
  }
  function navigate(v: Focus) {
    select(v)
    onClose()
  }
  function choose(id: string) {
    pick(id)
    set(undefined)
    navigate({ view: 'results' })
    bump((n) => n + 1)
  }
  function update() {
    bump((n) => n + 1)
    void refresh().catch(() => message('更新项目概要失败，请稍后刷新'))
  }
  useEffect(() => {
    if (request) consumed()
  }, [])
  useEffect(() => {
    let active = true
    let timer = 0
    async function read() {
      try {
        const list = await batchApi<{ items: BatchHead[] }>(project, 'index')
        if (!active) return
        index(list.items)
        const id = key || list.items[0]?.id
        fail('')
        if (!id) return
        const batch = await batchApi<Batch>(project, 'detail', { id })
        if (!active) return
        set(batch)
        if (!key) pick(id)
        if (running(batch)) timer = window.setTimeout(read, 800)
        if (batch.state === 'ready' && state.current !== id) {
          state.current = id
          void refresh().catch(() => message('问题台账同步失败，请稍后刷新'))
        }
      } catch (e) {
        if (active) fail((e as Error).message)
      }
    }
    void read()
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [project, key, reload, caseRefresh])
  async function act(op: string) {
    wait(true)
    fail('')
    try {
      const res = await batchApi<{ id: string }>(project, op, {
        actor,
        ...(op === 'stop'
          ? { id: key }
          : op === 'exercise' && run?.demo && run.demo < 3 && run.state === 'ready'
            ? { parent: key }
            : {}),
      })
      if (res.id) choose(res.id)
      else bump((n) => n + 1)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const current =
    !!run &&
    !items?.some(
      (r) =>
        r.family === run.family && r.revision > run.revision && !['failed', 'cancelled'].includes(r.state),
    )
  const views: Record<View, string> = {
    wire: '报文字段',
    results: run?.wire
      ? '业务键明细'
      : run?.matrix
        ? '报表指标'
        : run?.mode === 'total'
          ? '分组结果'
          : '差异明细',
    rollups: '汇总核对',
    checks: '规则检查',
    changes: '复测变化',
    accept: '验收清单',
  }
  const ready = run?.state === 'ready'
  return (
    <div className="bc">
      <div className="rp-title">
        <div className="rp-home-title">
          <h1>交付批次</h1>
          {!!run?.demo && <span>合成演练</span>}
        </div>
        <div className="rp-buttons">
          {props.investigate && (
            <button
              className="secondary"
              onClick={() => props.investigate!({ run: ready ? run.id : undefined })}
            >
              <Sparkles size={15} />
              差异调查
            </button>
          )}
          <button className="secondary" onClick={() => open('reruns')}>
            <ListRestart size={16} />
            批量复测
          </button>
          <button className="secondary" onClick={() => open('materials')}>
            <FolderOpen size={15} />
            项目材料
          </button>
          {items && items.length > 0 && (
            <button className="secondary" onClick={() => open('history')}>
              <History size={15} />
              批次记录
            </button>
          )}
          {access.can('batch') && (
            <button className="secondary" onClick={() => open('matrix')}>
              <Sheet size={16} />
              报表表样
            </button>
          )}
          {access.can('batch') && (
            <button className="secondary" onClick={() => open('wire')}>
              <Rows3 size={16} />
              报文比对
            </button>
          )}
          {access.can('batch') && (
            <button className="secondary" onClick={() => open('wireSpec')}>
              <ShieldCheck size={16} />
              报文生成
            </button>
          )}
          <button className="primary" disabled={!access.can('batch')} onClick={() => open('new')}>
            <Plus size={16} />
            新建批次
          </button>
        </div>
      </div>
      <p className="qa-note" role="status">
        交付批次做的是报送比对，核对两侧材料差异。批次可标记原报、补报或重报。重报须引用被替换批次，不会改写原报验收结论。它不是跨表勾稽，也不能作为 G01 一致性已核对的依据。
      </p>
      {error && (
        <div className="bw-error" role="alert">
          {error}{' '}
          <button className="link" onClick={() => bump((n) => n + 1)}>
            刷新
          </button>
        </div>
      )}
      {!run && !error && (!items || items.length > 0) && (
        <div className="bc-empty-cell">
          <Spinner />
          读取批次…
        </div>
      )}
      {items?.length === 0 && !access.can('batch') && (
        <div className="card bc-empty-cell">当前项目尚无核对批次，请由实施或测试人员导入材料。</div>
      )}
      {items?.length === 0 && access.can('batch') && (
        <Start
          open={() => open('new')}
          demo={project === 'huadong'}
          exercise={() => act('exercise')}
          busy={busy}
        />
      )}
      {run && (
        <>
          <div className="card bc-summary">
            <div className="bc-run-head">
              <div className="bc-run-name">
                <button title="切换批次" onClick={() => open('history')}>
                  <h2>
                    {run.name} <em>V{run.revision}</em>
                  </h2>
                  <ChevronDown size={16} />
                </button>
                <Badge text={statusText(run)} />
                {!current && <Badge text="历史版本" />}
              </div>
              <div className="rp-buttons">
                {access.can('batch') && ready && current && run.demo > 0 && run.demo < 3 && (
                  <button className="link" disabled={busy} onClick={() => act('exercise')}>
                    {busy ? <Spinner /> : <RefreshCw size={14} />}演练复测 V{run.demo + 1}
                  </button>
                )}
                {access.can('batch') && ready && current && (
                  <button className="secondary" onClick={() => open('retest')}>
                    <Upload size={15} />
                    导入复测
                  </button>
                )}
                {(access.can('internal') || access.can('handover')) && ready && (
                  <button className="secondary" onClick={() => open('export')}>
                    <Download size={15} />
                    导出交付包
                  </button>
                )}
                {access.can('batch') && !ready && !running(run) && (
                  <button className="secondary" onClick={() => open('copy')}>
                    <Copy size={15} />
                    调整后重试
                  </button>
                )}
              </div>
            </div>
            <div className="bc-run-meta">
              <span>{run.family.slice(0, 8).toUpperCase()}</span>
              <span>{run.scheme}</span>
              <span>{filingLabel(run)}</span>
              {run.config.grid && (
                <span>
                  {run.config.grid.report} · {run.config.grid.org} · {run.config.grid.currency}
                </span>
              )}
              <span>报送日 {run.date}</span>
              <span>经办人 {run.actor}</span>
              <span>提交 {formatTime(run.created)}</span>
              <button className="link" onClick={() => open('basis')}>
                <SlidersHorizontal size={13} />
                材料与口径
              </button>
            </div>
            {ready && <SummaryBar run={run} move={navigate} />}
            {ready && <BatchCoverage key={run.id} project={project} run={run} />}
          </div>
          {!ready ? (
            <div className="card bc-progress">
              {running(run) ? <Spinner /> : <CircleAlert size={22} />}
              <h3>{run.step}</h3>
              {running(run) ? (
                <>
                  <small>
                    {run.processed > 0 ? '已处理 ' + count(run.processed) + ' 条 · ' : ''}
                    可以离开本页，沙箱将在后台继续核对。
                  </small>
                  <button
                    className="secondary"
                    disabled={!access.can('batch') || busy || run.state === 'stopping'}
                    onClick={() => act('stop')}
                  >
                    停止核对
                  </button>
                </>
              ) : (
                <small>未生成可验收结果，也未新增问题。请检查材料与口径后重试。</small>
              )}
            </div>
          ) : (
            <>
              <div className="bc-tabs">
                <div>
                  {(Object.keys(views) as View[])
                    .filter((v) =>
                      run.wire
                        ? !['checks', 'rollups'].includes(v)
                        : v !== 'wire' && (v !== 'rollups' || run.mode !== 'total'),
                    )
                    .map((v) => (
                      <button key={v} aria-pressed={focus.view === v} onClick={() => navigate({ view: v })}>
                        {views[v]}
                        {v === 'checks' && run.summary.failures > 0 && <i>{count(run.summary.failures)}</i>}
                      </button>
                    ))}
                </div>
                {run.wire && access.can('batch') && (
                  <button className="link" onClick={() => props.testWire(run.id)}>
                    报文送测
                  </button>
                )}
                <button className="link" onClick={() => open('analyze')}>
                  <Sparkles size={15} />
                  智能研判
                </button>
              </div>
              {focus.view === 'wire' && run.wire ? (
                <Suspense fallback={<Spinner />}>
                  <WirePanel
                    key={run.id + focus.filter}
                    project={project}
                    run={run}
                    filter={focus.filter}
                    move={navigate}
                    investigate={props.investigate}
                  />
                </Suspense>
              ) : focus.view === 'accept' ? (
                <Acceptance {...props} current={current} run={run} navigate={navigate} update={update} />
              ) : (
                <BatchRecords
                  key={run.id + focus.view + (focus.group || '')}
                  {...props}
                  run={run}
                  focus={focus}
                  move={select}
                />
              )}
            </>
          )}
          {modal === 'history' && items && (
            <HistoryList items={items} selected={run.id} open={choose} close={onClose} />
          )}
          {modal === 'basis' && (
            <Basis
              project={project}
              openExtract={props.openExtract}
              run={run}
              close={onClose}
              copy={() => open('copy')}
              current={current}
            />
          )}
          {modal === 'export' && (
            <ExportBundle
              project={project}
              actor={actor}
              run={run}
              close={onClose}
              done={() => {
                onClose()
                message('交付包已生成，已发起下载')
                bump((n) => n + 1)
              }}
            />
          )}
          {modal === 'analyze' && (
            <Analyze model={props.model} project={project} run={run} close={onClose} navigate={navigate} />
          )}
        </>
      )}
      {modal === 'reruns' && (
        <Suspense fallback={<Spinner />}>
          <RerunDesk
            initial={direct}
            project={project}
            actor={actor}
            close={() => {
              onClose()
              update()
            }}
            refresh={update}
            open={(kind, id) => {
              onClose()
              if (kind === 'batch') choose(id)
              else if (kind === 'extract') props.openExtract(id)
              else props.openCheck(kind, id)
            }}
          />
        </Suspense>
      )}
      {modal === 'materials' && <Materials project={project} close={onClose} />}
      {modal === 'wireSpec' && (
        <Suspense fallback={<Spinner />}>
          <WireSpecDesk project={project} close={onClose} />
        </Suspense>
      )}
      {modal === 'wire' || (run?.wire && ['copy', 'retest'].includes(modal)) ? (
        <Suspense fallback={<Spinner />}>
          <WireWizard
            key={modal}
            project={project}
            actor={actor}
            parent={modal === 'retest' ? run : undefined}
            copy={modal === 'copy' ? run : undefined}
            close={onClose}
            started={choose}
          />
        </Suspense>
      ) : modal === 'matrix' || (run?.matrix && ['copy', 'retest'].includes(modal)) ? (
        <Suspense fallback={<Spinner />}>
          <ReportGrid
            key={modal}
            project={project}
            actor={actor}
            parent={modal === 'retest' ? run : undefined}
            copy={modal === 'copy' ? run : undefined}
            close={onClose}
            started={choose}
          />
        </Suspense>
      ) : (
        ['new', 'copy', 'retest'].includes(modal) &&
        (modal === 'new' || !!run) && (
          <BatchWizard
            key={modal}
            project={project}
            actor={actor}
            copy={modal === 'copy' ? run : undefined}
            parent={modal === 'retest' ? run : undefined}
            files={files}
            preset={preset}
            close={onClose}
            started={choose}
          />
        )
      )}
    </div>
  )
}
