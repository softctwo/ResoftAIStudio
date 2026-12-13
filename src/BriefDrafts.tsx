import { useEffect, useMemo, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, Database, FileSpreadsheet, RefreshCw, Search } from 'lucide-react'
import type { Call } from './meeting'
import { workbook } from './trial'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import BriefSources, { selectedOrigin, type Bindings, type Lookup } from './BriefSources'
import './brief-drafts.css'

type Scope = { total: number; answered: number; empty: number; stale: number }
type Counts = {
  fields: number
  grounded: number
  other: number
  follow: number
  misplaced: number
  pending: number
}
type Row = {
  id: string
  revision: number
  title: string
  day: string
  owner: string
  scene: string
  sceneId: string
  table: string
  total: number
  answered: number
  resolved: number
  hold: string
  counts?: Counts
  source?: string
  risk?: string[]
  lookup?: Lookup
}
type Query = { mode: string; demo: boolean; q: string; offset: number }
type Plan = Query & {
  version: number
  scope: Record<string, Scope>
  total: number
  page: number
  token: string
  items: Row[]
}
type Field = {
  id: string
  key: string
  field: string
  label: string
  status: string
  line: number
  text: string
  author: string
  basis: string
  day: string
  column: string
  rule: string
  prior: string
  note: string
  state: string
  action: string
  misplaced: boolean
  refs: number[]
}
type Detail = { rows: Field[]; refs: { line: number; subject: string; key: string; text: string }[] }
type Result = {
  batch: string
  items: { id: string; title: string; origin: string; pending: number; follow: number; fields: number }[]
}
type Props = {
  project: string
  call: Call
  close: () => void
  openBrief: (id: string) => void
  openDraft: (id: string) => void
  changed: () => Promise<void>
}
const fmt = (x: number) => x.toLocaleString('zh-CN')

export default function BriefDrafts({ project, call, close, openBrief, openDraft, changed }: Props) {
  const { can } = useAccess()
  const [filters, apply] = useState<Query>({ mode: '', demo: false, q: '', offset: 0 })
  const [plan, show] = useState<Plan>()
  const [word, search] = useState('')
  const [chosen, select] = useState<string[]>([])
  const [detail, inspect] = useState<{ row: Row; data: Detail }>()
  const [confirm, review] = useState(false)
  const [done, finish] = useState<Result>()
  const [note, record] = useState('')
  const [ack, accept] = useState(false)
  const [partial, proceed] = useState(false)
  const [bindings, bind] = useState<Bindings>({})
  const [proposed, suggest] = useState<Bindings>({})
  const [start, investigate] = useState('')
  const [acceptSources, authorize] = useState(false)
  const [busy, wait] = useState(true)
  const [error, fail] = useState('')
  useEffect(() => {
    let live = true
    show(undefined)
    wait(true)
    fail('')
    call<Plan>('briefDraftPlan', filters)
      .then((r) => {
        if (live) show(r)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
      .finally(() => {
        if (live) wait(false)
      })
    return () => {
      live = false
    }
  }, [call, filters])
  const selected = plan?.items.filter((r) => chosen.includes(r.id)) || []
  const all = plan?.items.filter((r) => !r.hold && r.resolved === r.total).map((r) => r.id) || []
  const scope = plan?.scope[filters.demo ? '1' : '0']
  const pending = selected.reduce((n, r) => n + r.total - r.resolved, 0)
  const suspicious = selected.reduce((n, r) => n + (r.counts?.misplaced || 0), 0)
  const unbound = plan?.items.filter((r) => r.lookup) || []
  const bound = selected.filter((r) => r.lookup?.selected)
  const fieldsArgs = useMemo(
    () => ({ ...filters, bindings, token: plan?.token }),
    [filters, bindings, plan?.token],
  )
  const args = { ...fieldsArgs, ids: chosen, confirmed: true }
  const pick = (id: string) => {
    fail('')
    suggest({ ...bindings })
    investigate(id)
  }
  const calculate = () =>
    run(async () => {
      const next = await call<Plan>('briefDraftPlan', { ...filters, bindings: proposed })
      if (!plan || plan.items.map((r) => r.id).join() !== next.items.map((r) => r.id).join())
        throw new Error('本页提纲已变化，请返回清单刷新。')
      show(next)
      bind(proposed)
      mark(chosen.filter((k) => next.items.some((r) => r.id === k && !r.hold)))
      investigate('')
    })
  function change(v: Partial<Query>) {
    investigate('')
    bind({})
    suggest({})
    authorize(false)
    select([])
    record('')
    inspect(undefined)
    review(false)
    finish(undefined)
    accept(false)
    proceed(false)
    apply({ ...filters, offset: 0, ...v })
    search(v.q ?? filters.q)
  }
  function mark(next: string[]) {
    select(next)
    authorize(false)
    accept(false)
    proceed(false)
    fail('')
  }
  async function run(f: () => Promise<void>) {
    if (busy) return
    wait(true)
    fail('')
    try {
      await f()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const details = (row: Row) =>
    run(async () => {
      const data = await call<Detail>('briefDraftRows', { ...fieldsArgs, id: row.id })
      inspect({ row, data })
    })
  const submit = () =>
    run(async () => {
      const result = await call<Result>('briefDraftSave', {
        ...args,
        note: note.trim(),
        acceptOpen: partial,
        acceptSources,
      })
      finish(result)
      review(false)
      select([])
      await changed()
    })
  const xlsx = () =>
    run(() =>
      workbook(project, 'briefDraftSheet', args, 'RegPilot-Interview-Review-' + plan!.token.slice(0, 10)),
    )
  const head = done
    ? '访谈草稿已生成'
    : start
      ? '核实草稿主来源'
      : detail
        ? '逐题核实取数候选'
        : confirm
          ? '确认转为访谈草稿'
          : '整理多场访谈答复'
  const cancel = () => {
    if (busy) return
    fail('')
    if (start) investigate('')
    else if (detail) inspect(undefined)
    else if (confirm) {
      review(false)
      authorize(false)
      accept(false)
      proceed(false)
    } else close()
  }
  return (
    <Overlay
      size="mt-dialog bd-draft"
      title={head}
      onClose={cancel}
      footer={
        <>
          {busy && <Spinner />}
          {error && (
            <span className="bd-error" role="alert">
              {error}
            </span>
          )}
          <button className="secondary" disabled={busy} onClick={cancel}>
            {(detail || confirm || start) && <ArrowLeft size={15} />}
            {detail || confirm || start ? '返回清单' : '关闭整理'}
          </button>
          {done ? (
            <button className="primary" disabled={busy} onClick={() => change({})}>
              继续整理
            </button>
          ) : start ? (
            <button
              className="primary"
              disabled={busy || (!Object.keys(proposed).length && !Object.keys(bindings).length)}
              onClick={calculate}
            >
              {Object.keys(proposed).length
                ? '重算取数候选 · ' + Object.keys(proposed).length + ' 场'
                : '恢复未指定来源'}
              <ArrowRight size={14} />
            </button>
          ) : detail ? (
            <button className="primary" onClick={() => openBrief(detail.row.id)}>
              查看原提纲
            </button>
          ) : confirm ? (
            <button
              className="primary"
              disabled={
                busy || !ack || !note.trim() || (!!pending && !partial) || (!!bound.length && !acceptSources)
              }
              onClick={submit}
            >
              确认生成 {selected.length} 份草稿
            </button>
          ) : (
            <>
              {can('internal') && (
                <button className="secondary" disabled={!selected.length || busy} onClick={xlsx}>
                  <FileSpreadsheet size={15} />
                  导出内部核实表
                </button>
              )}
              <button className="primary" disabled={!selected.length || busy} onClick={() => review(true)}>
                核对所选 · {selected.length} 场<ArrowRight size={15} />
              </button>
            </>
          )}
        </>
      }
    >
      {done ? (
        <section className="bd-done">
          <b>
            <Check size={17} />
            已生成 {done.items.length} 份独立访谈草稿
          </b>
          <p>
            批次 {done.batch.slice(0, 8)} · 字段均待人工确认，项目工作簿未改动。可从「记录与复核」继续访谈。
          </p>
          {done.items.map((r) => (
            <div className="bd-line" key={r.id}>
              <div className="bd-grow">
                <b>{r.title}</b>
                <small>
                  {r.fields} 个字段 · {r.follow} 个待追问 · {r.pending} 道未答齐
                </small>
              </div>
              <button className="link" disabled={busy} onClick={() => openDraft(r.id)}>
                打开草稿
                <ArrowRight size={14} />
              </button>
            </div>
          ))}
        </section>
      ) : start && unbound.length ? (
        <BriefSources rows={unbound} {...{ proposed, busy, call, start }} set={suggest} args={fieldsArgs} />
      ) : detail ? (
        <Fields {...detail} />
      ) : confirm ? (
        <div className="bd-review">
          <p>
            将整理 {selected.length}{' '}
            场，逐场保留原提纲和段号。已答复的内容带入访谈，需补证只记录状态和依据。不会确认字段或写入
            Mapping。
          </p>
          {suspicious > 0 && (
            <p className="mt-caution">
              有 {suspicious} 个字段疑似答复错位，已列为待追问。可先返回查看题号与原始依据。
            </p>
          )}
          <div className="mt-scroll">
            {selected.map((r) => (
              <div key={r.id} className="bd-line">
                <b className="bd-grow">
                  {r.title} · R{r.revision}
                  {r.lookup?.selected && (
                    <small>
                      起草主表　{selectedOrigin(r)?.system} V{selectedOrigin(r)?.version} · {r.source}　候选{' '}
                      {r.lookup.before?.grounded} → {r.counts?.grounded}
                    </small>
                  )}
                </b>
                <span>
                  已答 {r.resolved} / {r.total} 题
                </span>
                <span>{r.counts?.follow} 个字段待追问</span>
              </div>
            ))}
          </div>
          <label>
            交接依据
            <input
              value={note}
              maxLength={280}
              onChange={(e) => record(e.target.value)}
              placeholder="会议纪要、已收回的答复批次或待跟进事项"
            />
          </label>
          {!!bound.length && (
            <label className="bd-check">
              <input type="checkbox" checked={acceptSources} onChange={(e) => authorize(e.target.checked)} />
              已核对 {bound.length} 场的客户字典版本和主表，仅用于起草。未采用的来源和关联关系继续核实。
            </label>
          )}
          {pending > 0 && (
            <label className="bd-check">
              <input type="checkbox" checked={partial} onChange={(e) => proceed(e.target.checked)} />
              还有 {pending} 道题未答或需补证，已安排在访谈草稿中继续跟进。
            </label>
          )}
          <label className="bd-check">
            <input type="checkbox" checked={ack} onChange={(e) => accept(e.target.checked)} />
            已核对以上场次。转草稿后原提纲停止接收答复，已发出的表格也不能再更新这些场次。
          </label>
        </div>
      ) : (
        <>
          <form
            className="bd-line bd-controls"
            onSubmit={(e) => {
              e.preventDefault()
              change({ q: word.trim() })
            }}
          >
            <select
              aria-label="提纲范围"
              value={filters.demo ? '1' : '0'}
              disabled={busy}
              onChange={(e) => change({ demo: e.target.value === '1', q: '' })}
            >
              <option value="0">项目提纲</option>
              <option value="1">合成练习</option>
            </select>
            <select
              aria-label="答复完整性"
              value={filters.mode}
              disabled={busy}
              onChange={(e) => change({ mode: e.target.value })}
            >
              <option value="">全部有答复的场次</option>
              <option value="full">已答齐</option>
              <option value="open">未答齐</option>
            </select>
            <input
              type="search"
              placeholder="提纲、表名或经办人"
              maxLength={100}
              aria-label="搜索待整理提纲"
              value={word}
              onChange={(e) => search(e.target.value)}
            />
            <button className="secondary" disabled={busy} type="submit">
              <Search size={15} />
              查找
            </button>
            <button
              className="link"
              disabled={busy}
              type="button"
              onClick={() => change({ mode: '', q: '' })}
            >
              <RefreshCw size={14} />
              刷新
            </button>
          </form>
          {plan && (
            <>
              <div className="bd-stats">
                <div>
                  <span>未转访谈</span>
                  <b>{fmt(scope?.total || 0)} 场</b>
                </div>
                <div>
                  <span>当前版有答复</span>
                  <b>{fmt(scope?.answered || 0)} 场</b>
                </div>
                <div>
                  <span>尚无有效答复</span>
                  <b>{fmt(scope?.empty || 0)} 场</b>
                </div>
                <div>
                  <span>先衔接工作簿</span>
                  <b>{fmt(scope?.stale || 0)} 场</b>
                </div>
              </div>
              <p>
                {plan.version ? '工作簿 V' + plan.version : '尚无已存工作簿'} ·
                按本题答复、其他段落和追问项拆分字段。核实题目、来源和单位后再进入草稿。
              </p>
              <div className="bd-line">
                <b>筛选结果 {fmt(plan.total)} 场</b>
                {!!unbound.length && (
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => pick((unbound.find((r) => r.lookup?.options.length) || unbound[0]).id)}
                  >
                    <Database size={14} />
                    按答复查字典
                  </button>
                )}
                {!!Object.keys(bindings).length && (
                  <button
                    className="link"
                    disabled={busy}
                    onClick={() => mark([...new Set([...chosen, ...Object.keys(bindings)])])}
                  >
                    选择已对源 · {Object.keys(bindings).length} 场
                  </button>
                )}
                <button
                  className="link"
                  disabled={busy || !all.length}
                  onClick={() => mark([...new Set([...chosen, ...all])])}
                >
                  选择本页已答齐
                </button>
                {chosen.length > 0 && (
                  <button className="link" disabled={busy} onClick={() => mark([])}>
                    清空选择
                  </button>
                )}
                <small className="bd-end">每页 {plan.page} 场 · 翻页或筛选清空本页选择和拟用主表</small>
              </div>
              <div className="mt-scroll">
                <table className="mt-table bd-list">
                  <thead>
                    <tr>
                      {[
                        '选择',
                        '提纲与目标表',
                        '主来源',
                        '已答 / 总题',
                        '候选待核',
                        '其他原话',
                        '待追问',
                        '核对',
                      ].map((k) => (
                        <th key={k}>{k}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {plan.items.map((r) => (
                      <tr key={r.id} className={chosen.includes(r.id) ? 'active' : ''}>
                        <td>
                          <input
                            type="checkbox"
                            aria-label={'选择提纲 ' + r.title}
                            disabled={busy || !!r.hold}
                            checked={chosen.includes(r.id)}
                            onChange={(e) =>
                              mark(e.target.checked ? [...chosen, r.id] : chosen.filter((k) => k !== r.id))
                            }
                          />
                        </td>
                        <td>
                          <b>{r.title}</b>
                          <small>
                            {r.table} · R{r.revision} · {r.owner}
                          </small>
                        </td>
                        {r.counts ? (
                          <>
                            <td>
                              {r.lookup ? (
                                <>
                                  <button className="link bs-open" disabled={busy} onClick={() => pick(r.id)}>
                                    {r.source ||
                                      (r.lookup.options.length
                                        ? r.lookup.options.length + ' 张表可核实'
                                        : '未指定主来源')}
                                  </button>
                                  <small>
                                    {r.lookup.selected
                                      ? selectedOrigin(r)?.system + ' V' + selectedOrigin(r)?.version
                                      : r.lookup.notice ||
                                        '引用 ' + r.lookup.total + ' 处 · ' + r.lookup.ambiguous + ' 处重名'}
                                  </small>
                                </>
                              ) : (
                                r.source
                              )}
                            </td>
                            <td>
                              {r.resolved} / {r.total}
                              {r.answered > r.resolved && <small>需补证 {r.answered - r.resolved}</small>}
                            </td>
                            <td>
                              {r.lookup?.before && (
                                <span className="bs-count">{r.lookup.before.grounded} → </span>
                              )}
                              {r.counts.grounded}
                            </td>
                            <td>{r.counts.other}</td>
                            <td>
                              {r.counts.follow}
                              {!!r.counts.misplaced && (
                                <small className="bd-alert">疑似错位 {r.counts.misplaced}</small>
                              )}
                            </td>
                          </>
                        ) : (
                          <td colSpan={5} className="bd-alert">
                            {r.hold}
                          </td>
                        )}
                        <td>
                          {r.counts && (
                            <button className="link" disabled={busy} onClick={() => details(r)}>
                              核实字段
                            </button>
                          )}
                          <button className="link" disabled={busy} onClick={() => openBrief(r.id)}>
                            原提纲
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {!plan.items.length && (
                <p className="bd-empty">
                  当前范围没有可整理的答复。先在会前提纲登记或回收业务答复，旧版请先核对衔接。
                </p>
              )}
              {plan.total > plan.page && (
                <div className="bd-line">
                  <button
                    className="link"
                    disabled={busy || !plan.offset}
                    onClick={() => change({ offset: plan.offset - plan.page })}
                  >
                    上一页
                  </button>
                  {1 + Math.floor(plan.offset / plan.page)} / {Math.ceil(plan.total / plan.page)}
                  <button
                    className="link"
                    disabled={busy || plan.offset + plan.page >= plan.total}
                    onClick={() => change({ offset: plan.offset + plan.page })}
                  >
                    下一页
                  </button>
                </div>
              )}
            </>
          )}
        </>
      )}
    </Overlay>
  )
}

function Fields({ row: r, data: d }: { row: Row; data: Detail }) {
  const [status, change] = useState('')
  const [q, search] = useState('')
  const [refs, toggle] = useState(false)
  const values = d.rows.filter(
    (f) =>
      (!status || (status === '疑似错位' ? f.misplaced : f.state === status)) &&
      [f.id, f.key, f.label, f.field, f.column, f.text, f.note, f.prior]
        .join(' ')
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  )
  return (
    <>
      <div className="bd-line">
        <b>
          {r.title} · R{r.revision}
        </b>
        <small>
          {r.table} · {r.scene} · {r.day}
        </small>
      </div>
      {!!r.risk?.length && <p className="mt-caution">{r.risk.join('。')}</p>}
      <div className="bd-line">
        <button className="secondary" onClick={() => toggle(!refs)}>
          {refs ? '返回字段' : '全部答复原话 · ' + d.refs.length + ' 题'}
        </button>
        {!refs && (
          <>
            <select aria-label="字段整理结果" value={status} onChange={(e) => change(e.target.value)}>
              <option value="">全部字段</option>
              {['候选待核', '核实其他原话', '待追问', '疑似错位'].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
            <input
              type="search"
              value={q}
              onChange={(e) => search(e.target.value)}
              aria-label="搜索整理字段"
              placeholder="题号、字段、原话或来源"
            />
            <small>
              {values.length} / {d.rows.length} 个字段
            </small>
          </>
        )}
      </div>
      <div className="mt-scroll bd-fields" key={String(refs) + status}>
        {refs ? (
          <table className="mt-table">
            <thead>
              <tr>
                {['题号', '对象', '段号', '整理后原话'].map((k) => (
                  <th key={k}>{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {d.refs.map((v) => (
                <tr key={v.key}>
                  <td>{v.key}</td>
                  <td>{v.subject}</td>
                  <td>P{v.line}</td>
                  <td>{v.text}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <table className="mt-table">
            <thead>
              <tr>
                {['目标字段', '本题原话与依据', '原 Mapping', '提及来源和加工', '整理结果'].map((k) => (
                  <th key={k}>{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {values.map((f) => (
                <tr key={f.id}>
                  <td>
                    <b>{f.label || f.id}</b>
                    <small>
                      {f.key} · {f.field}
                    </small>
                  </td>
                  <td>
                    {f.text ? (
                      <>
                        <span>
                          P{f.line}　{f.text}
                        </span>
                        <small>
                          {f.author} · {f.day} · {f.basis}
                        </small>
                      </>
                    ) : (
                      <span>{f.status}</span>
                    )}
                  </td>
                  <td>{f.prior || '—'}</td>
                  <td>
                    {[f.column, f.rule].filter(Boolean).join(' · ') || '—'}
                    {f.refs.length > 0 && <small>引用 {f.refs.map((n) => 'P' + n).join('、')}</small>}
                  </td>
                  <td>
                    <b className={f.misplaced ? 'bd-alert' : ''}>
                      {f.misplaced ? '疑似错位 · 待追问' : f.state}
                    </b>
                    <small>{f.note || '建议' + f.action + '，尚未确认'}</small>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {!refs && !values.length && <p className="bd-empty">当前条件没有对应的字段。</p>}
      </div>
      <p>
        对照原题核实来源、码值、例外和转换顺序。其他段落生成的候选不代表本题已答复。疑似错位项需核实原表和业务样本。
      </p>
    </>
  )
}
