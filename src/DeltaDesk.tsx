import { useState, useEffect, useMemo, useRef } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronRight,
  ClipboardList,
  FileSearch,
  FileDown,
  Plus,
  RefreshCw,
  Save,
} from 'lucide-react'
import { Allocation } from './DeltaParts'
import { Spinner } from './common'
import { exportFile } from './extract'
import { batchApi } from './batch'
import { useAccess } from './Access'
import { Choose } from './DeltaChoose'
import { QualityOrigin } from './DeltaQuality'
import { Causes } from './DeltaCause'
import { Recalc, Totals } from './DeltaRecalc'
import { Summary, Register, Review } from './DeltaReview'
import {
  client,
  source,
  type Scope,
  type Props,
  type Workspace,
  type Study,
  type Snapshot,
  type Header,
  type Detail,
  type Proof,
  type Form,
} from './deltas'
import './meeting.css'
import './rulebook.css'
import './deltas.css'

const steps = ['选取差异', '独立复算', '归因与措施', '提报核查']
type Filter = { family?: string; ticket?: string }
export default function DeltaDesk(props: Props) {
  const { project, actor, active, focus, changed, message } = props
  const { can } = useAccess()
  const writer = can('issue') && can('analysis')
  const call = useMemo(() => client(project, actor), [project, actor])
  const [dirty, mark] = useState(false),
    [busy, wait] = useState(false),
    [error, fail] = useState(''),
    [step, stage] = useState(0)
  const [db, store] = useState<Workspace>(),
    [detail, show] = useState<Detail>(),
    [x, set] = useState<Study>()
  const [history, archive] = useState(!writer),
    [idx, select] = useState(0),
    [yes, agree] = useState(false),
    [note, write] = useState('')
  const [initial, pick] = useState<string>(),
    [rev, bump] = useState(0),
    [filter, apply] = useState<Filter>({})
  const seen = useRef<Props['focus']>(undefined)
  function top() {
    window.scrollTo(0, 0)
    document.querySelector('main')?.scrollTo(0, 0)
  }
  function go(n: number) {
    stage(n)
    fail('')
    top()
  }
  function act(fn: () => Promise<void>) {
    if (busy) return
    wait(true)
    fail('')
    fn()
      .catch((e) => {
        fail(e.message)
        top()
      })
      .finally(() => wait(false))
  }
  function discard() {
    return !dirty || window.confirm('继续操作会替换正在编制的调查。未保存的输入将丢失。')
  }
  function reset(id?: string) {
    pick(id)
    set(undefined)
    mark(false)
    agree(false)
    write('')
    select(0)
    bump((v) => v + 1)
    archive(false)
    go(0)
  }
  async function load(f: Filter = {}) {
    const db = await call<Workspace>('index', f)
    apply(f)
    store(db)
    bump((v) => v + 1)
    return db
  }
  async function read(id: string, n?: number) {
    const result = await call<Detail>('detail', { id, revision: n })
    show(result)
    archive(true)
    top()
  }
  function open(id: string, n?: number) {
    act(() => read(id, n))
  }
  function list(f: Filter = {}) {
    act(async () => {
      await load(f)
      archive(true)
      show(undefined)
      top()
    })
  }
  function begin(data: Snapshot, record?: Header) {
    set({ ...data, form: data.proof.form, fresh: true, record })
    select(0)
    agree(false)
    write('')
    mark(false)
    archive(false)
    go(1)
  }
  async function inquire(scope: Scope, live = () => true) {
    if (
      x &&
      x.facts.run.id === scope.run &&
      x.facts.run.view === scope.view &&
      x.facts.run.quality?.pin.token === scope.quality?.token &&
      x.facts.items.length === scope.keys.length &&
      x.facts.items.every((v, i) => v.k === scope.keys[i]) &&
      dirty
    ) {
      archive(false)
      go(1)
      return
    }
    if (scope.keys.length === 1 || scope.quality) {
      const known = await call<{ items: Record<string, { id: string }> }>('assigned', scope)
      if (!live()) return
      if (scope.keys.length > 1 && Object.keys(known.items).length)
        throw Error('有业务键已经归入其他调查，请刷新双侧命中核对后选择未调查项。')
      const prior = known.items[scope.keys[0]]
      if (prior) {
        if (!discard()) return
        await read(prior.id)
        return
      }
    }
    if (!discard()) return
    const data = await call<Snapshot>('analyze', scope)
    if (live()) begin(data)
  }
  useEffect(() => {
    if (!active) return
    const target = focus && seen.current !== focus ? focus : undefined
    let live = true
    async function refresh() {
      wait(true)
      fail('')
      try {
        const f = target ? (target.ticket ? { ticket: target.ticket } : {}) : filter
        const data = await call<Workspace>('index', f)
        if (!live) return
        if (target) seen.current = target
        store(data)
        apply(f)
        bump((v) => v + 1)
        if (target?.ticket) {
          show(undefined)
          archive(true)
          return
        }
        if (target?.id) {
          await read(target.id)
          return
        }
        if (target?.run && (target.k || target.keys?.length)) {
          const scope = {
            run: target.run,
            view: target.view || 'results',
            keys: target.keys?.length ? target.keys : [target.k!],
            quality: target.quality,
          }
          if (writer) {
            await inquire(scope, () => live)
            return
          }
        }
        if (target) {
          const run = data.runs.find((v) => v.id === target.run)
          if (!writer || (!run && target.run)) {
            if (target.run) {
              const r = await batchApi<{ family: string }>(project, 'detail', { id: target.run }).catch(
                () => null,
              )
              if (r?.family) await load({ family: r.family })
            }
            show(undefined)
            archive(true)
            return
          }
          if (discard()) reset(run?.id)
          return
        }
        if (detail && history) {
          const v = await call<Detail>('detail', { id: detail.record.id })
          if (live) show(v)
        }
      } catch (e) {
        if (live) fail((e as Error).message)
      } finally {
        if (live) wait(false)
      }
    }
    void refresh()
    return () => {
      live = false
    }
  }, [active, focus, call])
  useEffect(() => {
    changed(dirty)
    if (!dirty) return
    const guard = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [dirty, changed])
  function edit(diff: Partial<Form>) {
    if (!x) return
    set({ ...x, form: { ...x.form, ...diff }, fresh: x.fresh && !('answers' in diff) })
    agree(false)
    mark(true)
    fail('')
  }
  const checkParts = (updates?: Form['allocations']) =>
    act(async () => {
      if (!x) return
      const form = updates ? { ...x.form, allocations: updates } : x.form
      const proof = await call<Proof>('preview', { ...source(x), form })
      set({ ...x, proof, form: proof.form, fresh: true })
      if (updates) mark(true)
      agree(false)
    })
  async function preview(n = step) {
    if (!x) return
    const proof = await call<Proof>('preview', { ...source(x), form: x.form })
    set({ ...x, proof, form: proof.form, fresh: true })
    agree(false)
    go(n)
  }
  async function draft() {
    if (!x) return
    const record = await call<Header>('save', { ...source(x), form: x.form })
    set({ ...x, record })
    mark(false)
    message('调查草稿已保存 · R' + record.current)
    await load()
  }
  async function finish(r: Header) {
    if (x?.record?.id === r.id) {
      mark(false)
      set(undefined)
      stage(0)
    }
    message(r.title + ' · ' + r.state)
    await load()
    await read(r.id)
    await props.refresh()
  }
  async function submit() {
    if (!x) return
    const record = await call<Header>('submit', {
      ...source(x),
      form: x.form,
      proof: x.proof.digest,
      note,
      confirmed: yes,
    })
    set(undefined)
    mark(false)
    stage(0)
    await finish(record)
  }
  function move(i: number) {
    if (i === step) return
    if (i === 0) {
      go(0)
      return
    }
    if (i === 3 || (i === 2 && step === 1)) act(() => preview(i))
    else go(i)
  }
  const h = x?.facts.run
  return (
    <div className="mt-work rb-desk dt-desk" aria-busy={busy}>
      <div className="mt-title">
        <div>
          <h1>差异调查</h1>
          <p>从两侧原始记录核实差额，区分历史报送、加工、调整和台账缺口</p>
        </div>
        <div className="mt-opts">
          {busy && <Spinner />}
          {db && !db.runs.length && (
            <button
              className="secondary"
              disabled={busy}
              onClick={() => act(() => exportFile(project, 'replayLab', {}))}
            >
              <FileDown size={15} />
              下载两版回放练习
            </button>
          )}
          <button
            className="mt-nudge"
            disabled={busy}
            aria-label="刷新调查"
            onClick={() =>
              act(async () => {
                await load(filter)
                if (history && detail) await read(detail.record.id)
              })
            }
          >
            <RefreshCw size={15} />
          </button>
          {writer && (
            <button
              className="primary"
              disabled={busy}
              onClick={() => {
                if (discard()) reset()
              }}
            >
              <Plus size={15} />
              新建调查
            </button>
          )}
        </div>
      </div>
      <div className="mt-mode">
        {writer && (
          <button
            disabled={busy}
            className={!history ? 'current' : ''}
            onClick={() => {
              archive(false)
              fail('')
            }}
          >
            <FileSearch size={15} />
            差异核实{dirty && <i title="尚未保存" />}
          </button>
        )}
        <button disabled={busy} className={history ? 'current' : ''} onClick={() => list()}>
          <ClipboardList size={15} />
          调查记录{!!db?.active && <span>{db.active} 待办理</span>}
        </button>
        {db && (
          <small>
            {db.team ? '团队项目 · 独立复核' : '单机工作区'}　·　{db.runs.length} 个批次版本含差异
          </small>
        )}
      </div>
      {error && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      {db && (
        <fieldset disabled={busy}>
          {history ? (
            detail ? (
              <Review
                key={[detail.record.digest, detail.revision, detail.later?.id, detail.later?.sha].join(':')}
                d={detail}
                act={act}
                call={call}
                props={props}
                open={open}
                team={db.team}
                close={() => show(undefined)}
                edit={() => {
                  if (discard()) begin({ facts: detail.facts, proof: detail.proof }, detail.record)
                }}
                finish={finish}
              />
            ) : (
              <Register
                key={rev}
                filter={filter}
                clear={() => list()}
                db={db}
                act={act}
                call={call}
                open={open}
              />
            )
          ) : (
            <>
              <div className="mt-stepper">
                <div className="mt-steps">
                  {steps.map((v, i) => (
                    <button
                      className={i < step ? 'done' : i === step ? 'now' : ''}
                      key={v}
                      disabled={!x && i > 0}
                      onClick={() => move(i)}
                    >
                      <span>{i < step ? <Check size={13} /> : i + 1}</span>
                      {v}
                      {i < 3 && <ChevronRight size={13} />}
                    </button>
                  ))}
                </div>
                <div className="mt-opts">
                  {step > 0 && (
                    <button className="link" onClick={() => move(step - 1)}>
                      <ArrowLeft size={14} />
                      上一步
                    </button>
                  )}
                  {step > 0 && x && (
                    <button className="secondary" disabled={!dirty && !!x.record} onClick={() => act(draft)}>
                      <Save size={15} />
                      {dirty || !x.record ? '保存调查草稿' : '已保存 R' + x.record?.current}
                    </button>
                  )}
                  {(step === 1 || step === 2) && (
                    <button className="primary" onClick={() => move(step + 1)}>
                      {step === 1 ? '核实原因' : '预检处置'}
                      <ArrowRight size={15} />
                    </button>
                  )}
                </div>
              </div>
              {step === 0 && (
                <Choose
                  db={db}
                  key={rev}
                  props={props}
                  initial={x?.facts.run.id || initial}
                  call={call}
                  open={open}
                  family={(family) => list({ family })}
                  start={(scope) => act(() => inquire(scope))}
                />
              )}
              {step > 0 && x && h && (
                <>
                  <div className="mt-subhead rb-summary">
                    <span>
                      {h.demo && <b className="rb-flag">合成演练　</b>}
                      {h.name} · V{h.revision}　{h.date}　{h.scheme} · {h.grain}
                    </span>
                    <button className="link" onClick={() => props.batch(h.id)}>
                      打开原批次
                      <ArrowUpRight size={14} />
                    </button>
                  </div>
                  {step !== 3 && <QualityOrigin info={h.quality} />}
                  {step !== 2 && <Totals proof={x.proof} dirty={!x.fresh} />}
                  {step === 1 && (
                    <Recalc
                      x={x}
                      project={project}
                      act={act}
                      edit={edit}
                      call={call}
                      idx={idx}
                      select={select}
                      refresh={() => act(() => preview())}
                      updateProof={(proof) => {
                        set({ ...x, proof, form: proof.form, fresh: true })
                        agree(false)
                        mark(true)
                        fail('')
                      }}
                    />
                  )}
                  {step === 2 && (
                    <>
                      <label>
                        调查标题
                        <input
                          value={x.form.title}
                          maxLength={120}
                          onChange={(e) => edit({ title: e.target.value })}
                        />
                      </label>
                      <Allocation {...{ x, edit, act, call }} project={props.project} check={checkParts} />
                      <Causes x={x} edit={edit} db={db} act={act} call={call} props={props} />
                      <div className="mt-subhead">
                        <small>先记录证据与处理范围。无法确定原因时可保存草稿，稍后继续。</small>
                        <button className="primary" onClick={() => move(3)}>
                          核查提报条件
                          <ArrowRight size={14} />
                        </button>
                      </div>
                    </>
                  )}
                  {step === 3 && (
                    <>
                      {x.proof.missing.length > 0 && (
                        <div className="mt-alert">
                          <strong>尚有 {x.proof.missing.length} 项待核实</strong>
                          {x.proof.missing.slice(0, 8).map((v, i) => (
                            <p key={i}>{v}</p>
                          ))}
                          <button className="link" onClick={() => go(2)}>
                            补充调查
                          </button>
                        </div>
                      )}
                      <Summary d={x} />
                      <section className="mt-card">
                        <h2>{x.proof.high || x.record?.high ? '提交专项核查' : '提交差异复核'}</h2>
                        <p>
                          关联问题 {x.facts.links.length} 项，提交后须完成调查验证才能关闭问题和签收批次。
                          {!db.team && '单机模式记录经办姓名，无法核验人员身份，正式复核请使用团队模式。'}
                        </p>
                        <label>
                          提报说明
                          <input
                            value={note}
                            maxLength={1200}
                            placeholder="补充说明待核实依据或核查范围"
                            onChange={(e) => write(e.target.value)}
                          />
                        </label>
                        <label className="mt-check">
                          <input type="checkbox" checked={yes} onChange={(e) => agree(e.target.checked)} />
                          已核对原始记录、实际凭据、金额单位和适用范围。提交仅登记调查，不执行调整或正式报送。
                        </label>
                        <div className="mt-subhead">
                          <button className="link" onClick={() => move(1)}>
                            查看逐笔复算
                          </button>
                          <button
                            className="primary"
                            disabled={!!x.proof.missing.length || !yes}
                            onClick={() => act(submit)}
                          >
                            确认提交
                          </button>
                        </div>
                      </section>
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
