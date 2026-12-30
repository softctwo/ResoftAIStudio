import { useCallback, useEffect, useRef, useState } from 'react'
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  ChevronRight,
  Database,
  FileDown,
  FileSearch,
  FolderOpen,
  History,
  LoaderCircle,
  Play,
  Save,
  Settings2,
  ShieldCheck,
  X,
} from 'lucide-react'
import { useAccess } from './Access'
import { formatTime, saveBlob } from './domain'
import {
  bound,
  hasOutput,
  layers,
  martApi,
  modes,
  num,
  ready,
  practiceNotice,
  practiceOrSnapshot,
  registration,
  running,
  scopeLabel,
  type Catalog,
  type Do,
  type Draft,
  type Preview,
  type Profile,
  type Request,
  type Result,
  type Run,
  type Schema,
  type Scope,
} from './mart'
import type { QualityProps } from './quality'
import MartHistory from './MartHistory'
import MartOutcome from './MartOutcome'
import MartQuery from './MartQuery'
import { MartSetup, MartRules } from './MartSetup'
import './mart.css'

type Mode = 'test' | 'query'
type Props = QualityProps & { mode: Mode; navigate: (tab: Mode) => void }
const steps = ['联测对象', '检查规则', '历史报送', '确认执行']

function Registration({
  p,
  catalog,
  request,
  act,
  close,
  project,
}: {
  p: Profile
  catalog: Catalog
  request: Request
  act: Do
  close: () => void
  project: string
}) {
  const [schema, show] = useState<Schema>()
  const [selected, pick] = useState(p.views[0].id)
  const v = p.views.find((x) => x.id === selected)!
  const probe = () =>
    act('核验连接与列定义', async () => {
      show(undefined)
      show((await request<{ schema: Schema }>('inspect', { profile: p.id, views: [selected] })).schema)
    })
  const template = () => {
    const reference = catalog.profiles.find((x) => x.demo)!
    const views = reference.views.map(
      ({ id, layer, table, label, columns, scope, titles, unit, dateFormat }) => ({
        id,
        layer,
        link: 'reporting',
        schema: 'public',
        table,
        label,
        columns,
        scope,
        titles,
        unit,
        dateFormat,
      }),
    )
    const source = {
      version: 1,
      links: {
        reporting: {
          engine: 'dbx',
          binary: '请替换为原生 dbx 绝对路径',
          state: '请指定独立的 DBX 数据目录',
          name: '替换为只读连接名',
          pin: '替换为服务端核实的端点指纹',
          dialect: 'postgres',
        },
      },
      profiles: [
        {
          id: 'reporting',
          project,
          label: '监管报送联测',
          vendor: '中软融鑫（请按实际项目适配）',
          orgs: ['001'],
          limit: 20000,
          views,
        },
      ],
    }
    saveBlob(
      new Blob([JSON.stringify(source, null, 2)], { type: 'application/json' }),
      'mart-project-template.json',
    )
  }
  return (
    <section className="mt-content mt-registry">
      <div className="mt-heading">
        <h3>
          <Database size={17} />
          数据源与授权视图
        </h3>
        <button aria-label="关闭数据源配置" onClick={close}>
          <X size={18} />
        </button>
      </div>
      <div className="mt-note">
        <b>{p.label}　</b>
        {p.vendor} · 每张视图限 {num(p.limit)} 笔。
        {p.demo
          ? '以下均为合成结构，正式连接请由管理员授权。'
          : '授权视图和机构由当前项目在服务端的配置决定。'}
      </div>
      <div className="mt-heading">
        <label>
          检查视图
          <select
            aria-label="检查视图"
            value={selected}
            onChange={(e) => {
              pick(e.target.value)
              show(undefined)
            }}
          >
            {p.views.map((x) => (
              <option key={x.id} value={x.id}>
                {x.label} · {x.table}
              </option>
            ))}
          </select>
        </label>
        <button className="secondary" onClick={probe}>
          <ShieldCheck size={15} />
          测试连接与结构
        </button>
      </div>
      <small>
        {v.engine === 'dbx' ? 'dbx · ' + v.dialect : v.engine === 'fixture' ? '演练 · SQLite' : '只读 SQLite'}
        　{v.schema ? v.schema + '.' : ''}
        {v.table}　日期 {v.scope.day}　机构 {v.scope.org}　批次 {v.scope.batch}
      </small>
      {schema && (
        <p className="mt-note">
          <CheckCircle2 size={15} /> 已核对 {schema[selected].length} 个授权字段，未读取业务明细。
        </p>
      )}
      <div className="mt-table">
        <table>
          <thead>
            <tr>
              <th>物理列</th>
              <th>含义</th>
              <th>类型</th>
              <th>可空</th>
            </tr>
          </thead>
          <tbody>
            {v.columns.map((c) => {
              const col = schema?.[selected].find((x) => x.name === c)
              return (
                <tr key={c}>
                  <td>{c}</td>
                  <td>{v.titles[c] || '—'}</td>
                  <td>{col?.type || '待连接'}</td>
                  <td>{col ? (col.nullable ? '是' : '否') : '—'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="mt-heading">
        <h3>接入报送系统</h3>
        <div className="mt-line">
          <button className="primary" onClick={() => act('生成接入清单', () => registration(project))}>
            <FileDown size={15} /> 下载 Excel 接入清单
          </button>
          <button className="secondary" onClick={template}>
            <FileDown size={15} />
            下载本项目配置模板
          </button>
        </div>
      </div>
      <ol>
        <li>
          下载本项目
          Excel，保留项目编号，填入授权机构、视图和字段。中软融鑫模板使用合成结构，需替换为现场实际定义。
        </li>
        <li>
          管理员在沙箱主机用 <code>--prepare</code> 将清单绑定到独立的 dbx 只读连接，或直接填 JSON 模板。用{' '}
          <code>--check</code> 核对配置和列定义。
        </li>
        <li>
          将本地配置文件的绝对路径设为服务环境变量 <code>RESOFT_DBX_CONFIG</code>
          ，再刷新数据源。浏览器不接收数据库口令。
        </li>
        <li>
          现场可先运行 <code>python3 -m server.dbx_onsite --doctor</code> 检查 dbx。没有 dbx
          时，继续使用合成演练库或只读 SQLite 快照，并用 <code>--accept</code> 写出验收记录。
        </li>
      </ol>
      <small>
        当前项目　{project}　服务端连接指纹工具　<code>python3 -m server.dbx_connector --help</code>
      </small>
    </section>
  )
}

function Toolbar({
  catalog,
  p,
  d,
  edit,
  change,
  settings,
  registration,
}: {
  catalog: Catalog
  p: Profile
  d: Draft
  edit: (x: Partial<Draft>) => void
  change: (id: string) => void
  settings: () => void
  registration: boolean
}) {
  const s = d.scope
  const set = (patch: Partial<Scope>) => edit({ scope: { ...s, ...patch } })
  return (
    <div className="mt-toolbar">
      <label>
        <span>
          <Database size={14} /> 数据源 {p.demo && <em>合成演练</em>}
        </span>
        <select aria-label="联测数据源" value={p.id} onChange={(e) => change(e.target.value)}>
          {catalog.profiles.map((v) => (
            <option key={v.id} value={v.id}>
              {v.label}
            </option>
          ))}
        </select>
      </label>
      <label>
        报告日
        <input
          type="date"
          aria-label="联测报告日"
          value={s.day}
          onChange={(e) => set({ day: e.target.value })}
        />
      </label>
      <div className="mt-choice">
        <span>机构范围</span>
        <details>
          <summary>
            {s.orgs.length ? (s.orgs.length === 1 ? s.orgs[0] : s.orgs.length + ' 家机构') : '选择机构'}
          </summary>
          <div>
            {p.orgs.length <= 40 && (
              <button
                className="link"
                onClick={() => set({ orgs: s.orgs.length === p.orgs.length ? [] : p.orgs })}
              >
                {s.orgs.length === p.orgs.length ? '清空' : '全选'}
              </button>
            )}
            {p.orgs.map((org) => (
              <label className="mt-check" key={org}>
                <input
                  type="checkbox"
                  value={org}
                  disabled={!s.orgs.includes(org) && s.orgs.length >= 40}
                  checked={s.orgs.includes(org)}
                  onChange={(e) =>
                    set({ orgs: e.target.checked ? [...s.orgs, org] : s.orgs.filter((x) => x !== org) })
                  }
                />
                {org}
              </label>
            ))}
          </div>
        </details>
      </div>
      <label>
        ETL 批次
        {p.demo ? (
          <select aria-label="联测批次" value={s.batch} onChange={(e) => set({ batch: e.target.value })}>
            {p.example?.batches.map((id) => (
              <option key={id}>{id}</option>
            ))}
          </select>
        ) : (
          <input
            aria-label="联测批次"
            maxLength={48}
            placeholder="批次代码"
            value={s.batch}
            onChange={(e) => set({ batch: e.target.value })}
          />
        )}
      </label>
      <button className="secondary" aria-pressed={registration} onClick={settings}>
        <Settings2 size={15} />
        连接配置
      </button>
    </div>
  )
}

function Review({ plan }: { plan: Preview }) {
  return (
    <>
      <div className="mt-heading">
        <h3>
          <ShieldCheck size={17} />
          联测预检
        </h3>
        <span className="mt-pill">{modes[plan.mode]}</span>
      </div>
      <div className="mt-note">
        {scopeLabel(plan.scope)}　·　{plan.views.length} 个视图　·　
        {plan.views.reduce((n, v) => n + v.rules, 0)} 条校验规则　·　{plan.metrics.length} 个复算指标
      </div>
      {plan.views.map((v) => (
        <details key={v.id}>
          <summary>
            {v.label}　{layers[v.layer]} · {v.unit} · {v.rules} 条规则
          </summary>
          <small>
            {v.books.length ? '制度依据　' + v.books.join('、') : '未绑定已发布的制度依据'}　
            {v.unmapped.length ? '未逐列比对　' + v.unmapped.join('、') : ''}
          </small>
          <pre>{v.sql}</pre>
        </details>
      ))}
      {Object.entries(plan.history).map(([layer, h]) => (
        <div className="mt-note" key={layer}>
          {h.name}　·　{h.unit}　·　SHA-256 {h.sha.slice(0, 16)}
          {h.unmapped.length > 0 && <small>未参与逐列比对　{h.unmapped.join('、')}</small>}
        </div>
      ))}
      <p className="mt-warning">
        {plan.mode === 'first' ? '新系统首次报送，将跳过历史比对。' : ''}
        请确认同批冻结视图、业务键和金额单位。仅验证已选指标和已配置规则，未覆盖的制度及采集要求仍需复核。
      </p>
    </>
  )
}

export default function MartDesk(props: Props) {
  const { mode, navigate, project, actor, model, visit, changed } = props
  const { can } = useAccess()
  const write = can('batch')
  const read = can('internal')
  const request = useCallback(martApi(project, actor), [project, actor])
  const [catalog, list] = useState<Catalog>()
  const [draft, set] = useState<Draft>()
  const [question, ask] = useState(props.focus?.question ?? '')
  const [queryView, chooseView] = useState<{ stamp: string; id: string }>()
  const [interpret, enable] = useState(!!model)
  const [step, go] = useState(0)
  const [registration, config] = useState(false)
  const [history, records] = useState(!write)
  const selectedRun = props.focus?.mart ? props.focus.id : undefined
  const [confirmed, preview] = useState<Preview>()
  const [result, show] = useState<Result>()
  const [job, setJob] = useState<Run>()
  const [error, fail] = useState('')
  const [note, tell] = useState('')
  const [busy, wait] = useState('')
  const shell = useRef<HTMLDivElement>(null)
  const locked = useRef(false)
  const scroll = () => requestAnimationFrame(() => shell.current?.scrollIntoView({ block: 'nearest' }))
  const top = () =>
    requestAnimationFrame(() => {
      if ((shell.current?.getBoundingClientRect().top ?? 0) < 0)
        shell.current?.scrollIntoView({ block: 'start' })
    })
  const clear = () => {
    fail('')
    tell('')
  }
  const refresh = useCallback(async () => {
    const data = await request<Catalog>('index')
    list(data)
    set((d) => d ?? data.drafts[data.profiles[0].id])
  }, [request])
  useEffect(() => {
    if (!read) return
    let live = true
    request<Catalog>('index')
      .then(async (data) => {
        if (live) {
          list(data)
          set(data.drafts[data.profiles[0].id])
          if (selectedRun) {
            const out = await request<Result>('result', { id: selectedRun })
            if (live) {
              records(false)
              show(out)
            }
          } else setJob(data.runs.find(running))
        }
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [request, read, selectedRun])
  const act: Do = async (label, fn) => {
    if (locked.current) return
    locked.current = true
    clear()
    wait(label)
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
      top()
    } finally {
      wait('')
      locked.current = false
    }
  }
  const jobKey = job?.id
  const changedRef = useRef(changed)
  changedRef.current = changed
  useEffect(() => {
    if (!jobKey) return
    let live = true
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      try {
        const status = await request<Run>('status', { id: jobKey })
        if (!live) return
        if (running(status)) {
          setJob(status)
          timer = setTimeout(poll, 850)
        } else {
          if (status.state === 'done') {
            const out = await request<Result>('result', { id: status.id })
            if (!live) return
            show(out)
            records(false)
            top()
            if (!status.demo) changedRef.current()
          } else fail(status.step)
          setJob(undefined)
          await refresh()
        }
      } catch (e) {
        if (live) {
          setJob(undefined)
          fail((e as Error).message)
        }
      }
    }
    timer = setTimeout(poll, 150)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [jobKey, request, refresh])
  if (!read) return <div className="mt-empty">此模块涉及内部数据，请使用具有内部底稿权限的项目账号。</div>
  if (!catalog || !draft)
    return (
      <div className="mt-empty">
        {error || '正在读取授权配置…'}
        {error && (
          <button className="link" onClick={() => act('重新加载', refresh)}>
            重试
          </button>
        )}
      </div>
    )
  const p = catalog.profiles.find((p) => p.id === draft.profile)
  const reset = (raw: Draft) => {
    set(raw)
    preview(undefined)
    go(0)
    config(false)
    records(false)
    show(undefined)
    clear()
    top()
  }
  const edit = (patch: Partial<Draft>) => {
    const next = { ...draft, ...patch }
    set(next)
    preview(undefined)
    clear()
    if (step === 3) go(0)
  }
  const save = () =>
    act('核对并保存方案', async () => {
      const saved = await request<{ revision: number; existing: boolean }>('save', {
        profile: draft.profile,
        draft,
      })
      await refresh()
      tell('方案 V' + saved.revision + (saved.existing ? ' 与上次相同，已保留' : ' 已保存'))
    })
  const preflight = () =>
    act('核验视图、规则与历史材料', async () => {
      const x = await request<Preview>('preview', { profile: draft.profile, draft })
      preview(x)
      go(3)
      top()
    })
  const run = () =>
    act('提交联测', async () => {
      if (!confirmed) return
      try {
        setJob(await request<Run>('run', { confirmed: true, token: confirmed.token }))
      } finally {
        preview(undefined)
        go(0)
        top()
      }
    })
  const current = mode === 'test' && result && !history && !job
  const panel = (p: Profile) => {
    const seed = catalog.drafts[p.id]
    const common = { p, d: draft, act, edit, seed, request }
    if (mode === 'query')
      return write ? (
        <MartQuery
          key={p.stamp + JSON.stringify(draft.scope)}
          project={project}
          question={question}
          ask={ask}
          view={queryView?.stamp === p.stamp ? queryView.id : undefined}
          select={(id) => chooseView({ stamp: p.stamp, id })}
          ai={interpret}
          enable={enable}
          profile={p}
          scope={draft.scope}
          bindings={draft.bindings}
          options={draft.options}
          model={!!model}
          act={act}
          request={request}
          refresh={refresh}
          logs={catalog.logs}
          test={() => navigate('test')}
        />
      ) : (
        <p className="mt-note">当前账号无数据库查询权限。</p>
      )
    return (
      <div className="mt-content">
        <div className="mt-heading">
          <div className="mt-nav">
            {steps.map((s, i) => (
              <button
                key={i}
                aria-current={step === i ? 'step' : undefined}
                className={step === i ? 'on' : ''}
                onClick={() => {
                  if (i === 3) preflight()
                  else {
                    go(i)
                    preview(undefined)
                    clear()
                  }
                }}
              >
                <span>{i + 1}</span>
                {s}
              </button>
            ))}
          </div>
          <button
            className="link"
            onClick={() => {
              records(true)
              clear()
            }}
          >
            <History size={16} />
            方案与记录
          </button>
        </div>
        {!p.views.some((v) => v.layer === 'mart') ? (
          <p className="mt-warning">此数据源只支持独立问数。联测需要配置一个集市视图。</p>
        ) : (
          <>
            {step === 0 && <MartSetup {...common} model={!!model} />}
            {step === 1 && <MartRules {...common} books={catalog.books} />}
            {step === 2 && <MartHistory {...common} project={project} />}
            {step === 3 && confirmed && <Review plan={confirmed} />}
            <div className="mt-actions">
              <label>
                方案名称
                <input
                  aria-label="联测方案名称"
                  value={draft.name}
                  maxLength={72}
                  onChange={(e) => edit({ name: e.target.value })}
                />
              </label>
              <button className="secondary" onClick={save}>
                <Save size={14} />
                保存方案
              </button>
              {step > 0 && (
                <button
                  className="link"
                  onClick={() => {
                    go(step - 1)
                    preview(undefined)
                    top()
                  }}
                >
                  <ArrowLeft size={14} />
                  上一步
                </button>
              )}
              {step < 2 && (
                <button
                  className="secondary"
                  onClick={() => {
                    go(step + 1)
                    clear()
                    top()
                  }}
                >
                  下一步
                  <ArrowRight size={14} />
                </button>
              )}
              {step === 3 ? (
                <button className="primary" onClick={run}>
                  <Play size={14} />
                  确认执行联测
                </button>
              ) : (
                <button className="primary" onClick={preflight} disabled={!ready(draft.scope)}>
                  <FileSearch size={15} />
                  联测预检
                </button>
              )}
            </div>
            {!ready(draft.scope) && <small>请在上方指定报告日、机构和 ETL 批次。</small>}
            {step === 0 && (
              <small>
                已选 {draft.bindings.length} 个视图。
                {bound(p, draft).some(hasOutput)
                  ? modes[draft.mode] || '请在历史报送中选择存量或首次报送。'
                  : '本次仅验证集市链路。'}
              </small>
            )}
          </>
        )}
      </div>
    )
  }
  return (
    <div ref={shell} className="mt-desk">
      {error && (
        <div className="mt-alert" role="alert">
          <AlertCircle size={17} />
          <span>{error}</span>
          <button onClick={() => fail('')} aria-label="关闭错误">
            <X size={16} />
          </button>
        </div>
      )}
      {note && (
        <div className="mt-success" role="status">
          <CheckCircle2 size={16} />
          {note}
        </div>
      )}
      {catalog.error && <div className="mt-warning">{catalog.error}</div>}
      {(catalog.notice || (p && practiceOrSnapshot(project, p))) && (
        <div className="mt-warning mt-fallback" role="status">
          <strong>{practiceNotice}</strong>
          {' '}
          <span>演练结果不能写入正式联测底稿。</span>
        </div>
      )}
      {catalog.profiles.every((item) => item.demo) && (
        <div className="mt-note">
          尚未配置现场只读连接，可继续使用合成演练库完成找表、汇总和单笔追查。
        </div>
      )}
      {busy && (
        <div className="mt-busy" role="status">
          <LoaderCircle className="mt-spin" size={15} />
          {busy}…
        </div>
      )}
      <fieldset disabled={!!busy} className="mt-fields">
        {mode === 'test' && job ? (
          <div className="mt-progress">
            <LoaderCircle className="mt-spin" size={28} />
            <h3>
              {job.name} · {job.batch}
            </h3>
            <p>{job.step}</p>
            <button
              className="secondary"
              disabled={job.state === 'stopping'}
              onClick={() =>
                act('请求停止', async () => setJob(await request<Run>('cancel', { id: job.id })))
              }
            >
              停止联测
            </button>
          </div>
        ) : current && result ? (
          <MartOutcome
            key={result.run.id}
            project={project}
            data={result}
            request={request}
            act={act}
            visit={visit}
            changed={changed}
            back={() => {
              show(undefined)
              records(!write)
              go(0)
              clear()
              top()
            }}
            reuse={() => {
              if (catalog.profiles.find((x) => x.id === result.draft.profile)?.stamp !== result.draft.stamp) {
                fail('授权配置已变更，请重新建立方案')
                return
              }
              reset(result.draft)
              tell('已载入上轮口径，请核实 ETL 批次并重新预检。')
            }}
            split={(orgs) => {
              if (catalog.profiles.find((x) => x.id === result.draft.profile)?.stamp !== result.draft.stamp) {
                fail('授权配置已变更，请重新建立方案')
                return
              }
              const uploaded = Object.values(result.draft.history).some(
                (item) => item && !('example' in item.source && item.source.example),
              )
              reset({
                ...result.draft,
                scope: { ...result.draft.scope, orgs },
                history: uploaded ? {} : result.draft.history,
              })
              if (uploaded) {
                go(2)
                tell('已载入机构 ' + orgs.join('、') + ' 的续跑口径。原历史材料含其他机构，请按当前机构重新导入后再预检。')
                return
              }
              tell('已载入机构 ' + orgs.join('、') + ' 的续跑口径，请重新预检。')
            }}
          />
        ) : history && mode === 'test' ? (
          <div className="mt-content">
            <div className="mt-heading">
              <h3>
                <History size={17} />
                方案与记录
              </h3>
              {write && (
                <button className="link" onClick={() => records(false)}>
                  返回联测
                </button>
              )}
            </div>
            {write && (
              <details open={catalog.plans.length > 0}>
                <summary>已保存的联测方案 · {catalog.plans.length}</summary>
                {catalog.plans.map((x) => (
                  <button
                    className="mt-saved"
                    key={x.id}
                    onClick={() =>
                      act('读取方案', async () => reset(await request<Draft>('open', { id: x.id })))
                    }
                  >
                    <FolderOpen size={16} />
                    {x.name} · V{x.revision}
                    <small>
                      {x.actor}　{formatTime(x.created)}
                    </small>
                    <ChevronRight size={15} />
                  </button>
                ))}
              </details>
            )}
            <div className="mt-table">
              <table>
                <thead>
                  <tr>
                    <th>方案 / 报送方式</th>
                    <th>报告日 / 批次</th>
                    <th>操作人 / 提交</th>
                    <th>检出</th>
                    <th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {catalog.runs.map((r) => (
                    <tr key={r.id}>
                      <td>
                        {r.name}
                        <small>
                          {r.demo ? '演练 · ' : ''}
                          {modes[r.mode]}
                        </small>
                      </td>
                      <td>
                        {r.day}
                        <small>{r.batch}</small>
                      </td>
                      <td>
                        {r.actor}
                        <small>{formatTime(r.created)}</small>
                      </td>
                      <td>
                        {r.state === 'done'
                          ? r.groups + ' 组 / ' + r.issues + (r.step.includes('抽样') ? ' 项抽样' : ' 项')
                          : '—'}
                      </td>
                      <td>
                        {r.state === 'done' ? (
                          <button
                            className="link"
                            onClick={() =>
                              act('读取既有底稿', async () => {
                                show(await request<Result>('result', { id: r.id }))
                                records(false)
                                top()
                              })
                            }
                          >
                            {r.step.includes('抽样') ? '查看抽样' : '查看结果'}
                            <ChevronRight size={14} />
                          </button>
                        ) : running(r) ? (
                          <button className="link" onClick={() => setJob(r)}>
                            查看进度
                          </button>
                        ) : (
                          r.step
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!catalog.runs.length && <p>尚无联测批次。</p>}
            </div>
          </div>
        ) : !p || p.stamp !== draft.stamp ? (
          <div className="mt-empty">
            数据源已更改。
            <button className="link" onClick={() => reset(catalog.drafts[catalog.profiles[0].id])}>
              重新选择
            </button>
          </div>
        ) : (
          <>
            <Toolbar
              catalog={catalog}
              p={p}
              d={draft}
              edit={edit}
              change={(id) => reset(catalog.drafts[id])}
              settings={() => {
                config(!registration)
                clear()
                scroll()
              }}
              registration={registration}
            />
            {registration ? (
              <>
                <Registration
                  key={p.stamp}
                  p={p}
                  project={project}
                  catalog={catalog}
                  act={act}
                  request={request}
                  close={() => config(false)}
                />
                <button
                  className="link mt-refresh"
                  onClick={() =>
                    act('刷新项目授权', async () => {
                      await refresh()
                      tell('已刷新当前项目的数据源')
                    })
                  }
                >
                  刷新数据源
                </button>
              </>
            ) : (
              panel(p)
            )}
          </>
        )}
      </fieldset>
    </div>
  )
}
