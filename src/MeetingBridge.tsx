import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, FileDiff, RefreshCw, Search } from 'lucide-react'
import type { Call, Revision } from './meeting'
import { Overlay, Spinner } from './common'
import './meeting-bridge.css'

type Props = { call: Call; dirty: boolean; aligned: () => Promise<void>; view: (id: string) => void }
type Group = { demo: number; base: number; total: number; fields: number }
type Index = { current: number; groups: Group[] }
type Row = {
  id: string
  revision: number
  title: string
  owner: string
  state: string
  fields: number
  pending: number
  tab: string
  day: string
  hold: string
  scope?: string
  shifts?: number
  copied?: number
  boundary?: boolean
  trial?: string
  joins?: number
  checks?: string[]
}
type Plan = {
  before: number
  after: number
  q: string
  demo: boolean
  items: Row[]
  token: string
  offset: number
  total: number
  page: number
}
type Receipt = { batch: string; before: number; after: number; items: { row: Revision; kept: number }[] }
const version = (v: number) => (v ? 'V' + v : '初始空簿')
const num = (v: number) => v.toLocaleString('zh-CN')

export default function MeetingBridge(props: Props) {
  const [opened, show] = useState(false)
  return (
    <>
      <button
        className="secondary"
        disabled={props.dirty}
        title={props.dirty ? '请先保存项目工作簿' : '比较各版本的访谈依据'}
        onClick={() => show(true)}
      >
        <FileDiff size={15} />
        草稿换版
      </button>
      {opened && <Bridge {...props} close={() => show(false)} />}
    </>
  )
}
function Bridge({ call, dirty, aligned, view, close }: Props & { close: () => void }) {
  const [index, show] = useState<Index>()
  const [plan, set] = useState<Plan>()
  const [g, group] = useState(0)
  const [q, word] = useState('')
  const [ids, mark] = useState<string[]>([])
  const [stage, confirm] = useState(false)
  const [retain, keep] = useState(false)
  const [note, record] = useState('')
  const [ack, sign] = useState(false)
  const [done, finish] = useState<Receipt>()
  const [error, fail] = useState('')
  const [busy, lock] = useState(true)
  const [round, change] = useState(0)
  const selected = plan?.items.filter((r) => ids.includes(r.id)) || []
  const confirmed = selected.reduce((a, r) => a + (r.copied || 0), 0)
  const choice = index?.groups[g]
  const all = plan?.items.filter((r) => !r.hold).map((r) => r.id) || []
  const open = (id: string) => {
    close()
    view(id)
  }
  const select = (v: string[]) => {
    mark(v)
    confirm(false)
    keep(false)
    sign(false)
    record('')
  }
  const reload = () => {
    show(undefined)
    set(undefined)
    group(0)
    word('')
    finish(undefined)
    select([])
    change(round + 1)
  }
  useEffect(() => {
    let live = true
    lock(true)
    fail('')
    call<Index>('bridgeIndex')
      .then((x) => {
        if (live) show(x)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
      .finally(() => {
        if (live) lock(false)
      })
    return () => {
      live = false
    }
  }, [call, round])
  async function run(fn: () => Promise<void>) {
    if (busy) return
    lock(true)
    fail('')
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  const fetchRows = (offset = 0) =>
    run(async () => {
      if (!choice) return
      set(undefined)
      select([])
      set(await call<Plan>('bridgePlan', { version: choice.base, demo: !!choice.demo, q: q.trim(), offset }))
    })
  const save = () =>
    run(async () => {
      if (!plan || dirty) return
      const result = await call<Receipt>('bridgeSave', {
        version: plan.before,
        demo: plan.demo,
        q: plan.q,
        offset: plan.offset,
        confirmed: ack,
        token: plan.token,
        ids,
        retain,
        acceptChecked: retain,
        note: note.trim(),
      })
      finish(result)
      confirm(false)
      await aligned()
    })
  const back = () => {
    if (busy) return
    if (stage) {
      confirm(false)
      sign(false)
      keep(false)
      fail('')
    } else close()
  }
  return (
    <Overlay
      size="mt-dialog mb-dlg"
      title={done ? '草稿已换版' : stage ? '确认草稿换版' : '核对访谈草稿与新版 Mapping'}
      onClose={back}
      footer={
        <>
          {busy && <Spinner />}
          {error && (
            <span role="alert" className="mb-risk">
              {error}
            </span>
          )}
          <button disabled={busy} className="secondary" onClick={back}>
            {stage ? '返回对照' : '关闭换版'}
          </button>
          {done ? (
            <button className="primary" disabled={busy} onClick={reload}>
              继续核对
            </button>
          ) : stage ? (
            <button className="primary" onClick={save} disabled={!note.trim() || !ack || busy || dirty}>
              另存 {selected.length} 份新版草稿
            </button>
          ) : (
            plan && (
              <button
                className="primary"
                disabled={busy || !ids.length || dirty}
                onClick={() => confirm(true)}
              >
                核对所选 · {ids.length} 份<ArrowRight size={15} />
              </button>
            )
          )}
        </>
      }
    >
      {done ? (
        <section className="mb-block">
          <b>
            <Check size={15} /> {done.items.length} 份草稿已由 {version(done.before)} 衔接至 V{done.after}
          </b>
          <p>
            换版批次 {done.batch.slice(0, 8)} ·
            旧稿可从历史修订查看，项目工作簿没有改动。请在新版草稿上重新检查影响。
          </p>
          {done.items.map(({ row: r, kept: k }) => (
            <div className="mb-line" key={r.id}>
              <b className="mb-wide">
                {r.title} · R{r.revision}
              </b>
              <span>沿用 {k} 个字段确认标记</span>
              <button className="link" onClick={() => open(r.id)} disabled={busy}>
                打开新版草稿
                <ArrowRight size={14} />
              </button>
            </div>
          ))}
        </section>
      ) : stage && plan ? (
        <section className="mb-block">
          <div className="mb-source">
            <b>
              {version(plan.before)} → V{plan.after} · {num(selected.length)} 份草稿
            </b>
            <p>
              原话、字段定义、取数选择和说明随稿保留。关联确认、范围核实、影响预检和业务验算结论不会沿用。
            </p>
          </div>
          <div className="mt-scroll">
            {selected.map((r) => (
              <div key={r.id} className="mb-line">
                <b className="mb-wide">
                  {r.title} · R{r.revision}
                </b>
                <span>
                  {r.fields} 字段 · 已核实 {r.copied}
                </span>
                {r.trial && <span className="mb-risk">需重新验算</span>}
              </div>
            ))}
          </div>
          <label>
            换版依据
            <input
              value={note}
              maxLength={280}
              placeholder="版本变更单、核对范围及相关负责人"
              onChange={(e) => record(e.target.value)}
            />
          </label>
          {confirmed > 0 && (
            <label className="mb-check">
              <input
                type="checkbox"
                checked={retain}
                onChange={(e) => {
                  keep(e.target.checked)
                  sign(false)
                }}
              />
              我已核实字段依据未变，沿用原草稿中 {num(confirmed)} 个字段确认标记。未选时全部转为待确认。
            </label>
          )}
          <label className="mb-check">
            <input type="checkbox" checked={ack} onChange={(e) => sign(e.target.checked)} />
            已逐份核对，按上述范围另存修订。只形成草稿，需重新预检和提交。
          </label>
        </section>
      ) : (
        <>
          <div className="mb-source">
            <b>{index ? '当前工作簿 V' + index.current : '正在读取可编辑版本'}</b>
            <p>只列当前工作区可编辑的旧版草稿和已撤回记录。团队模式仅列本人记录。核实前请先保存访谈编辑。</p>
          </div>
          <form
            className="mb-line"
            onSubmit={(e) => {
              e.preventDefault()
              void fetchRows()
            }}
          >
            {index && !!index.groups.length && (
              <>
                <select
                  aria-label="选择草稿原版本"
                  disabled={busy}
                  value={g}
                  onChange={(e) => {
                    group(Number(e.target.value))
                    set(undefined)
                    select([])
                    word('')
                  }}
                >
                  {index.groups.map((r, i) => (
                    <option value={i} key={i}>
                      {r.demo ? '演练' : '项目'} · {version(r.base)} · {num(r.total)} 份 · {num(r.fields)}{' '}
                      字段
                    </option>
                  ))}
                </select>
                <input
                  type="search"
                  aria-label="查询待换版草稿"
                  placeholder="主题、表名、场景或业务确认人"
                  value={q}
                  onChange={(e) => {
                    word(e.target.value)
                    set(undefined)
                    select([])
                    fail('')
                  }}
                  maxLength={90}
                  disabled={busy}
                />
                <button className="primary" disabled={busy} type="submit">
                  <Search size={15} />
                  核对版本
                </button>
              </>
            )}
            <button className="link" type="button" disabled={busy} onClick={reload}>
              <RefreshCw size={14} />
              刷新
            </button>
          </form>
          {index && !choice && <p>没有需要换版的草稿。待复核版本由提交人撤回后可核对。</p>}
          {plan && (
            <>
              <div className="mb-line">
                <b>
                  共 {num(plan.total)} 份 · 本页可换版 {all.length} 份
                </b>
                <button
                  className="link"
                  disabled={busy || !all.length}
                  onClick={() => select(all.length === ids.length ? [] : all)}
                >
                  {ids.length && ids.length === all.length ? '取消本页' : '选择本页可换版草稿'}
                </button>
                {plan.q && <span>当前条件　{plan.q}</span>}
              </div>
              <div className="mt-scroll">
                <table className="mt-table">
                  <thead>
                    <tr>
                      {['选择', '草稿 / 原目标表', '修订', '字段数', '原确认', '核对结论与待办', '记录'].map(
                        (k) => (
                          <th key={k}>{k}</th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {plan.items.map((r) => (
                      <tr key={r.id} className={ids.includes(r.id) ? 'active' : ''}>
                        <td>
                          <input
                            type="checkbox"
                            aria-label={'选择草稿 ' + r.title}
                            checked={ids.includes(r.id)}
                            disabled={busy || !!r.hold}
                            onChange={(e) =>
                              select(e.target.checked ? [...ids, r.id] : ids.filter((k) => k !== r.id))
                            }
                          />
                        </td>
                        <td>
                          <b>{r.title}</b>
                          <small>
                            {r.tab} · {r.owner} · {r.day}
                          </small>
                        </td>
                        <td>
                          R{r.revision}
                          <small>{r.state}</small>
                        </td>
                        <td>{r.fields}</td>
                        <td>{r.copied ?? '—'}</td>
                        <td>
                          {r.hold ? (
                            <span className="mb-risk">{r.hold}</span>
                          ) : (
                            <>
                              <details>
                                <summary>依据一致 · {r.checks?.length} 项</summary>
                                <p>{r.checks?.join('、')}</p>
                                <small>范围摘要 {r.scope?.slice(0, 12)}</small>
                              </details>
                              {!!r.shifts && <small>新增目标的预计行号后移或前移 {r.shifts} 处</small>}
                              {!!r.joins && <small>重核关联 {r.joins} 项</small>}
                              {r.boundary && <small>重新核实筛选范围</small>}
                              {r.trial && <small className="mb-risk">需重新验算</small>}
                            </>
                          )}
                        </td>
                        <td>
                          <button className="link" disabled={busy} onClick={() => open(r.id)}>
                            查看原稿
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {plan.total > plan.page && (
                <div className="mb-line">
                  <button
                    className="link"
                    disabled={busy || !plan.offset}
                    onClick={() => fetchRows(plan.offset - plan.page)}
                  >
                    <ArrowLeft size={14} />
                    上一页
                  </button>
                  {1 + Math.floor(plan.offset / plan.page)} / {Math.ceil(plan.total / plan.page)}
                  <button
                    className="link"
                    disabled={busy || plan.offset + plan.page >= plan.total}
                    onClick={() => fetchRows(plan.offset + plan.page)}
                  >
                    下一页
                    <ArrowRight size={14} />
                  </button>
                </div>
              )}
              <p>
                依据变化的草稿请从原稿核对纪要和新版差别。每次最多 {plan.page}{' '}
                份，重新查询和翻页都会清空选择。
              </p>
            </>
          )}
        </>
      )}
    </Overlay>
  )
}
