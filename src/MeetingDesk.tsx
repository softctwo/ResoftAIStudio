import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronRight,
  FileClock,
  FolderOutput,
  Files,
  ListChecks,
  Inbox,
  FlaskConical,
  Plus,
  RefreshCw,
  Save,
  Sparkles,
} from 'lucide-react'
import { useAccess } from './Access'
import { Spinner } from './common'
import {
  blank,
  continuePlan,
  isReady,
  payload,
  service,
  type Analysis,
  type Impact,
  type Index,
  type Inputs,
  type Plan,
  type RecordDetail,
  type Revision,
  type Session,
} from './meeting'
import { BoundarySummary } from './MeetingBoundary'
import { blocked as rangeBlock } from './boundary'
import { blocked as caseBlock } from './trial-cases'
import { MeetingTrial } from './MeetingTrial'
import { blocked as trialBlock } from './trial'
import type { Recorded as DispatchRecord } from './brief-dispatch'
import { BriefDispatch } from './BriefDispatch'
import { BriefReturns } from './BriefReturns'
import BriefReplies from './BriefReplies'
import BriefDrafts from './BriefDrafts'
import { BriefSurvey } from './BriefSurvey'
import { MeetingBrief } from './MeetingBrief'
import { MeetingPrep } from './MeetingPrep'
import { MeetingAgenda } from './MeetingAgenda'
import { MeetingDecisions } from './MeetingDecisions'
import { MeetingProof, MeetingSign, type Decision } from './MeetingProof'
import { MeetingHistory } from './MeetingHistory'
import { SpeechBar } from './SpeechBar'
import './meeting.css'
import './model.css'

type Props = {
  project: string
  name: string
  active: boolean
  focus?: { id: string; brief?: boolean }
  model: boolean
  dirty: boolean
  message: (s: string) => void
  changed: (dirty: boolean) => void
  refresh: () => Promise<void>
  open: (kind: string, id?: string) => void
}
const steps = ['准备访谈', '业务口径', '逐项确认', '影响预检']

export default function MeetingDesk({
  project,
  name,
  active,
  focus,
  model,
  dirty,
  message,
  changed,
  refresh,
  open,
}: Props) {
  const call = useMemo(() => service(project, name), [project, name])
  const { can } = useAccess()
  const [data, index] = useState<Index>()
  const [dispatching, dispatch] = useState<boolean | DispatchRecord>(false)
  const [returns, receive] = useState(false)
  const [survey, organize] = useState(false)
  const [checking, checkReplies] = useState(false)
  const [drafting, assemble] = useState(false)
  const [brief, planBrief] = useState<'index' | 'new' | { id: string; question?: string }>()
  const [input, fill] = useState<Inputs>()
  const [epoch, reset] = useState(0)
  const [s, write] = useState<Session>()
  const [impact, show] = useState<Impact>()
  const [step, position] = useState(0)
  const [ids, point] = useState<string[]>([])
  const [busy, block] = useState(false)
  const [error, fail] = useState('')
  const [archive, switchView] = useState(!can('analysis'))
  const [saved, select] = useState<RecordDetail>()
  const [modified, mark] = useState(false)
  const [origin, link] = useState<{ series: string; revision: number }>()
  const [textDirty, revised] = useState(false)
  const seq = useRef(0)
  const top = useRef<HTMLDivElement>(null)
  const didMount = useRef(false)
  const reload = useCallback(async () => {
    const ticket = ++seq.current
    const d = await call<Index>('index')
    if (ticket === seq.current) {
      index(d)
      fill((old) => old || blank(d))
    }
    return d
  }, [call])
  useEffect(() => {
    if (active) void reload().catch((e) => fail(e.message))
  }, [reload, active])
  useEffect(() => {
    changed(modified)
  }, [modified, changed])
  useEffect(() => {
    if (!modified) return
    const guard = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [modified])
  useEffect(() => {
    if (!active) return
    if (didMount.current && top.current && top.current.getBoundingClientRect().top < 52) window.scrollTo(0, 0)
    didMount.current = true
  }, [step, archive, saved?.record.id, error, active])
  const opened = useRef<{ id: string } | undefined>(undefined)
  useEffect(() => {
    if (!focus || !active || focus === opened.current || busy) return
    if (focus.brief) {
      opened.current = focus
      planBrief(focus.id ? { id: focus.id } : 'index')
      return
    }
    let live = true
    switchView(true)
    select(undefined)
    void call<RecordDetail>('detail', { id: focus.id })
      .then((d) => {
        if (live) {
          opened.current = focus
          select(d)
        }
      })
      .catch((e) => {
        if (live) {
          opened.current = focus
          fail(e.message)
        }
      })
    return () => {
      live = false
    }
  }, [focus, active, call, busy])
  function act(job: () => Promise<void>) {
    if (busy) return
    block(true)
    fail('')
    void job()
      .catch((e: Error) => fail(e.message))
      .finally(() => block(false))
  }
  if (!data || !input)
    return (
      <div className="mt-work">
        {error ? (
          <div className="mt-alert">
            {error}{' '}
            <button
              className="link"
              onClick={() =>
                act(async () => {
                  await reload()
                })
              }
            >
              重新连接
            </button>
          </div>
        ) : (
          <Spinner />
        )}
      </div>
    )
  const dataNow = data,
    v = input
  const go = (i: number) => {
    fail('')
    position(i)
  }
  const editing = !!s && !textDirty
  const stale = v.version !== data.version
  const allow = can('analysis')
  const discard = () =>
    !modified || window.confirm('此操作将替换未保存的访谈。需要保留时请先取消并保存草稿。')
  function begin(next: Inputs) {
    reset((x) => x + 1)
    fill(next)
    write(undefined)
    link(undefined)
    show(undefined)
    point([])
    revised(false)
    mark(false)
    switchView(false)
    go(0)
  }
  function start(sample = false, multi = false) {
    if (!discard()) return
    act(async () => {
      const latest = await reload()
      const value = sample ? await call<Inputs>('sample', { multi }) : blank(latest)
      if (sample) {
        const existing = latest.scenes.find((k) => k.target === value.table?.table)
        if (existing) {
          value.scene = existing.id
          delete value.table
        }
      }
      begin(value)
      mark(sample)
    })
  }
  function update(v: Partial<Inputs>) {
    fill((prev) => ({ ...prev!, ...v }))
    revised(true)
    mark(true)
    show(undefined)
    fail('')
  }
  function edit(p: Partial<Plan>) {
    if (!s) return
    const scopeChange = p.topics || p.predicate !== undefined || p.allRows !== undefined
    const picks = scopeChange ? s.plan.picks.map((d) => ({ ...d, ack: false })) : p.picks || s.plan.picks
    write({ ...s, plan: { ...s.plan, ...p, picks, ...(scopeChange ? { boundary: undefined } : {}) } })
    show(undefined)
    mark(true)
    fail('')
  }
  function analyze() {
    if (editing && !stale) {
      go(1)
      return
    }
    act(async () => {
      const latest = await reload()
      const body = { ...v, version: latest.version }
      const result = await call<{ series: string; analysis: Analysis; plan: Plan }>('analyze', {
        input: body,
      })
      const same = s?.analysis.scene === result.analysis.scene
      const next = { ...result, revision: 0, ...(same || !s ? origin : undefined) }
      if (!same && s && origin) link(undefined)
      write(s ? continuePlan(s, next) : next)
      fill(result.analysis.source)
      mark(true)
      revised(false)
      point([])
      show(undefined)
      go(1)
    })
  }
  function fields(filter = '全部', id = '') {
    point([id, filter || '全部'])
    go(2)
  }
  function preview() {
    if (!s) return
    const left = s.plan.picks.find((d) => !isReady(d))
    if (left) {
      fields('全部', left.id)
      fail('请核对当前字段的原话、取数和确认状态，或写明追问。')
      return
    }
    act(async () => {
      const p = await call<Impact>('preview', payload(s))
      show(p)
      go(3)
    })
  }
  function beginFresh(latest: Index) {
    mark(false)
    write(undefined)
    link(undefined)
    point([])
    show(undefined)
    fill(blank(latest))
    revised(false)
    go(0)
  }
  async function record(r: Revision) {
    switchView(true)
    const latest = await reload()
    if (!archive || !modified) beginFresh(latest)
    select(await call<RecordDetail>('detail', { id: r.id }))
    await refresh()
    message(r.version ? '已保存工作簿 V' + r.version : '访谈' + r.state)
  }
  function submit(d: Decision) {
    act(async () => {
      const { op, ...args } = d
      if (op === 'submit' && s && impact) {
        await record(await call<Revision>('submit', { ...payload(s), ...args, proof: impact.proof }))
      } else if (saved) {
        const { id, series, revision, digest } = saved.record
        await record(await call<Revision>(op, { ...args, id, series, revision, digest }))
      }
    })
  }
  function draft() {
    if (!s || !editing) return
    act(async () => {
      const r = await call<Revision>('draft', payload(s))
      link({ series: r.series, revision: r.revision })
      write({ ...s, revision: r.revision })
      mark(false)
      message('访谈草稿已保存 · R' + r.revision)
      await reload()
    })
  }
  function resume(packet: RecordDetail, copy: boolean) {
    if (!discard()) return
    const { record: r, analysis: a, plan } = packet
    const follow = !!r.version
    const value = { ...a.source }
    if (follow) {
      value.version = dataNow.version
      value.scene = a.scene
      delete value.table
      value.day = dataNow.day
    }
    begin(value)
    if (!copy) link({ series: r.series, revision: r.revision })
    if (!follow && !copy) {
      write({ analysis: a, plan, revision: r.revision, series: r.series })
      if (
        value.version === dataNow.version &&
        [value.source, ...(value.related || [])].every(
          (o) => !o.asset || dataNow.assets.some((b) => b.id === o.asset),
        )
      )
        go(1)
      else revised(true)
    } else mark(true)
  }
  const view = (id?: string) => {
    if (!id) {
      select(undefined)
      fail('')
      return
    }
    act(async () => select(await call<RecordDetail>('detail', { id })))
  }
  const staleNote = dirty
    ? '当前工作簿有未保存的修改，请先回到 ETL 开发处理。'
    : stale
      ? '工作簿已有更新，请重新研判。'
      : ''
  const permitted = (i: number) => i === 0 || (!!editing && (i < 3 || !!impact))
  const next = step === 0 ? analyze : step === 1 ? () => fields() : preview
  return (
    <div className="mt-work" ref={top} aria-busy={busy}>
      <div className="mt-title">
        <div>
          <h1>需求访谈</h1>
          <p>从业务原话核实字段来源，形成可追溯的 IT-Mapping</p>
        </div>
        <div className="mt-opts">
          {busy && <Spinner />}
          <button
            className="mt-nudge"
            title="刷新数据"
            aria-label="刷新访谈"
            onClick={() =>
              act(async () => {
                await reload()
                if (saved) select(await call<RecordDetail>('detail', { id: saved.record.id }))
              })
            }
          >
            <RefreshCw size={15} />
          </button>
          {allow && (
            <>
              <button className="secondary" onClick={() => start(true)}>
                <FlaskConical size={15} />
                载入访谈示例
              </button>
              <button className="secondary" onClick={() => start(true, true)}>
                多源示例
              </button>
              <button className="primary" onClick={() => start()}>
                <Plus size={16} />
                新建访谈
              </button>
            </>
          )}
        </div>
      </div>
      <div className="mt-mode">
        {allow && (
          <button
            className={!archive ? 'current' : ''}
            onClick={() => {
              switchView(false)
              fail('')
            }}
          >
            <Sparkles size={15} />
            访谈工作区{modified && <i title="有未保存内容" />}
          </button>
        )}
        <button
          className={archive ? 'current' : ''}
          onClick={() => {
            switchView(true)
            if (archive) view()
            fail('')
          }}
        >
          <FileClock size={15} />
          记录与复核 <span>{data.total}</span>
          {data.reviews > 0 && <em>{data.reviews} 待复核</em>}
        </button>
        {allow && (
          <button disabled={busy} onClick={() => organize(true)}>
            <ListChecks size={16} />
            访谈统筹
          </button>
        )}
        <button onClick={() => planBrief('index')}>
          <FileClock size={15} />
          会前提纲
        </button>
        <button disabled={busy} onClick={() => dispatch(true)}>
          <FolderOutput size={15} />
          分岗发放
        </button>
        <button disabled={busy} onClick={() => receive(true)}>
          <Inbox size={15} />
          答复回收
        </button>
        {allow && !!data.version && (
          <button
            disabled={busy || dirty}
            title={dirty ? '先保存工作簿再核查' : '核对各场景的答复和原 Mapping'}
            onClick={() => checkReplies(true)}
          >
            <ListChecks size={15} />
            答复核查
          </button>
        )}
        {allow && (
          <button
            disabled={busy || dirty}
            title={dirty ? '请先保存工作簿' : '核对多场提纲的答复原话与字段候选'}
            onClick={() => assemble(true)}
          >
            <Files size={15} />
            整理草稿
          </button>
        )}
        <small>项目内部　·　{data.team ? '团队独立复核' : '本机工作区'}</small>
      </div>
      <SpeechBar project={project} message={message} active={active} />
      {drafting && (
        <BriefDrafts
          project={project}
          call={call}
          close={() => assemble(false)}
          changed={async () => {
            await reload()
            await refresh()
          }}
          openBrief={(id) => {
            assemble(false)
            planBrief({ id })
          }}
          openDraft={(id) => {
            assemble(false)
            switchView(true)
            act(async () => {
              await reload()
              select(await call<RecordDetail>('detail', { id }))
              await refresh()
            })
          }}
        />
      )}
      {dispatching && (
        <BriefDispatch
          initial={typeof dispatching === 'object' ? dispatching : undefined}
          {...{ project, call, dirty }}
          day={data.day}
          close={() => dispatch(false)}
          open={(id) => {
            dispatch(false)
            planBrief({ id })
          }}
          receive={() => {
            dispatch(false)
            receive(true)
          }}
        />
      )}
      {returns && (
        <BriefReturns
          project={project}
          call={call}
          dirty={dirty}
          close={() => receive(false)}
          open={(id) => {
            receive(false)
            planBrief({ id })
          }}
          changed={async () => {
            await reload()
            await refresh()
          }}
        />
      )}
      {survey && (
        <BriefSurvey
          {...{ project, call, model, dirty }}
          day={data.day}
          version={data.version}
          close={() => organize(false)}
          open={(kind, id) => {
            organize(false)
            if (kind === 'brief') planBrief({ id })
            else {
              switchView(true)
              view(id)
            }
          }}
          changed={async () => {
            await reload()
            await refresh()
          }}
        />
      )}
      {checking && (
        <BriefReplies
          day={data.day}
          issued={(record) => {
            checkReplies(false)
            dispatch(record)
          }}
          project={project}
          model={model}
          call={call}
          suspended={!!brief}
          close={() => checkReplies(false)}
          open={(id, question) => planBrief({ id, question })}
        />
      )}
      {brief && (
        <MeetingBrief
          {...{ project, call, model }}
          mode={brief}
          bookDirty={dirty}
          refreshed={async () => {
            await reload()
            await refresh()
          }}
          saved={() => {
            if (!s && !origin) mark(false)
          }}
          input={v}
          today={data.day}
          close={() => planBrief(undefined)}
          showDraft={(id) => {
            checkReplies(false)
            planBrief(undefined)
            switchView(true)
            act(async () => {
              await reload()
              select(await call<RecordDetail>('detail', { id }))
              await refresh()
            })
          }}
        />
      )}
      {error && (
        <div className="mt-alert" role="alert">
          {error}
        </div>
      )}
      <fieldset disabled={busy}>
        {archive ? (
          <MeetingHistory
            model={model}
            receive={record}
            aligned={async () => {
              await reload()
              await refresh()
              if (saved) select(await call<RecordDetail>('detail', { id: saved.record.id }))
            }}
            {...{ project, call, act, data, dirty, view, open, resume }}
            sign={submit}
            selected={saved}
          />
        ) : (
          <>
            <div className="mt-stepper">
              <div className="mt-steps">
                {steps.map((label, i) => (
                  <button
                    key={label}
                    className={i === step ? 'now' : i < step ? 'done' : ''}
                    disabled={!permitted(i)}
                    onClick={() => go(i)}
                  >
                    <span>{i < step ? <Check size={13} /> : i + 1}</span>
                    {label}
                    {i !== steps.length - 1 && <ChevronRight size={13} />}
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
                {!!s && editing && (
                  <button className="secondary" disabled={!modified} onClick={draft}>
                    <Save size={14} />
                    {modified ? '保存草稿' : '已保存 R' + s.revision}
                  </button>
                )}
                {step !== 3 && (
                  <button className="primary" onClick={next}>
                    {step === 0 && <Sparkles size={14} />}
                    {['研判原话', '逐项核实', '预检影响'][step]}
                    <ArrowRight size={14} />
                  </button>
                )}
              </div>
            </div>
            {stale && (
              <div className="mt-caution">
                此访谈基于 V{v.version}，工作簿已更新至 V{data.version}。请在准备访谈中重新研判。
                <button
                  className="link"
                  onClick={() => {
                    go(0)
                    revised(true)
                  }}
                >
                  回到纪要
                </button>
              </div>
            )}
            {step === 0 ? (
              <MeetingPrep
                prepare={() => planBrief('new')}
                key={epoch}
                {...{ project, call, act, data, open, update }}
                value={v}
              />
            ) : step === 1 && s ? (
              <MeetingAgenda
                {...{ project, call, model }}
                session={s}
                data={data}
                update={edit}
                open={fields}
              />
            ) : step === 2 && s ? (
              <MeetingDecisions
                {...{ s, data, ids, model, act, call }}
                setIds={point}
                set={(picks) => edit({ picks })}
                back={() => go(0)}
              />
            ) : s && impact ? (
              <MeetingProof
                a={s.analysis}
                p={s.plan}
                impact={impact}
                data={data}
                change={(i) => fields('全部', s.analysis.fields[i].id)}
                verification={
                  <>
                    {impact.boundary && <BoundarySummary result={impact.boundary} revisit={() => go(1)} />}
                    {impact.summary.ready && !staleNote ? (
                      <MeetingTrial
                        {...{ project, call, model }}
                        session={s}
                        target={s.analysis.target.table}
                        reference={impact.trial}
                        status={impact.trialCases}
                        onCase={(ticket) => open('case', ticket)}
                        onReviewed={() => {
                          preview()
                          void refresh().catch((e) => fail(e.message))
                        }}
                        onSave={(result) => {
                          const last = { series: result.record.series, revision: result.record.revision }
                          link(last)
                          write({ ...s, ...last })
                          show(result.impact)
                          void refresh().catch((e) => fail(e.message))
                          mark(false)
                          void reload().catch((e) => fail(e.message))
                        }}
                        onField={(field) => {
                          const next = s.analysis.fields.find((k) => k.field === field)
                          if (next) fields('全部', next.id)
                        }}
                      />
                    ) : undefined}
                  </>
                }
              >
                {can('mapping') ? (
                  <MeetingSign
                    team={data.team}
                    risk={!!impact.risk.length}
                    start="submit"
                    options={['submit']}
                    submit={submit}
                    blocked={
                      staleNote ||
                      (impact.summary.ready
                        ? trialBlock(impact.trial) ||
                          caseBlock(impact.trialCases, impact.trial) ||
                          rangeBlock(impact.boundary)
                        : '')
                    }
                  />
                ) : (
                  <div className="mt-caution">当前账号可以保存草稿，由有映射权限的成员接续。</div>
                )}
              </MeetingProof>
            ) : null}
          </>
        )}
      </fieldset>
    </div>
  )
}
