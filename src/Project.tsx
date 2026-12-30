import { DeliveryQueue } from './DeliveryQueue'
import type { Target } from './Worklist'
import { ids, schedule, label as scheduleLabel, tone as scheduleTone, type Board } from './schedule'
import type { DeskProps as DossierProps } from './dossier'
import type { QualityProps } from './quality'
import type { TraceProps } from './trace'
import { lazy, useState, useEffect, type ReactNode } from 'react'
import {
  ArrowRight,
  CalendarRange,
  PanelsTopLeft,
  ArrowUpRight,
  BookOpenCheck,
  CheckCheck,
  ChevronRight,
  CircleAlert,
  Database,
  Download,
  FileSearch,
  FileStack,
  FlaskConical,
  GitCompareArrows,
  Layers,
  Plus,
  Rocket,
  ShieldCheck,
  Workflow,
  Zap,
} from 'lucide-react'
import {
  getTask,
  type Details,
  agents,
  formatTime,
  groups,
  type Kind,
  type State,
  type Task,
  type Ticket,
  type Values,
} from './domain'
import { Empty, Icon, Status } from './common'
import './quality.css'

type Actions = {
  state: State
  goto: (page: string) => void
  open: (id: string) => void
  choose: (k: Kind) => void
  flow: (ks: Kind[], title: string, values?: Values) => void
}
const icons = [FileSearch, Database, FlaskConical, GitCompareArrows, ShieldCheck, FileStack, Rocket]
const pairs: Partial<Record<Kind, [Kind[], string]>> = {
  policy: [['policy', 'metadata'], '发文解读与字段影响分析'],
  compare: [['compare', 'detail', 'cause'], '报表比对、明细下钻与归因'],
  compliance: [['test', 'compliance', 'cross'], '数据质量、合规与跨制度校验'],
  test: [['etl', 'test'], 'ETL 造数与数据测试'],
}
const ScheduleDesk = lazy(() => import('./ScheduleDesk'))
export function Overview({
  switchProject,
  workItem,
  inbox,
  actor,
  focus,
  dismiss,
  issue,
  state,
  goto,
  open,
  choose,
  flow,
  edit,
  customer,
  children,
  outputs,
}: {
  switchProject: (s: string) => void
  workItem: (item: Target) => Promise<void>
  inbox: () => void
  issue: (id: string) => void
  actor: string
  focus?: string
  dismiss: () => void
  customer: () => void
  edit: (t: Partial<Ticket>) => void
  children: ReactNode
  outputs: number
} & Actions) {
  const { tasks, cases, caseStats: stats } = state
  const stages = Object.entries(groups)
  const [board, refresh] = useState<Board>()
  const [dialog, view] = useState('')
  const [failure, fail] = useState('')
  useEffect(() => {
    let active = true
    const project = state.project
    async function load() {
      try {
        const result = await schedule<Board>(project, 'board')
        if (active) {
          refresh((prev) => (prev && prev.plan.version > result.plan.version ? prev : result))
          fail('')
        }
      } catch (e) {
        if (active) fail((e as Error).message)
      }
    }
    void load()
    function tick() {
      if (!document.hidden) void load()
    }
    document.addEventListener('visibilitychange', tick)
    const t = window.setInterval(tick, 60000)
    return () => {
      active = false
      clearInterval(t)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [state])
  useEffect(() => {
    if (focus) {
      view(focus)
      dismiss()
    }
  }, [focus])
  const active = stages.filter(
    ([, ks], i) => board?.activity[ids[i]] || tasks.some((t) => ks.includes(t.kind)),
  ).length
  const briefs =
    board?.priority.slice(0, 3) ??
    cases
      .filter((c) => c.status !== '已关闭')
      .sort((a, b) => Number(b.priority === '高') - Number(a.priority === '高'))
      .slice(0, 3)
  return (
    <>
      <div className="rp-title">
        <div className="rp-home-title">
          <h1>项目总览</h1>
          {state.project === 'huadong' && <span>演练项目</span>}
          {board && state.projects.length > 1 && (
            <button className="br-other" onClick={() => view('portfolio')}>
              <PanelsTopLeft size={15} />
              多项目概览
            </button>
          )}
        </div>
        <div className="rp-buttons">
          <button className="secondary" onClick={() => void workItem({ kind: 'brief', id: '' })}>
            <BookOpenCheck size={16} />
            会前提纲
          </button>
          <button className="secondary" onClick={() => choose('weekly')}>
            <FileStack size={16} />
            生成周报
          </button>
          <button className="primary" onClick={() => edit({})}>
            <Plus size={16} />
            登记问题
          </button>
        </div>
      </div>
      {state.project !== 'huadong' && (
        <p className="qa-note" role="status">
          尚未绑定制度规则包。质量检查目前使用通用字段规则，演练通过不能写入正式验收结论。
        </p>
      )}
      {failure && (
        <div role="alert" className="form-error">
          {failure}
        </div>
      )}
      {board && dialog && (
        <ScheduleDesk
          start={dialog}
          project={state.project}
          actor={actor}
          board={board}
          refresh={refresh}
          switchProject={switchProject}
          goto={goto}
          close={() => view('')}
        />
      )}
      {state.project !== 'huadong' && !tasks.length && !stats.total && !state.batchStats?.total && !active ? (
        <div className="rp-kpis rp-start" aria-label="项目起步">
          {[
            {
              title: '解读发文',
              label: '从原文提取条款和时限',
              Icon: FileSearch,
              action: () => choose('policy'),
            },
            { title: '客户元数据', label: '归档字典并核对变更', Icon: Database, action: customer },
            {
              title: '需求访谈',
              label: '从原话核实取数映射',
              Icon: Workflow,
              action: () => goto('需求访谈'),
            },
            {
              title: '核对历史报送',
              label: '比对明细和汇总口径',
              Icon: GitCompareArrows,
              action: () => goto('交付批次'),
            },
          ].map(({ title, label, Icon, action }, index) => (
            <button key={title} className={'rp-kpi kp' + index} onClick={action}>
              <span>
                <Icon size={22} />
              </span>
              <div>
                <label>
                  {title} <ArrowUpRight size={14} />
                </label>
                <small>{label}</small>
              </div>
            </button>
          ))}
        </div>
      ) : (
        <div className="rp-kpis">
          {[
            {
              title: '智能体任务',
              n: tasks.length,
              s: '运行中 ' + tasks.filter((t) => t.status === 'running').length + ' 项',
              icon: Layers,
              go: '任务中心',
            },
            {
              title: '交付批次',
              n: state.batchStats?.total || 0,
              s: '已复核 ' + (state.batchStats?.signed || 0) + ' 批',
              icon: GitCompareArrows,
              go: '交付批次',
            },
            {
              title: '未关闭问题',
              n: board?.issues.pending ?? stats.total - stats.closed,
              s:
                '高优先级 ' +
                (board?.issues.high ?? stats.high) +
                (board?.issues.overdue ? ' · 逾期 ' + board.issues.overdue : ' 项'),
              icon: CircleAlert,
              go: '问题台账',
            },
            {
              title: '任务成果',
              n: outputs,
              s: '含 ' + tasks.filter((t) => t.has_word).length + ' 份 Word',
              icon: FileStack,
              go: '项目资产',
            },
          ].map(({ title, n, s, icon: I, go }, index) => (
            <button key={title} className={'rp-kpi kp' + index} onClick={() => goto(go)}>
              <div>
                <label>{title}</label>
                <strong>{n}</strong>
                <small>{s}</small>
              </div>
              <span>
                <I size={23} />
              </span>
            </button>
          ))}
        </div>
      )}
      <div className="rp-home-grid">
        <DeliveryQueue
          project={state.project}
          revision={[
            board?.plan.version,
            state.batchStats?.total,
            state.batchStats?.running,
            state.batchStats?.signed,
            ...tasks
              .filter((t) => t.status === 'waiting' || t.status === 'failed')
              .map((t) => t.id + '-' + t.status),
          ].join('/')}
          goto={goto}
          open={workItem}
          inbox={inbox}
        />
        <div className="rp-rail">
          {children}
          <section className="card rp-queue">
            <div className="rp-box-title">
              <h2>问题跟进</h2>
              <button className="link" onClick={() => goto('问题台账')}>
                全部问题 <ArrowRight size={14} />
              </button>
            </div>
            {!briefs.length && <Empty>暂无未关闭问题</Empty>}
            {briefs.map((t) => (
              <button key={t.id} className="rp-alert" onClick={() => issue(t.id)}>
                <span className={t.priority === '高' ? 'high' : ''}>{t.priority}</span>
                <div>
                  <strong>{t.title}</strong>
                  <small>
                    {t.category}　·　{t.owner}
                    {'late' in t && t.late && <em className="br-late">逾期</em>}
                  </small>
                </div>
                <ChevronRight size={15} />
              </button>
            ))}
          </section>
        </div>
      </div>
      <section className="card rp-road dq-road">
        <div className="rp-box-title">
          <h2>项目实施进展</h2>
          <div className="br-tools">
            {board?.plan.version ? (
              <span>
                已完成 <b>{board.metrics.done}</b> / {board.metrics.total} 阶段
              </span>
            ) : (
              <span>
                有记录 <b>{active}</b> / {stages.length} 个阶段
              </span>
            )}
            <button className="link" disabled={!board} onClick={() => view('plan')}>
              <CalendarRange size={15} />
              实施计划
            </button>
          </div>
        </div>
        <div className="rp-track">
          {stages.map(([p, k], i) => (
            <button
              key={p}
              title={p}
              onClick={() => goto(p)}
              className={
                board?.plan.version
                  ? scheduleTone(board.metrics.items[i])
                  : board?.activity[ids[i]] || tasks.some((t) => k.includes(t.kind))
                    ? 'on'
                    : ''
              }
            />
          ))}
        </div>
        {stages.map(([p, ks], i) => {
          const I = icons[i]
          const ts = tasks.filter((t) => ks.includes(t.kind))
          const last = ts[0]
          const observed = board?.activity[ids[i]]
          const destination = observed?.page || (observed && ids[i] === 'compare' ? '交付批次' : p)
          const milestone = board?.metrics.items[i]
          const pending = ts.filter((t) => ['failed', 'waiting'].includes(t.status))
          return (
            <div className="rp-stage" key={p}>
              <button onClick={() => goto(p)}>
                <span>
                  <I size={18} />
                </span>
                <strong>{p}</strong>
              </button>
              {milestone ? (
                <button
                  className="rp-activity"
                  onClick={() => view(milestone.id)}
                  title={milestone.criterion}
                >
                  <span>
                    {milestone.owner || '待分派'}　·　{milestone.due || '未排期'}
                  </span>
                  <small>{observed?.text || last?.title || milestone.criterion}</small>
                </button>
              ) : observed ? (
                <button className="rp-activity" title={observed.text} onClick={() => goto(destination)}>
                  <span>{observed.text}</span>
                  <small>{last?.title || '查看当前工作项'}</small>
                </button>
              ) : last ? (
                <button className="rp-activity" title={last.title} onClick={() => open(last.id)}>
                  <span>{last.title}</span>
                  <small>
                    {formatTime(last.created).slice(5)}　·　{ts.length} 项任务
                  </small>
                </button>
              ) : (
                <button className="rp-activity" onClick={() => goto(p)}>
                  <small>
                    {p === 'ETL 开发' ? '设计工作簿与造数验证' : ks.map((k) => agents[k][0]).join(' · ')}
                  </small>
                </button>
              )}
              {milestone ? (
                <button
                  className={'rp-stage-tag br-stage ' + scheduleTone(milestone)}
                  onClick={() => view(milestone.id)}
                >
                  {scheduleLabel(milestone)}
                </button>
              ) : observed ? (
                <button
                  className={'rp-stage-tag br-stage ' + observed.tone}
                  onClick={() => goto(destination)}
                >
                  {observed.label}
                </button>
              ) : last ? (
                <button
                  className={'rp-stage-tag ' + (pending.length ? 'pending' : last.status)}
                  onClick={() => open((pending[0] || last).id)}
                >
                  {pending.length ? (
                    <>
                      <i />
                      {pending.length} 项待办
                    </>
                  ) : last.status === 'running' ? (
                    <>
                      <i />
                      运行中
                    </>
                  ) : (
                    <>
                      <CheckCheck size={15} />
                      已执行
                    </>
                  )}
                </button>
              ) : (
                <button className="rp-stage-tag" onClick={() => goto(p)}>
                  未启动
                </button>
              )}
              <button title={'进入' + p} className="icon-btn" onClick={() => goto(p)}>
                <ChevronRight size={16} />
              </button>
            </div>
          )
        })}
      </section>
      <div className="rp-box-title">
        <h2>常用流程</h2>
        <button className="link" onClick={() => goto('全部智能体')}>
          全部智能体 <ArrowRight size={16} />
        </button>
      </div>
      <div className="rp-recipes">
        {(['policy', 'compare', 'compliance'] as Kind[]).map((k) => (
          <button key={k} className="card" onClick={() => flow(...pairs[k]!)}>
            <Icon kind={k} />
            <div>
              <strong>{pairs[k]![1]}</strong>
              <small>{pairs[k]![0].length} 个智能体协作</small>
            </div>
            <ChevronRight size={16} />
          </button>
        ))}
      </div>
    </>
  )
}
const guidance: Record<Kind, [string, string, string]> = {
  policy: ['发文原文', '条款、时点与报送要求', '影响矩阵'],
  metadata: ['数据字典与取数口径', '源字段覆盖与类型核对', '字段差距清单'],
  etl: ['映射工作簿', '生成 SQL 并在沙箱造数', '执行与验证明细'],
  test: ['待测明细与测试规则', '按规则检查每条记录', '异常明细与问题台账'],
  compare: ['初始化数据和已报数据', '统一金额单位与统计维度', '汇总差异和分组构成'],
  detail: ['两期明细及业务主键', '识别新增、缺失与字段变更', '逐笔差异'],
  cause: ['异常记录与字段映射', '回溯源字段、换算与关联口径', '归因线索与验证建议'],
  compliance: ['监管明细与业务清单', '逐条验证规则和例外', '合规问题清单'],
  cross: ['1104 与 EAST 明细', '按机构、币种和报告日勾稽', '跨制度差异及原始记录'],
  weekly: ['本周任务及问题台账', '统计进展与未关闭问题', '项目周报 · Word'],
  delivery: ['实施记录与交付范围', '整理成果、遗留问题和验收项', '交付文档 · Word'],
  deploy: ['应用版本', '切换本地应用并复核制品', '可交互应用预览'],
  ssh: ['登记的 SSH 目标与制品', '预检后人工核准，远程健康检查', '发布日志与回退记录'],
  package: ['已登记的取数工程或作业包', '预检摘要后确认切换活动版本', '工程包回执与回退记录'],
}
const ScopeDesk = lazy(() => import('./ScopeDesk'))
const DossierDesk = lazy(() => import('./DossierDesk'))
const CrossDesk = lazy(() => import('./CrossDesk'))
const MartDesk = lazy(() => import('./MartDesk'))
const QualityDesk = lazy(() => import('./QualityDesk'))
const TraceDesk = lazy(() => import('./TraceDesk'))
export function ModuleDesk({
  readNotice,
  dossierProps,
  traceProps,
  qualityProps,
  state,
  goto,
  open,
  choose,
  flow,
  page,
  more,
}: {
  readNotice: (file: File) => void
  dossierProps?: DossierProps
  qualityProps?: QualityProps
  traceProps?: TraceProps
  page: string
  more: (t: Task, action: string) => void
} & Actions) {
  const ks = groups[page]
  const [mart, showMart] = useState<'test' | 'query' | null>(
    qualityProps?.focus?.question !== undefined ? 'query' : qualityProps?.focus?.mart ? 'test' : null,
  )
  const [matrix, showMatrix] = useState(!!qualityProps?.focus?.matrix)
  const [period, scope] = useState<string | null>(dossierProps?.register?.split(':')[0] ?? null)
  const [tracking, track] = useState(!!traceProps || !!qualityProps || !!dossierProps)
  const [kind, setKind] = useState(ks[0])
  const list = state.tasks.filter((t) => t.kind === kind)
  const last = list.find((t) => t.filename)
  const pair = pairs[ks[0]]
  return (
    <>
      <div className="rp-title">
        <h1>{page}</h1>
        <div className="rp-buttons">
          {['数据测试', '数据比对', '合规校验', '项目交付'].includes(page) && (
            <button className="secondary" onClick={() => goto('交付批次')}>
              <GitCompareArrows size={16} /> 交付批次
            </button>
          )}
          {traceProps && (
            <label className="secondary upload pf-import" title="先在本机核对文字，原 PDF 不上传">
              <FileSearch size={16} />
              导入 PDF 发文
              <input
                type="file"
                aria-label="导入 PDF 发文"
                accept=".pdf"
                onChange={(e) => {
                  const file = e.target.files?.[0]
                  e.target.value = ''
                  if (file) readNotice(file)
                }}
              />
            </label>
          )}
          {pair && (
            <button className="secondary" onClick={() => flow(...pair)}>
              <Workflow size={16} />
              {pair[1]}
            </button>
          )}
          <button className="primary" onClick={() => choose(kind)}>
            <Plus size={16} />
            {kind === 'ssh' ? '新建预检' : '发起' + agents[kind][0]}
          </button>
        </div>
      </div>
      {page === '数据比对' && (
        <p className="qa-note" role="status">
          报表比对核对初始化与历史报送的差异。它不是跨表勾稽，也不能作为 G01 一致性已核对的依据。
        </p>
      )}
      <section className="card rp-module">
        <div className="rp-tabs">
          {dossierProps && (
            <button
              className={tracking && period !== null ? 'active' : ''}
              onClick={() => {
                track(true)
                scope(period || '')
              }}
            >
              报表范围
            </button>
          )}
          {dossierProps && (
            <button
              className={tracking && period === null ? 'active' : ''}
              onClick={() => {
                scope(null)
                track(true)
                setKind(ks[0])
              }}
            >
              交接清单
            </button>
          )}
          {qualityProps && (
            <button
              className={tracking && !mart && !matrix ? 'active' : ''}
              onClick={() => {
                track(true)
                showMart(null)
                showMatrix(false)
                setKind(ks[0])
              }}
            >
              单表批量测试
            </button>
          )}
          {qualityProps?.kind === 'test' &&
            (['test', 'query'] as const).map((tab) => (
              <button
                key={tab}
                className={tracking && mart === tab ? 'active' : ''}
                onClick={() => {
                  track(true)
                  showMatrix(false)
                  showMart(tab)
                  setKind(ks[0])
                }}
              >
                {tab === 'test' ? '集市与报送联测' : '数据库问数'}
              </button>
            ))}
          {qualityProps?.kind === 'compliance' && (
            <button
              className={tracking && matrix ? 'active' : ''}
              onClick={() => {
                track(true)
                showMatrix(true)
                setKind('cross')
              }}
            >
              跨表勾稽
            </button>
          )}
          {traceProps && (
            <button
              className={tracking ? 'active' : ''}
              onClick={() => {
                track(true)
                setKind(ks[0])
              }}
            >
              要求追踪
            </button>
          )}
          {ks.map((k) => (
            <button
              key={k}
              className={!tracking && kind === k ? 'active' : ''}
              onClick={() => {
                track(false)
                setKind(k)
              }}
            >
              {agents[k][0]} <small>{state.tasks.filter((t) => t.kind === k).length}</small>
            </button>
          ))}
        </div>
        {tracking && dossierProps ? (
          period !== null ? (
            <ScopeDesk
              key={dossierProps.project}
              {...dossierProps}
              initial={period}
              changePeriod={scope}
              handover={() => scope(null)}
            />
          ) : (
            <DossierDesk
              {...dossierProps}
              visit={(e) => (e.kind === 'scope' ? scope(e.id) : dossierProps.visit(e))}
            />
          )
        ) : tracking && qualityProps ? (
          mart && qualityProps.kind === 'test' ? (
            <MartDesk key={qualityProps.project} {...qualityProps} mode={mart} navigate={showMart} />
          ) : matrix ? (
            <CrossDesk
              {...qualityProps}
              focus={qualityProps.focus?.matrix ? qualityProps.focus : undefined}
            />
          ) : (
            <QualityDesk
              {...qualityProps}
              focus={!qualityProps.focus?.matrix ? qualityProps.focus : undefined}
            />
          )
        ) : tracking && traceProps ? (
          <TraceDesk {...traceProps} />
        ) : (
          <>
            <div className="rp-stage-flow">
              {guidance[kind].map((x, i) => {
                const I = [Database, Zap, BookOpenCheck][i]
                return (
                  <div key={x}>
                    <I size={19} />
                    <div>
                      <small>{['输入材料', '智能体处理', '输出成果'][i]}</small>
                      <strong>{x}</strong>
                    </div>
                    {i !== 2 && <ArrowRight size={17} />}
                  </div>
                )
              })}
            </div>
            <div className="rp-module-results">
              <div>
                <div className="rp-box-title">
                  <h2>最近成果</h2>
                  {last && (
                    <button className="link" onClick={() => open(last.id)}>
                      查看详情 <ArrowUpRight size={15} />
                    </button>
                  )}
                </div>
                {last ? (
                  <>
                    <h3>{last.title}</h3>
                    <p>{last.summary}</p>
                    <div className="rp-buttons">
                      <button className="secondary" onClick={() => more(last, '复用参数')}>
                        复用参数
                      </button>
                      <button className="secondary" onClick={() => more(last, '下载成果')}>
                        <Download size={15} />
                        下载{last.has_word ? ' Word' : '成果'}
                      </button>
                    </div>
                  </>
                ) : (
                  <Empty>完成首次任务后，成果会归档至项目资产。</Empty>
                )}
              </div>
              <div>
                <div className="rp-box-title">
                  <h2>后续工作</h2>
                </div>
                {(kind === 'metadata' || kind === 'policy') && (
                  <button className="rp-jump" onClick={() => goto('ETL 开发')}>
                    打开 Mapping 工作簿 <ArrowRight size={15} />
                  </button>
                )}
                {kind === 'test' && (
                  <button className="rp-jump" onClick={() => goto('交付经验库')}>
                    引用公司测试规则 <ArrowRight size={15} />
                  </button>
                )}
                <button className="rp-jump" onClick={() => goto('问题台账')}>
                  问题台账 · {state.caseStats.total - state.caseStats.closed} 项未关闭
                  <ChevronRight size={15} />
                </button>
                <button className="rp-jump" onClick={() => goto('项目资产')}>
                  查看项目资产与版本 <ChevronRight size={15} />
                </button>
              </div>
            </div>
          </>
        )}
      </section>
      {!tracking && (
        <>
          {last && <RecentEvidence key={last.id} task={last} open={open} />}
          <div className="rp-box-title">
            <h2>执行记录</h2>
            <span>共 {list.length} 项</span>
          </div>
          <div className="card rp-runs">
            {!list.length && <Empty>暂无记录</Empty>}
            {list.map((t) => (
              <button key={t.id} onClick={() => open(t.id)}>
                <strong>{t.title}</strong>
                <span>{t.summary || '执行中'}</span>
                <Status value={t.status} />
                <small>{formatTime(t.created)}</small>
                <ChevronRight size={15} />
              </button>
            ))}
          </div>
        </>
      )}
    </>
  )
}

function RecentEvidence({ task, open }: { task: Task; open: (id: string) => void }) {
  const [detail, set] = useState<Details>()
  const [section, show] = useState(0)
  const [failure, fail] = useState('')
  useEffect(() => {
    let active = true
    getTask(task)
      .then((d) => {
        if (active) set(d)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [task.id])
  if (!detail) return failure ? <div className="form-error">{failure}</div> : null
  const r = detail.result
  const sections = [
    { title: '结果明细', rows: r.rows || [], columns: r.columns || [], total: r.rows?.length || 0 },
    ...(r.sections || []),
  ].filter((s) => s.columns.length > 0)
  const current = sections[section]
  if (!current) return null
  const n = current.columns.length
  return (
    <section className="rp-evidence card">
      {r.metrics?.length && (
        <div className="rp-facts">
          {r.metrics.map((v, i) => (
            <div key={i}>
              <small>{v.label}</small>
              <b>{v.value}</b>
            </div>
          ))}
        </div>
      )}
      <div className="rp-tabs">
        {sections.map((s, i) => (
          <button className={i === section ? 'active' : ''} key={i} onClick={() => show(i)}>
            {s.title}
            <small>{s.total}</small>
          </button>
        ))}
      </div>
      <div className="rp-scroll-x">
        <table style={{ minWidth: Math.min(1800, n * 137) }}>
          <thead>
            <tr>
              {current.columns.map((t, i) => (
                <th key={i}>{t}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {current.rows.slice(0, 5).map((row, j) => (
              <tr key={j} onClick={() => open(task.id)}>
                {row.map((val, i) => (
                  <td
                    key={i}
                    title={String(val)}
                    className={
                      /^(异常|存在差异|金额差异|仅初始化|仅历史报送|不通过|未通过|待复核)$/.test(String(val))
                        ? 'rp-risk'
                        : ''
                    }
                  >
                    {String(val ?? '—')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div>
        <small>
          展示 {Math.min(5, current.rows.length)} / {current.total} 项
        </small>
        <button className="link" onClick={() => open(task.id)}>
          查看完整结果与证据 <ArrowRight size={14} />
        </button>
      </div>
    </section>
  )
}
