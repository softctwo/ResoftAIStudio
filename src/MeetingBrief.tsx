import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  BookOpenCheck,
  Download,
  FileInput,
  FolderOpen,
  Save,
  ShieldCheck,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { toFile, type Call, type Inputs } from './meeting'
import { workbook } from './trial'
import {
  roles,
  ref,
  selectNext,
  type Agenda,
  type Answer,
  type Batch,
  type Brief,
  type Collection,
  type Defaults,
  type Entry,
  type Handoff,
  type Preview,
  type Question,
} from './briefing'
import { BriefEditor } from './BriefEditor'
import { BriefIndex, CheckBrief, PreviewBrief } from './BriefFiles'
import type { Alignment, Transition, TransitionResult } from './briefing'
import { Changes, TransitionPanel } from './BriefContinuity'
import './briefing.css'

type Props = {
  project: string
  call: Call
  input: Inputs
  today: string
  model: boolean
  saved: () => void
  bookDirty: boolean
  refreshed: () => Promise<void>
  mode: 'index' | 'new' | { id: string; question?: string }
  close: () => void
  showDraft: (id: string) => void
}
export function MeetingBrief({
  project,
  call,
  input,
  today,
  model,
  mode,
  saved,
  close,
  showDraft,
  bookDirty,
  refreshed,
}: Props) {
  const { can } = useAccess()
  const [busy, block] = useState(true)
  const [error, fail] = useState('')
  const [notice, info] = useState('')
  const [index, list] = useState<Collection>()
  const [query, search] = useState('')
  const [offset, move] = useState(0)
  const [brief, display] = useState<Brief>()
  const [selected, select] = useState('')
  const [role, filter] = useState(roles[0])
  const [dirty, edited] = useState(false)
  const [batch, review] = useState<Batch>()
  const [buttons, attach] = useState<HTMLDivElement | null>(null)
  const [pane, stage] = useState<TransitionResult>()
  const [final, prepare] = useState<Handoff>()
  const [ok, agree] = useState(false)
  const [repeat, remember] = useState(false)
  const [defaults, fill] = useState<Defaults>({ day: today, author: '', basis: '' })
  const file = useRef<HTMLInputElement>(null)
  const r = brief?.record
  const pending = !!batch || !!final
  const live = r?.id === brief?.history[0]?.id
  const canEdit = !!r && live && !r.meeting && r.kind !== '核名待复核' && can('analysis')
  const allowed = !dirty && !busy
  useEffect(() => {
    if (!dirty) return
    const guard = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [dirty])
  const count = brief?.packet.cards.filter((c) => role === roles[0] || c.role === role).length || 0
  useEffect(() => {
    let active = true
    async function load() {
      if (typeof mode === 'object') {
        const value = await call<Brief>('briefDetail', { id: mode.id })
        if (active) show(value, mode.question)
      } else if (mode === 'index') {
        const res = await call<Collection>('briefList')
        if (active) list(res)
      } else {
        if (
          !input.title.trim() ||
          !input.owner.trim() ||
          !input.day ||
          (!input.scene && !input.table?.fields.length)
        )
          throw Error('请先填写主题、业务确认人和访谈日期，选择已有场景或登记目标接口。纪要可以留空。')
        const b = await call<Brief>('briefCompose', { input })
        if (active) {
          display(b)
          select(b.packet.cards[0].keyId)
        }
      }
    }
    void load()
      .catch((e) => {
        if (active) fail(e.message)
      })
      .finally(() => {
        if (active) block(false)
      })
    return () => {
      active = false
    }
  }, [mode, call, input])
  function reset() {
    edited(false)
    fail('')
    info('')
    agree(false)
    review(undefined)
    prepare(undefined)
    stage(undefined)
  }
  function clean() {
    return !busy && (!dirty || window.confirm('当前内容尚未保存。继续将放弃这次编辑。'))
  }
  function act(job: () => Promise<void>) {
    if (busy) return
    block(true)
    fail('')
    info('')
    void job()
      .catch((e) => fail((e as Error).message))
      .finally(() => block(false))
  }
  function show(b: Brief, key = '', preserve = false) {
    reset()
    list(undefined)
    display(b)
    select(key || b.packet.cards[0].keyId)
    if (!preserve) {
      filter(roles[0])
      remember(false)
      fill({ day: today, author: '', basis: '' })
    }
  }
  function collection(q: string, start: number) {
    if (!clean()) return
    act(async () => {
      const data = await call<Collection>('briefList', { q, offset: start })
      reset()
      display(undefined)
      list(data)
      search(q)
      move(start)
    })
  }
  function load(entry?: Entry) {
    if (!entry || !clean()) return
    act(async () => show(await call<Brief>('briefDetail', ref(entry))))
  }
  function arrange(minutes: number, focus: string, model: boolean) {
    if (!brief || !r) return
    act(async () => {
      const agenda = await call<Agenda>('briefSchedule', { ...ref(r), minutes, focus, model })
      display({ ...brief, agenda })
      info('已按所选时间重排，可在「本次」查看顺序')
    })
  }
  async function updated(b: Brief) {
    if (!brief || !b.record || (brief.agenda.minutes === 30 && brief.agenda.mode === '按未决事项安排'))
      return b
    try {
      const agenda = await call<Agenda>('briefSchedule', {
        ...ref(b.record),
        minutes: brief.agenda.minutes,
        focus: brief.agenda.focus,
      })
      return { ...b, agenda }
    } catch {
      return b
    }
  }
  function save(q: Question, answer: Answer) {
    if (!brief || !r) return
    act(async () => {
      const saved = await call<Brief>('briefNote', { ...ref(r), key: q.keyId, answer, confirmed: true })
      const b = await updated(saved)
      const ids = b.agenda.items.filter(
        (k) => role === roles[0] || b.packet.cards.find((c) => c.keyId === k)?.role === role,
      )
      const next = selectNext(b.packet, q.keyId, ids)
      const n = b.packet.cards.find((c) => c.keyId === next)
      show(b, next, true)
      if (role !== roles[0] && n?.role !== role) filter(roles[0])
      fill(
        repeat
          ? { author: answer.author, basis: answer.basis, day: answer.day }
          : { author: '', basis: '', day: today },
      )
      info(q.keyId + ' 已保存到 R' + b.record?.revision)
    })
  }
  async function upload(f: File) {
    if (!r) return
    const file = await toFile(f)
    const preview = await call<Preview>('briefCheck', { ...ref(r), file })
    reset()
    review({ file, preview, keys: preview.items.filter((v) => v.status === '新增').map((v) => v.key) })
  }
  function merge() {
    if (!batch || !r || !ok || !batch.keys.length) return
    act(async () => {
      const result = await call<Brief>('briefMerge', {
        ...ref(r),
        file: batch.file,
        token: batch.preview.token,
        selection: batch.keys,
        confirmed: true,
      })
      show(await updated(result), batch.keys[0])
      info('已回收 ' + batch.keys.length + ' 题 · R' + result.record?.revision)
    })
  }
  function open(view: Transition) {
    if (!r || !clean()) return
    if (view === 'sync') {
      act(async () => {
        const sync = await call<Alignment & { token: string }>('briefSyncPreview', ref(r))
        reset()
        stage({ mode: 'sync', sync })
      })
    } else {
      reset()
      stage({ mode: view })
    }
  }
  async function accept(b: Brief) {
    const key = b.packet.cards.find((c) => b.packet.holds?.[c.keyId])?.keyId
    show(b, key || '')
    info(b.record?.kind + ' · R' + b.record?.revision + ' · 工作簿 V' + b.record?.version)
    if (b.record?.kind === '核名入版' || b.record?.kind === '衔接新版') {
      try {
        await refreshed()
      } catch {
        info('已保存，项目状态刷新失败，请重新连接后核实')
      }
    }
  }
  function launch() {
    if (!r || !final || !ok) return
    act(async () => {
      const b = await call<Brief>('briefLaunch', { ...ref(r), token: final.token, confirmed: true })
      if (b.record?.meeting) showDraft(b.record.meeting)
    })
  }
  const leave = () => {
    if (clean()) close()
  }
  const prev = brief?.packet.change
  return (
    <Overlay
      size="bf-window"
      title={
        <>
          <BookOpenCheck size={19} />
          会前访谈提纲
          {r && (
            <small>
              {!live
                ? '历史版本'
                : r.meeting
                  ? '已转草稿'
                  : r.kind === '核名待复核'
                    ? '核名待复核'
                    : '已保存'}{' '}
              · R{r.revision}
            </small>
          )}
          {brief && !r && <small>预览</small>}
        </>
      }
      onClose={leave}
      footer={
        <>
          {busy ? (
            <Spinner />
          ) : error ? (
            <span role="alert">{error}</span>
          ) : notice ? (
            <strong role="status">{notice}</strong>
          ) : null}
          {pane ? null : pending ? (
            <label className="mt-check">
              <input type="checkbox" disabled={busy} checked={ok} onChange={(e) => agree(e.target.checked)} />
              {batch ? '已逐项核对本次选择和更正' : '已核实原话与依据，另存待审草稿'}
            </label>
          ) : canEdit ? (
            <label className="mt-check">
              <input
                type="checkbox"
                disabled={busy}
                checked={repeat}
                onChange={(e) => remember(e.target.checked)}
              />
              下一题沿用答复人、日期和依据
            </label>
          ) : null}
          <div className="bf-gap" />
          <button
            className="secondary"
            disabled={busy}
            onClick={
              pane
                ? () => {
                    if (clean()) reset()
                  }
                : pending
                  ? reset
                  : leave
            }
          >
            {pending || pane ? '返回提纲' : '返回访谈'}
          </button>
          {pane ? (
            <div className="bn-dock" ref={attach} />
          ) : batch ? (
            <button className="primary" disabled={busy || !ok || !batch.keys.length} onClick={merge}>
              回收 {batch.keys.length} 题
            </button>
          ) : final ? (
            <button className="primary" disabled={busy || !ok} onClick={launch}>
              <ShieldCheck size={15} />
              转为访谈草稿
            </button>
          ) : !brief ? null : !r ? (
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  const b = await call<Brief>('briefSave', {
                    input: brief.packet.source,
                    tag: brief.packet.tag,
                  })
                  if (mode === 'new') saved()
                  show(b, selected)
                  info('提纲已保存，可记录或回收答复')
                })
              }
            >
              <Save size={15} />
              保存提纲
            </button>
          ) : r.meeting ? (
            <button className="primary" disabled={busy} onClick={() => showDraft(r.meeting)}>
              查看访谈草稿
              <ArrowRight size={15} />
            </button>
          ) : canEdit ? (
            <button
              className="primary"
              disabled={!allowed || !r.resolved || !!brief.packet.defects || !!brief.latest?.stale}
              onClick={() =>
                act(async () => {
                  const v = await call<Handoff>('briefPreview', ref(r))
                  reset()
                  prepare(v)
                })
              }
            >
              整理为访谈
              <ArrowRight size={15} />
            </button>
          ) : null}
        </>
      }
    >
      <fieldset disabled={busy}>
        {pane && r && brief ? (
          <TransitionPanel
            {...{ pane, entry: r, brief, live, bookDirty, edited, act, call, accept, buttons, busy }}
          />
        ) : index ? (
          <BriefIndex key={query} {...{ data: index, query, offset, find: collection, open: load }} />
        ) : batch ? (
          <CheckBrief
            batch={batch}
            set={(v) => {
              review(v)
              agree(false)
            }}
          />
        ) : final ? (
          <PreviewBrief data={final} />
        ) : brief ? (
          <div className="bf-wrap">
            <div className="bf-tools">
              <button className="link" onClick={() => collection('', 0)}>
                <FolderOpen size={15} />
                项目提纲
              </button>
              {r && (
                <>
                  <select
                    aria-label="提纲版本"
                    value={r.id}
                    onChange={(e) => load(brief.history.find((v) => v.id === e.target.value))}
                  >
                    {brief.history.map((h) => (
                      <option key={h.id} value={h.id}>
                        R{h.revision} · {h.kind} · {h.actor}
                      </option>
                    ))}
                  </select>
                  {!live && (
                    <button className="link" onClick={() => load(brief.history[0])}>
                      回到最新版
                    </button>
                  )}
                  <div className="bf-gap" />
                  {can('internal') && (
                    <button
                      className="secondary"
                      disabled={!count || dirty}
                      onClick={() =>
                        act(() =>
                          workbook(
                            project,
                            'briefForm',
                            { ...ref(r), role },
                            '会前访谈-' + role + '-R' + r.revision,
                          ),
                        )
                      }
                    >
                      <Download size={15} />
                      下载{role} · {count} 题
                    </button>
                  )}
                  {canEdit && (
                    <>
                      <input
                        ref={file}
                        type="file"
                        hidden
                        aria-label="上传会前答复"
                        accept=".xlsx"
                        onChange={(e) => {
                          const f = e.currentTarget.files?.[0]
                          e.currentTarget.value = ''
                          if (f) act(() => upload(f))
                        }}
                      />
                      <button
                        className="secondary"
                        disabled={dirty || !!brief.latest?.stale}
                        title={brief.latest?.stale ? '请先衔接新版提纲' : undefined}
                        onClick={() => file.current?.click()}
                      >
                        <FileInput size={15} />
                        回收 Excel
                      </button>
                    </>
                  )}
                </>
              )}
            </div>
            {r && <Changes {...{ brief, entry: r, live, bookDirty, dirty, open }} />}
            {prev?.sha && (
              <details className="bf-lines">
                <summary>
                  本版回收 · {prev.role} · {prev.keys?.length} 项
                </summary>
                <p>
                  发出 R{prev.base} · {prev.keys?.join('、')}
                </p>
                <small>SHA-256　{prev.sha}</small>
              </details>
            )}
            <BriefEditor
              key={brief.record?.brief || 'preview'}
              {...{ brief, selected, defaults, role, model, save, edited, arrange, today, dirty }}
              pick={(id) => {
                if (id !== selected && clean()) {
                  select(id)
                  edited(false)
                  info('')
                  fail('')
                }
              }}
              setRole={filter}
            />
          </div>
        ) : busy ? (
          <div className="bf-empty">正在整理访谈范围…</div>
        ) : (
          <div className="bf-empty">
            <ArrowLeft size={18} />
            <b>请返回访谈核对材料</b>
            <p>{error}</p>
          </div>
        )}
      </fieldset>
    </Overlay>
  )
}
