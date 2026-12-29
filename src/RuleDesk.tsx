import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft,
  BookCheck,
  Check,
  ChevronRight,
  FlaskConical,
  Plus,
  RefreshCw,
  Save,
  Sparkles,
} from 'lucide-react'
import { useAccess } from './Access'
import { Spinner } from './common'
import {
  client,
  payload,
  tally,
  interval,
  type RuleProps,
  type Workspace,
  type Header,
  type Detail,
  type Work,
  type Input,
  type Proof,
  type RuleConflict,
  type Draft,
} from './rulebook'
import { RulePrep } from './RulePrep'
import { Design } from './RuleDesign'
import { Catalogue, RecordView, Decisions } from './RuleArchive'
import { Results } from './RuleProof'
import './meeting.css'
import './rulebook.css'

const steps = ['发文与接口', '编制规则', '造数验证', '确认发布']
export default function RuleDesk(props: RuleProps) {
  const { project, actor, model, active, focus, message, changed } = props
  const allow = useAccess().can('analysis')
  const call = useMemo(() => client(project, actor), [project, actor])
  const [db, store] = useState<Workspace>(),
    [busy, wait] = useState(false),
    [error, fail] = useState('')
  const [edition, display] = useState<Detail>(),
    [history, archive] = useState(!allow)
  const [w, set] = useState<Work>(),
    [dirty, modify] = useState(false)
  const [block, showConflict] = useState<{ conflict: RuleConflict; plan: Draft }>()
  const [step, stage] = useState(0),
    [row, choose] = useState(0),
    [asset, pick] = useState<string>(),
    [revision, bump] = useState(0)
  const [different, stale] = useState(false)
  const [note, write] = useState(''),
    [ok, confirm] = useState(false)
  const seen = useRef<RuleProps['focus']>(undefined)
  const pageTop = useRef<HTMLDivElement>(null)
  function top() {
    window.scrollTo(0, 0)
    pageTop.current?.closest('main')?.scrollTo(0, 0)
  }
  function go(k: number) {
    stage(k)
    fail('')
    top()
  }
  function act(fn: () => Promise<void>) {
    if (busy) return
    fail('')
    wait(true)
    fn()
      .catch((e) => {
        fail(e.message)
        top()
      })
      .finally(() => wait(false))
  }
  async function load() {
    const db = await call<Workspace>('index')
    store(db)
    return db
  }
  function read(id: string) {
    return call<Detail>('detail', { id }).then((d) => {
      display(d)
      archive(true)
      top()
    })
  }
  function abandon() {
    return !dirty || window.confirm('此操作会替换尚未保存的规则草稿。继续操作将丢弃修改。')
  }
  function fresh(id?: string) {
    if (!abandon()) return
    stale(false)
    pick(id)
    bump((v) => v + 1)
    set(undefined)
    archive(false)
    display(undefined)
    modify(false)
    confirm(false)
    write('')
    go(0)
  }
  useEffect(() => {
    if (!active) return
    const next = focus && focus !== seen.current ? focus : undefined
    if (next) seen.current = next
    let live = true
    async function fetchData() {
      wait(true)
      fail('')
      try {
        const data = await call<Workspace>('index')
        if (!live) return
        store(data)
        if (next?.asset && allow) {
          fresh(next.asset)
          return
        }
        if (next) {
          archive(true)
          display(undefined)
        }
        const id = next ? next.id : edition?.record.id
        if (id) {
          const d = await call<Detail>('detail', { id })
          if (live) display(d)
        }
      } catch (e) {
        if (live) fail((e as Error).message)
      } finally {
        if (live) wait(false)
      }
    }
    void fetchData()
    return () => {
      live = false
    }
  }, [active, focus, call])
  useEffect(() => {
    changed(dirty)
    if (!dirty) return
    function guard(e: BeforeUnloadEvent) {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [dirty, changed])
  function edit(diff: Partial<Draft>) {
    if (!w) return
    set({ ...w, plan: { ...w.plan, ...diff }, proof: null })
    confirm(false)
    modify(true)
    fail('')
  }
  function analyze(input: Input) {
    if (w && dirty && !abandon()) return
    act(async () => {
      const r = await call<Work>('analyze', { input })
      if (r.plan.demo) {
        r.plan.scope =
          input.source.kind === 'demo' && input.source.example === 'blank'
            ? '合成练习 · 单日客户分类全量 · 按记录号复测'
            : '合成练习 · 贷款明细全量 · 月末时点'
        r.plan.start = db!.day.slice(0, 4) + '-01-01'
      }
      stale(false)
      set({ ...r, revision: 0 })
      choose(0)
      modify(true)
      write('')
      confirm(false)
      go(1)
    })
  }
  function revise() {
    if (!edition || !abandon()) return
    const { record: r, analysis, plan } = edition
    stale(false)
    set({ series: r.series, revision: r.revision, analysis, plan })
    pick(undefined)
    bump((v) => v + 1)
    choose(0)
    modify(false)
    archive(false)
    confirm(false)
    write('')
    go(1)
  }
  async function preview(tests?: Draft['tests']) {
    if (!w) return
    const next = tests ? { ...w, plan: { ...w.plan, tests } } : w
    const proof = await call<Proof | { conflict: RuleConflict }>('preview', {
      ...payload(next),
      traceConflicts: true,
    })
    if ('conflict' in proof) {
      showConflict({ conflict: proof.conflict, plan: w.plan })
      go(1)
      return
    }
    showConflict(undefined)
    set({ ...next, proof })
    if (tests) {
      modify(true)
      confirm(false)
    }
    go(2)
  }
  async function save() {
    if (!w) return
    const r = await call<Header>('save', payload(w))
    set({ ...w, revision: r.revision })
    modify(false)
    message('草稿已保存 · R' + r.revision)
    await load()
  }
  async function handle(r: Header) {
    message(r.title + ' · R' + r.revision + ' ' + r.state)
    await load()
    await read(r.id)
  }
  async function publish() {
    if (!w?.proof) return
    const r = await call<Header>('submit', { ...payload(w), proof: w.proof.proof, note, confirmed: ok })
    set(undefined)
    modify(false)
    write('')
    confirm(false)
    stage(0)
    pick(undefined)
    bump((v) => v + 1)
    await handle(r)
  }
  function open(id: string) {
    act(() => read(id))
  }
  const t = w && tally(w)
  const permit = (i: number) =>
    i === 0 || (!different && !!w && (i === 1 || (!!w.proof && (i === 2 || !w.proof.pending.length))))
  return (
    <div className="mt-work rb-desk" ref={pageTop} aria-busy={busy}>
      <div className="mt-title">
        <div>
          <h1>质量规则</h1>
          <p>从发文确认字段约束，验证检查结果并追踪整改</p>
        </div>
        <div className="mt-opts">
          {busy && <Spinner />}
          <button
            disabled={busy}
            className="mt-nudge"
            aria-label="刷新质量规则"
            onClick={() =>
              act(async () => {
                await load()
                if (history && edition) await read(edition.record.id)
              })
            }
          >
            <RefreshCw size={15} />
          </button>
          {allow && (
            <button className="primary" disabled={busy} onClick={() => fresh()}>
              <Plus size={16} />
              新建规则集
            </button>
          )}
        </div>
      </div>
      <div className="mt-mode">
        {allow && (
          <button
            disabled={busy}
            className={!history ? 'current' : ''}
            onClick={() => {
              archive(false)
              fail('')
            }}
          >
            <Sparkles size={15} />
            规则编制{dirty && <i title="草稿未保存" />}
          </button>
        )}
        <button
          disabled={busy}
          className={history ? 'current' : ''}
          onClick={() => {
            archive(true)
            display(undefined)
            act(async () => {
              await load()
            })
          }}
        >
          <BookCheck size={15} />
          规则版本{!!db?.reviews && <span>{db.reviews} 待复核</span>}
        </button>
        {db && (
          <small>
            {db.published} 个发布记录 · {db.team ? '独立复核' : '单机工作区'}
          </small>
        )}
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {db && (
        <fieldset disabled={busy}>
          {history ? (
            edition ? (
              <RecordView
                key={edition.record.digest + edition.record.state}
                d={edition}
                day={db.day}
                props={props}
                open={open}
                close={() => display(undefined)}
                revise={revise}
                act={act}
                call={call}
                handle={handle}
              />
            ) : (
              <Catalogue db={db} call={call} act={act} open={open} />
            )
          ) : (
            <>
              <div className="mt-stepper">
                <div className="mt-steps">
                  {steps.map((v, i) => (
                    <button
                      key={v}
                      disabled={!permit(i)}
                      className={i === step ? 'now' : i < step ? 'done' : ''}
                      onClick={() => go(i)}
                    >
                      <span>{i < step ? <Check size={13} /> : i + 1}</span>
                      {v}
                      {i < 3 && <ChevronRight size={13} />}
                    </button>
                  ))}
                </div>
                <div className="mt-opts">
                  {step > 0 && (
                    <button className="link" onClick={() => go(step - 1)}>
                      <ArrowLeft size={14} />
                      上一步
                    </button>
                  )}
                  {w && step > 0 && (
                    <button className="secondary" disabled={!dirty} onClick={() => act(save)}>
                      <Save size={14} />
                      {dirty ? '保存草稿' : '已保存 R' + w.revision}
                    </button>
                  )}
                  {w && step === 1 && (
                    <button
                      className="primary"
                      disabled={!t?.rules.length}
                      onClick={() => act(() => preview())}
                    >
                      <FlaskConical size={15} />
                      运行正反例
                    </button>
                  )}
                  {w && step === 2 && (
                    <button className="primary" disabled={!permit(3)} onClick={() => go(3)}>
                      核对发布
                      <ChevronRight size={15} />
                    </button>
                  )}
                </div>
              </div>
              <div hidden={step !== 0}>
                <RulePrep
                  key={revision}
                  db={db}
                  asset={asset}
                  sourceTask={props.sourceTask}
                  analyze={analyze}
                  call={call}
                  didEdit={() => {
                    if (w) stale(true)
                    modify(true)
                  }}
                />
              </div>
              {w && step > 0 && (
                <>
                  <div className="mt-subhead rb-summary">
                    <span>
                      {w.plan.demo && <b className="rb-flag">合成演练　</b>}
                      {w.analysis.document.title}　→　{w.analysis.target.label}
                    </span>
                    <small>
                      {w.analysis.target.fields.length} 字段 · 选取 {t!.total}/{w.analysis.document.total} 段
                      · 命中候选 {t!.candidates} 段
                    </small>
                  </div>
                  {step === 1 && (
                    <Design
                      key={project + '-' + w.series + '-' + w.analysis.stamp}
                      project={project}
                      work={w}
                      conflict={block?.plan === w.plan ? block.conflict : undefined}
                      edit={edit}
                      model={model}
                      act={act}
                      call={call}
                      selected={row}
                      select={choose}
                    />
                  )}
                  {step === 2 && w.proof && (
                    <Results
                      plan={w.plan}
                      proof={w.proof}
                      analysis={w.analysis}
                      rerun={preview}
                      back={(ref) => {
                        choose(w.plan.items.findIndex((d) => d.ref === ref))
                        go(1)
                      }}
                    />
                  )}
                  {step === 3 && w.proof && (
                    <>
                      <div className="mt-card">
                        <header className="mt-card-head">
                          <h2>
                            {w.plan.title} · R{w.revision + 1}
                          </h2>
                          <small>编制人　{actor}</small>
                        </header>
                        <div className="mt-preview">
                          <strong>{interval(w.plan)}</strong>　{w.plan.scope}
                          <p>
                            业务键　{w.plan.keys.join(' + ') || '未配置'}　·　{t!.rules.length} 项检查　·　
                            {w.proof.tests.passed} 个用例预期一致
                          </p>
                        </div>
                        {!!w.proof.alerts.length && (
                          <div className="mt-caution">
                            {w.proof.alerts.map((v) => (
                              <p key={v}>{v}</p>
                            ))}
                          </div>
                        )}
                        <label>
                          发布依据
                          <input
                            maxLength={500}
                            value={note}
                            onChange={(e) => write(e.target.value)}
                            placeholder="注明核对记录、适用范围与人工核验责任"
                          />
                        </label>
                        <label className="mt-check">
                          <input type="checkbox" checked={ok} onChange={(e) => confirm(e.target.checked)} />
                          我已核对条款、字段、例外与正反例。
                          {db.team
                            ? '提交后由其他成员复核发布。'
                            : '当前为单机模式，由本人确认后发布，未经过团队独立复核。'}
                        </label>
                        <div className="mt-subhead">
                          <small>仅覆盖所选条款中的执行项。不会替代人工核验或自动报送。</small>
                          <button
                            className="primary"
                            disabled={!ok || !note.trim()}
                            onClick={() => act(publish)}
                          >
                            {db.team ? '提交复核' : '发布到项目'}
                          </button>
                        </div>
                      </div>
                      <Decisions a={w.analysis} p={w.plan} />
                    </>
                  )}
                </>
              )}
            </>
          )}
        </fieldset>
      )}
    </div>
  )
}
