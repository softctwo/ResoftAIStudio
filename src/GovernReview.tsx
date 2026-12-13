import { Fragment, useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, ChevronDown, ShieldCheck } from 'lucide-react'
import { qa } from './quality'
import { count } from './batch'
import { Spinner, Overlay } from './common'
import { unitName, versions, type Group, type Dispatch, type Board } from './govern'
import { Coverage } from './GovernEvidence'

type Review = Pick<Dispatch, 'item' | 'proof'> & { ready: boolean; blocks: string[] }
type Batch = { rows: Review[]; ready: number; passed: number; total: number }
type Props = {
  project: string
  actor: string
  state: Board
  groups: Group[]
  close: () => void
  refresh: (message: string) => void
}
const LIMIT = 300
const PAGE = 20

export function GovernReview({ project, state, actor, groups, close, refresh }: Props) {
  const [plan, set] = useState<Batch>()
  const [error, fail] = useState('')
  const [target, open] = useState('')
  const [status, filter] = useState('')
  const [page, turn] = useState(0)
  const [codes, choose] = useState<string[]>([])
  const [note, write] = useState('')
  const [ok, confirm] = useState(false)
  const [busy, pending] = useState(false)
  const [part, change] = useState(0)
  const id = state.latest
  useEffect(() => {
    let stale = false
    set(undefined)
    fail('')
    const cohort = groups.slice(part * LIMIT, (part + 1) * LIMIT)
    qa<Batch>(project, 'govAudit', { id, actor, versions: versions(cohort) })
      .then((p) => {
        if (!stale) set(p)
      })
      .catch((e) => {
        if (!stale) fail(e.message)
      })
    return () => {
      stale = true
    }
  }, [project, groups, id, actor, part])
  const active = new Set(codes)
  const rows = plan?.rows.filter((r) => !status || (status === '可核验' ? r.ready : !r.ready)) || []
  const current = rows.slice(page * PAGE, (page + 1) * PAGE)
  const choices = current.filter((r) => r.ready).map((r) => r.item.code)
  const selected = plan?.rows.filter((r) => active.has(r.item.code)) || []
  const chooseRows = (values: string[], yes: boolean) => {
    if (yes) values.forEach((v) => active.add(v))
    else values.forEach((v) => active.delete(v))
    choose([...active])
    confirm(false)
  }
  const reset = (s: string) => {
    filter(s)
    turn(0)
    open('')
    choose([])
    confirm(false)
  }
  const sign = async () => {
    if (!plan || !ok || !selected.length) return
    pending(true)
    fail('')
    try {
      const v = await qa<{ total: number; updated: number }>(project, 'govSign', {
        actor,
        id,
        note,
        confirmed: true,
        versions: versions(selected.map((e) => e.item)),
        proofs: Object.fromEntries(selected.map((e) => [e.item.code, e.proof.digest])),
      })
      refresh('已核验 ' + v.updated + ' 组，覆盖 ' + count(v.total) + ' 项规则与业务键组合')
    } catch (e) {
      fail((e as Error).message)
      pending(false)
    }
  }
  return (
    <Overlay
      size="gv-task"
      onClose={() => {
        if (!busy) close()
      }}
      title={
        <>
          <ShieldCheck size={19} />
          批量核验 · 第 {state.revision} 轮
        </>
      }
      footer={
        <>
          {error && (
            <div role="alert" className="form-error">
              {error}
            </div>
          )}
          <button className="secondary" onClick={close} disabled={busy}>
            返回清单
          </button>
          <button
            className="primary"
            onClick={sign}
            disabled={busy || !ok || !selected.length || !note.trim()}
          >
            {busy && <Spinner />}核验选中 {selected.length} 组
          </button>
        </>
      }
    >
      <div className="qa qa-stack gv">
        <div className="qa-bar">
          <p>筛选范围内待复测 {groups.length} 组。逐组核实原有及后续新增异常键，换组记录仍需跟踪。</p>
          {groups.length > LIMIT && (
            <select
              value={part}
              className="gv-part"
              aria-label="核验范围"
              disabled={busy}
              onChange={(e) => {
                change(+e.target.value)
                reset('')
                write('')
              }}
            >
              {Array.from({ length: Math.ceil(groups.length / LIMIT) }, (_, i) => (
                <option key={i} value={i}>
                  第 {i * LIMIT + 1} 至 {Math.min((i + 1) * LIMIT, groups.length)} 组
                </option>
              ))}
            </select>
          )}
        </div>
        {!plan ? (
          !error && (
            <div className="qa-line">
              <Spinner />
              正在按轮次核对底稿和原业务键
            </div>
          )
        ) : (
          <>
            <div className="gv-tally">
              {[
                ['本批分组', plan.rows.length],
                ['符合核验条件', plan.ready],
                ['暂不可核验', plan.rows.length - plan.ready],
                ['跨轮去重', plan.total],
                ['逐键通过', plan.passed],
              ].map(([k, n]) => (
                <span key={k}>
                  {k}
                  <b>{count(Number(n))}</b>
                </span>
              ))}
            </div>
            <div className="qa-bar">
              <div className="qa-line">
                {['', '可核验', '暂不可核验'].map((s) => (
                  <button
                    className={s === status ? 'primary' : 'secondary'}
                    onClick={() => reset(s)}
                    disabled={busy}
                    key={s}
                  >
                    {s || '本批全部'}
                  </button>
                ))}
              </div>
              {rows.length > PAGE && (
                <div className="qa-line">
                  <button aria-label="核验上一页" disabled={!page || busy} onClick={() => turn(page - 1)}>
                    <ArrowLeft size={14} />
                  </button>
                  {page + 1} / {Math.ceil(rows.length / PAGE)}
                  <button
                    aria-label="核验下一页"
                    disabled={busy || (page + 1) * PAGE >= rows.length}
                    onClick={() => turn(page + 1)}
                  >
                    <ArrowRight size={14} />
                  </button>
                </div>
              )}
            </div>
            {!rows.length ? (
              <p>当前没有符合此条件的分组。</p>
            ) : (
              <div className="qa-scroll gv-grid gv-verify">
                <table>
                  <thead>
                    <tr>
                      <th>
                        <input
                          type="checkbox"
                          aria-label="勾选本页可核验项"
                          disabled={!choices.length || busy}
                          checked={!!choices.length && choices.every((k) => active.has(k))}
                          onChange={(e) => chooseRows(choices, e.target.checked)}
                        />
                      </th>
                      <th>{state.board!.dimension || '分组'}与规则</th>
                      <th>核实结论和处置</th>
                      <th>凭据与提交人</th>
                      <th>通过 / 应查</th>
                      <th>核验依据</th>
                    </tr>
                  </thead>
                  <tbody>
                    {current.map(({ item: t, proof: v, blocks, ready }) => (
                      <Fragment key={t.code}>
                        <tr className={active.has(t.code) ? 'qa-target' : ''}>
                          <td>
                            <input
                              aria-label={'核验 ' + unitName(state.board!.dimension, t.unit) + ' ' + t.rule}
                              type="checkbox"
                              checked={active.has(t.code)}
                              disabled={busy || !ready}
                              onChange={(e) => chooseRows([t.code], e.target.checked)}
                            />
                          </td>
                          <td>
                            <span className="gv-unit">{unitName(state.board!.dimension, t.unit)}</span> ·{' '}
                            {t.rule}
                            <small>
                              {t.field}　{t.owner}
                            </small>
                          </td>
                          <td>
                            <b>{t.cause}</b>
                            <p>{t.analysis}</p>
                            {t.measure}
                          </td>
                          <td>
                            {t.reference}
                            <small>
                              {t.submitted}
                              {t.sender && ' · 表内 ' + t.sender}
                            </small>
                          </td>
                          <td>
                            {count(v.counts.passed)} / {count(v.total)}
                            {!!v.added && <small>含新增 {count(v.added)}</small>}
                            {!!v.counts.moved && <small>换组 {v.counts.moved}</small>}
                          </td>
                          <td>
                            <button
                              className={'link ' + (!ready ? 'gv-alert' : '')}
                              aria-expanded={target === t.code}
                              onClick={() => open(target === t.code ? '' : t.code)}
                            >
                              {ready ? '符合条件' : '暂不可核验'}
                              <ChevronDown size={13} />
                            </button>
                            {!!blocks.length && <small>{blocks.join('。')}</small>}
                          </td>
                        </tr>
                        {target === t.code && (
                          <tr>
                            <td colSpan={6}>
                              <Coverage proof={v} />
                              <small>核验摘要 {v.digest}</small>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <small>
              同组同规则按业务键去重，跨组分别检查。表头只勾选本页，翻页保留勾选，切换条件会清空。未勾选项保持原状态。
            </small>
            {plan.ready > 0 && (
              <>
                <label>
                  共同复核意见
                  <textarea
                    rows={2}
                    maxLength={500}
                    value={note}
                    placeholder="仅将复核意见相同、已逐组核实依据的项目一起签收"
                    disabled={busy}
                    onChange={(e) => {
                      write(e.target.value)
                      confirm(false)
                    }}
                  />
                </label>
                <label className="qa-consent">
                  <input
                    type="checkbox"
                    checked={ok}
                    disabled={busy || !selected.length}
                    onChange={(e) => confirm(e.target.checked)}
                  />
                  我已核实所选 {selected.length} 组的处置依据和复测结果，确认逐组记录上述意见
                </label>
              </>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
