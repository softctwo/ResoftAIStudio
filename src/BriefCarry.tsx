import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, FileDiff, GitBranch, RefreshCw, Search } from 'lucide-react'
import type { Call } from './meeting'
import { Overlay, Spinner } from './common'
import { fmt } from './brief-dispatch'
import './brief-carry.css'

type Group = { version: number; demo: number; total: number; answered: number }
type Index = { current: number; groups: Group[] }
type Row = {
  id: string
  title: string
  table: string
  scene: string
  revision: number
  total: number
  answered: number
  resolved: number
  hold: string
  scope: string
}
type Plan = {
  items: Row[]
  before: number
  after: number
  page: number
  offset: number
  more: boolean
  token: string
}
type Result = {
  batch: string
  items: Pick<Row, 'id' | 'title' | 'revision' | 'answered'>[]
  answered: number
  before: number
  after: number
}
type Props = {
  call: Call
  open: (id: string) => void
  close: () => void
  receive: () => void
  back: () => void
  dirty: boolean
}

export default function BriefCarry({ call, open, close, receive, back, dirty }: Props) {
  const [index, grouped] = useState<Index>()
  const [group, pick] = useState(0)
  const [plan, setPlan] = useState<Plan>()
  const [chosen, select] = useState<string[]>([])
  const [mode, filter] = useState('')
  const [q, search] = useState('')
  const [note, reason] = useState('')
  const [ack, confirm] = useState(false)
  const [error, fail] = useState('')
  const [busy, lock] = useState(true)
  const [done, finish] = useState<Result>()
  const [cycle, reset] = useState(0)

  function clear() {
    select([])
    confirm(false)
    reason('')
    fail('')
    filter('')
    search('')
    setPlan(undefined)
  }
  useEffect(() => {
    let live = true
    clear()
    lock(true)
    finish(undefined)
    grouped(undefined)
    pick(0)
    async function load() {
      const list = await call<Index>('briefCarryIndex')
      if (!live) return
      grouped(list)
      if (list.groups.length) {
        const { version, demo } = list.groups[0]
        const result = await call<Plan>('briefCarryPlan', { version, demo: !!demo })
        if (live) setPlan(result)
      }
    }
    void load()
      .catch((e) => {
        if (live) fail(e.message)
      })
      .finally(() => {
        if (live) lock(false)
      })
    return () => {
      live = false
    }
  }, [call, cycle])
  async function inspect(i: number, offset = 0) {
    if (!index || busy) return
    clear()
    lock(true)
    pick(i)
    const { version, demo } = index.groups[i]
    try {
      setPlan(await call<Plan>('briefCarryPlan', { version, demo: !!demo, offset }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  async function save() {
    if (!index || !plan || busy || !chosen.length || !ack || !note.trim() || dirty) return
    lock(true)
    fail('')
    try {
      const { version, demo } = index.groups[group]
      const saved = await call<Result>('briefCarrySave', {
        version,
        demo: !!demo,
        offset: plan.offset,
        ids: chosen,
        token: plan.token,
        confirmed: ack,
        note,
      })
      finish(saved)
      clear()
    } catch (e) {
      fail((e as Error).message)
      confirm(false)
    } finally {
      lock(false)
    }
  }
  const rows = plan?.items || []
  const eligible = rows.filter((m) => !m.hold)
  const visible = rows.filter(
    (m) =>
      (!mode || !!m.hold === (mode === 'blocked')) &&
      [m.table, m.scene, m.title, m.hold].join(' ').toLowerCase().includes(q.trim().toLowerCase()),
  )
  const ready = visible.filter((m) => !m.hold)
  const count = eligible.reduce((a, m) => a + (chosen.includes(m.id) ? m.answered : 0), 0)
  const toggle = (ids: string[]) => {
    select(ids)
    confirm(false)
  }
  const newSearch = (v: string) => {
    search(v)
    toggle([])
  }
  return (
    <Overlay
      size="bf-window bs-popup bd-popup carry-window"
      title={
        <>
          <GitBranch size={18} />
          批量衔接 <small>核对两版 IT-Mapping</small>
          {busy && <Spinner />}
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="bs-error">
              {error}
            </div>
          )}
          {dirty && <div className="bs-error">工作簿还有未保存的编辑，请先处理后再衔接。</div>}
          {plan && (
            <label className="mt-check">
              <input
                type="checkbox"
                checked={ack}
                disabled={busy || dirty || !chosen.length}
                onChange={(e) => confirm(e.target.checked)}
              />
              已核对所选场次，保留 {fmt(count)} 项答复及原表题号
            </label>
          )}
          <span className="bs-spacer" />
          <button className="secondary" disabled={busy} onClick={back}>
            <ArrowLeft size={14} />
            返回编排
          </button>
          {plan && (
            <button
              className="primary"
              disabled={!ack || dirty || busy || !chosen.length || !note.trim()}
              onClick={save}
            >
              <Check size={15} />
              衔接 {chosen.length} 份提纲
            </button>
          )}
          {done && (
            <button className="primary" disabled={busy || dirty} onClick={receive}>
              进入答复回收
              <ArrowRight size={14} />
            </button>
          )}
        </>
      }
    >
      <div className="bs-wrap">
        <div className="bs-tools">
          <span className="carry-current">当前工作簿 V{index?.current ?? '–'}</span>
          {!!index?.groups.length && !done && (
            <select
              aria-label="选择原工作簿"
              value={group}
              disabled={busy}
              onChange={(e) => void inspect(+e.target.value)}
            >
              {index.groups.map((g, i) => (
                <option key={i} value={i}>
                  V{g.version} · {g.demo ? '演练' : '项目'} · {fmt(g.total)} 份待核对
                </option>
              ))}
            </select>
          )}
          <span className="bs-spacer" />
          <button className="secondary" disabled={busy} onClick={() => reset(cycle + 1)}>
            <RefreshCw size={14} />
            {done ? '继续核对' : '重新查询'}
          </button>
        </div>
        {done ? (
          <div className="carry-receipt">
            <b>
              <Check size={17} />
              已衔接 {done.items.length} 份提纲 · 保留 {fmt(done.answered)} 项答复
            </b>
            <p>
              工作簿 V{done.before} → V{done.after}　批次 #{done.batch.slice(0, 10)}{' '}
              。已发的原题可以继续回收。若一份表还含暂停场次，请先单独处理这些场次。
            </p>
            <div className="carry-done">
              {done.items.map((m) => (
                <div key={m.id}>
                  <span>{m.title}</span>
                  <small>
                    R{m.revision} · {m.answered} 项答复
                  </small>
                  <button className="link" onClick={() => open(m.id)}>
                    查看提纲
                  </button>
                </div>
              ))}
            </div>
          </div>
        ) : plan ? (
          <>
            <div className="carry-summary">
              <div>
                <b>
                  V{plan.before} → V{plan.after}　
                </b>
                本页 {rows.length} 份中 <strong>{eligible.length} 份两版一致</strong>，
                {rows.length - eligible.length} 份需单独核实
              </div>
              <p>
                逐场比对原版与当前版的目标、场景、字段映射、引用的源表与码表，重建并核对原题。只更新勾选的提纲，已发题号继续有效。中间版和外部口径变更需人工核实。
              </p>
            </div>
            <div className="bs-tools">
              <label className="bs-find">
                <Search size={15} />
                <input
                  value={q}
                  aria-label="筛选本页提纲"
                  placeholder="场景、表名、变化原因"
                  onChange={(e) => newSearch(e.target.value)}
                />
              </label>
              <select
                aria-label="换版核对结果"
                value={mode}
                onChange={(e) => {
                  filter(e.target.value)
                  toggle([])
                }}
              >
                <option value="">全部结果</option>
                <option value="ok">两版一致</option>
                <option value="blocked">单独核实</option>
              </select>
              <button
                className="link"
                disabled={busy || !ready.length}
                onClick={() => toggle(ready.map((m) => m.id))}
              >
                选择一致 {ready.length} 份
              </button>
              <button className="link" disabled={busy || !chosen.length} onClick={() => toggle([])}>
                清空
              </button>
              {(plan.more || plan.offset > 0) && (
                <div className="bs-page">
                  <button
                    className="icon-btn"
                    aria-label="核对上一页"
                    disabled={busy || !plan.offset}
                    onClick={() => void inspect(group, plan.offset - plan.page)}
                  >
                    <ArrowLeft size={14} />
                  </button>
                  {plan.offset + 1}–{plan.offset + rows.length}
                  <button
                    className="icon-btn"
                    aria-label="核对下一页"
                    disabled={busy || !plan.more}
                    onClick={() => void inspect(group, plan.offset + plan.page)}
                  >
                    <ArrowRight size={14} />
                  </button>
                </div>
              )}
            </div>
            {visible.length ? (
              <div className="mt-scroll bs-grid bd-grid">
                <table className="mt-table">
                  <thead>
                    <tr>
                      <th>选择</th>
                      <th>场景与提纲</th>
                      <th>已答复 / 需补证 / 总题数</th>
                      <th>核对结果</th>
                      <th>原记录</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((m) => (
                      <tr key={m.id} className={chosen.includes(m.id) ? 'bd-current' : ''}>
                        <td>
                          <input
                            type="checkbox"
                            aria-label={'衔接 ' + m.title}
                            disabled={busy || !!m.hold}
                            checked={chosen.includes(m.id)}
                            onChange={(e) =>
                              toggle(e.target.checked ? [...chosen, m.id] : chosen.filter((k) => k !== m.id))
                            }
                          />
                        </td>
                        <td>
                          <b>{m.title}</b>
                          <small>
                            {m.scene} · {m.table} · R{m.revision}
                          </small>
                        </td>
                        <td>
                          {m.resolved} / {m.answered - m.resolved} / {m.total}
                        </td>
                        <td>
                          {m.hold ? (
                            <span className="bs-hot">{m.hold}</span>
                          ) : (
                            <span className="carry-match">
                              <Check size={14} />
                              两版一致
                            </span>
                          )}
                        </td>
                        <td>
                          <button className="link" disabled={busy} onClick={() => open(m.id)}>
                            <FileDiff size={13} />
                            单份核对
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="bs-empty">
                <b>本页没有匹配的提纲</b>可更换筛选条件或进入其他分页。
              </div>
            )}
            <label className="carry-note">
              衔接依据
              <input
                value={note}
                maxLength={280}
                disabled={busy || !eligible.length}
                onChange={(e) => {
                  reason(e.target.value)
                  confirm(false)
                }}
                placeholder="填写变更单编号，说明为何所选场次可以继续使用原题"
              />
            </label>
          </>
        ) : (
          !busy &&
          !error && (
            <div className="bs-empty">
              <b>当前没有需要跨工作簿衔接的提纲</b>
              只列出绑定较早版本、尚未转访谈的提纲。单独升级来源字典时，请在会前提纲逐份核实。
            </div>
          )
        )}
      </div>
    </Overlay>
  )
}
