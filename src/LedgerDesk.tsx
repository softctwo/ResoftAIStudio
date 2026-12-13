import { useState, useEffect, useMemo, useRef } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  BookOpenCheck,
  Check,
  ChevronRight,
  ClipboardList,
  Plus,
  RefreshCw,
  Save,
} from 'lucide-react'
import { useAccess } from './Access'
import { Spinner } from './common'
import { Begin, Design } from './LedgerDesign'
import { Grid, Totals } from './LedgerGrid'
import { Summary, Archive, Review, Confirm } from './LedgerReview'
import {
  source,
  client,
  type Query,
  type Entry,
  type Draft,
  type Packet,
  type Detail,
  type Initial,
  type Props,
  type Workspace,
} from './ledgers'
import './meeting.css'
import './ledgers.css'

const steps = ['字段来源', '台账设计', '逐笔登记', '查重与提交']
function top() {
  window.scrollTo(0, 0)
  document.querySelector('main')?.scrollTo(0, 0)
}
export default function LedgerDesk(props: Props) {
  const { actor, project, active, changed, focus, message } = props
  const { can } = useAccess()
  const editor = can('batch')
  const call = useMemo(() => client(project, actor), [project, actor])
  const [db, load] = useState<Workspace>(),
    [d, work] = useState<Draft>(),
    [step, go] = useState(0),
    [dirty, mark] = useState(false)
  const [history, view] = useState(!editor),
    [detail, display] = useState<Detail>(),
    [query, setQuery] = useState<Query>({})
  const [busy, wait] = useState(false),
    [error, fail] = useState(''),
    [seq, bump] = useState(0)
  const seen = useRef<Props['focus']>(undefined)
  function confirm() {
    return !dirty || window.confirm('当前台账尚有未保存修改，继续将替换编制内容。')
  }
  function move(n: number) {
    go(n)
    top()
    fail('')
  }
  function reset() {
    work(undefined)
    mark(false)
    view(false)
    move(0)
    bump((n) => n + 1)
  }
  function start(base: Initial, record?: Entry) {
    work({ form: base.form, rows: base.rows, alerts: base.alerts, stored: record ? base.rows : [], record })
    mark(!record)
    view(false)
    move(1)
    bump((n) => n + 1)
  }
  function act(job: () => Promise<void>) {
    if (busy) return
    wait(true)
    fail('')
    job()
      .catch((e) => {
        fail(e.message)
        top()
      })
      .finally(() => wait(false))
  }
  async function refresh(q: Query = {}) {
    const result = await call<Workspace>('index', q)
    load(result)
    setQuery(q)
  }
  async function read(id: string, n?: number) {
    display(await call<Detail>('detail', { id, revision: n }))
    view(true)
    top()
  }
  function open(id: string, n?: number) {
    act(() => read(id, n))
  }
  function list(q: Query = {}) {
    act(async () => {
      await refresh(q)
      display(undefined)
      view(true)
      top()
    })
  }
  async function finish(record: Entry) {
    if (d?.record?.id === record.id) {
      work(undefined)
      mark(false)
      go(0)
    }
    message(record.name + ' · ' + record.state)
    await refresh()
    await read(record.id)
  }
  function edit(v: Partial<Initial>) {
    if (!d) return
    mark(true)
    work({ ...d, ...v, proof: undefined, changes: undefined })
    fail('')
  }
  async function save() {
    if (!d) return
    const record = await call<Entry>('save', source(d))
    mark(false)
    work({ ...d, record, stored: d.rows })
    const snapshot = await call<Detail>('detail', { id: record.id, revision: record.current })
    work({
      record,
      stored: snapshot.rows,
      rows: snapshot.rows,
      form: snapshot.form,
      proof: snapshot.proof,
      changes: snapshot.changes,
    })
    message('已保存台账草稿 · R' + record.current)
    await refresh()
  }
  async function preview(n: number) {
    if (!d) return
    const res = await call<Packet>('preview', source(d))
    work({ ...d, ...res })
    move(n)
  }
  function jump(n: number) {
    if (n === step) return
    if (!n) {
      if (confirm()) reset()
      return
    }
    if (!d) return
    if (n === 3) act(() => preview(3))
    else if (step === 1 && n === 2) {
      act(async () => {
        const next = await call<Initial>('check', source(d))
        work({ ...d, ...next })
        move(2)
      })
    } else move(n)
  }
  function revise(copy: boolean) {
    if (!detail || !db || !confirm()) return
    if (copy) {
      const f = detail.form
      const later = db.day > f.date ? db.day : ''
      start({
        form: { ...f, date: later, expires: '', source: null, inquiry: null, demo: false },
        rows: [],
        alerts: ['仅复用字段与管理约定。请核实新一期日期、适用范围和本期系统明细。'],
      })
    } else start(detail, detail.record)
  }
  useEffect(() => {
    if (!active) return
    const target = seen.current !== focus ? focus : undefined
    seen.current = focus
    let live = true
    async function loadData() {
      wait(true)
      fail('')
      try {
        const q = target ? (target.filter ? { inquiry: target.filter } : {}) : query
        const result = await call<Workspace>('index', q)
        if (!live) return
        setQuery(q)
        load(result)
        if (target?.inquiry && editor) {
          if (!confirm()) return
          const data = await call<Initial>('plan', { inquiry: target.inquiry })
          if (live) start(data)
        } else if (target?.filter) {
          display(undefined)
          view(true)
        } else if (target?.id || (history && detail)) {
          const item = await call<Detail>('detail', { id: target?.id || detail?.record.id })
          if (live) {
            display(item)
            view(true)
          }
        } else if (!d && result.total) view(true)
      } catch (e) {
        if (live) fail((e as Error).message)
      } finally {
        if (live) wait(false)
      }
    }
    void loadData()
    return () => {
      live = false
    }
  }, [active, focus, call])
  useEffect(() => {
    changed(dirty)
    if (!dirty) return
    const before = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', before)
    return () => window.removeEventListener('beforeunload', before)
  }, [dirty, changed])

  return (
    <div className="mt-work lg-desk" aria-busy={busy}>
      <div className="mt-title">
        <div>
          <h1>补录台账</h1>
          <p>核实系统未覆盖的业务，按期登记、查重与复核</p>
        </div>
        <div className="mt-opts">
          {busy && <Spinner />}
          <button
            className="mt-nudge"
            aria-label="刷新台账"
            disabled={busy}
            onClick={() =>
              act(async () => {
                await refresh(query)
                if (history && detail) await read(detail.record.id)
              })
            }
          >
            <RefreshCw size={15} />
          </button>
          {editor && (
            <button
              className="primary"
              disabled={busy}
              onClick={() => {
                if (confirm()) reset()
              }}
            >
              <Plus size={15} />
              新建台账
            </button>
          )}
        </div>
      </div>
      <div className="mt-mode">
        {editor && (
          <button
            className={history ? '' : 'current'}
            disabled={busy}
            onClick={() => {
              view(false)
              fail('')
            }}
          >
            <BookOpenCheck size={15} />
            编制台账{dirty && <i title="尚未保存" />}
          </button>
        )}
        <button className={history ? 'current' : ''} disabled={busy} onClick={() => list()}>
          <ClipboardList size={15} />
          台账目录{!!db?.pending && <span>{db.pending} 待复核</span>}
        </button>
        <small>
          {db?.team ? '团队复核' : '单机工作区'}　{db?.active || 0} 期可用
        </small>
      </div>
      {error && (
        <p className="mt-alert" role="alert">
          {error}
        </p>
      )}
      {db && (
        <fieldset disabled={busy}>
          {history ? (
            detail ? (
              <Review
                key={[detail.record.digest, detail.revision].join('-')}
                d={detail}
                props={props}
                act={act}
                call={call}
                open={open}
                close={() => list(query)}
                revise={revise}
                finish={finish}
              />
            ) : (
              <Archive key={JSON.stringify(query)} db={db} query={query} search={list} open={open} />
            )
          ) : (
            <>
              <div className="mt-stepper">
                <div className="mt-steps">
                  {steps.map((label, i) => (
                    <button
                      key={label}
                      className={i === step ? 'now' : i < step ? 'done' : ''}
                      disabled={i > step + 1 || (!d && i > 0)}
                      onClick={() => jump(i)}
                    >
                      <span>{i < step ? <Check size={13} /> : i + 1}</span>
                      {label}
                      {i < 3 && <ChevronRight size={13} />}
                    </button>
                  ))}
                </div>
                {d && (
                  <div className="mt-opts">
                    <button className="link" onClick={() => jump(step - 1)}>
                      <ArrowLeft size={14} />
                      上一步
                    </button>
                    <button className="secondary" disabled={!dirty} onClick={() => act(save)}>
                      <Save size={14} />
                      {dirty ? '保存台账草稿' : '已保存 R' + d.record?.current}
                    </button>
                    {step < 3 && (
                      <button className="primary" onClick={() => jump(step + 1)}>
                        {step === 1 ? '登记明细' : '全量查重'}
                        <ArrowRight size={14} />
                      </button>
                    )}
                  </div>
                )}
              </div>
              {!d ? (
                <Begin
                  key={seq}
                  db={db}
                  call={call}
                  act={act}
                  project={project}
                  start={start}
                  inspect={() => props.investigate('')}
                />
              ) : (
                <>
                  {!!d.alerts?.length && step === 1 && (
                    <p className="mt-caution">
                      {d.alerts
                        .filter((t) => !t.startsWith('尚无已确认') || !d.form.columns.some((c) => c.key))
                        .join(' ')}
                    </p>
                  )}
                  {step === 1 && (
                    <Design
                      key={seq}
                      d={d}
                      db={db}
                      act={act}
                      call={call}
                      project={project}
                      edit={edit}
                      model={props.model}
                    />
                  )}
                  {step === 2 && (
                    <>
                      <div className="mt-subhead">
                        <div>
                          <b>{d.form.name}</b> · {d.form.date} · {d.form.code}
                        </div>
                        <small>
                          {d.form.source ? '按系统明细查重' : '独立登记'} · {d.rows.length} / 5,000 笔
                        </small>
                      </div>
                      {d.proof && <Totals proof={d.proof} />}
                      <Grid value={d} setup={{ d, edit, project, act, call }} />
                    </>
                  )}
                  {step === 3 && d.proof && d.changes && (
                    <>
                      <Totals proof={d.proof} />
                      <Summary d={{ ...d, proof: d.proof, changes: d.changes }} />
                      <Grid value={d} />
                      {d.proof.missing.length ? (
                        <div className="mt-opts">
                          <button className="secondary" onClick={() => move(1)}>
                            调整台账设计
                          </button>
                          <button className="primary" onClick={() => move(2)}>
                            返回逐笔核实
                          </button>
                        </div>
                      ) : (
                        <Confirm
                          key={d.proof.token}
                          action="提交复核"
                          hint="提交后将锁定本版台账与系统快照，复核时再次查重。"
                          done={(args) =>
                            act(async () => {
                              const result = await call<Entry>('submit', {
                                ...source(d),
                                ...args,
                                token: d.proof?.token,
                              })
                              work(undefined)
                              mark(false)
                              go(0)
                              await finish(result)
                            })
                          }
                        />
                      )}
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
