import { useState } from 'react'
import { Archive, BookOpenCheck, ChevronLeft, ChevronRight, History } from 'lucide-react'
import { batchApi } from './batch'
import { Overlay } from './common'
import type { Inspection, Choice, Outcome } from './grid-axis'
import { useAccess } from './Access'
import ResultTable from './GridResults'
import { blank, downloadAxis } from './grid-axis'
import { colLabel, description } from './grid-breakdown'
import './grid-history.css'

type Edition = {
  sheet: string
  detail: string
  id: string
  day: string
  created: number
  title: string
  actor: string
  digest: string
  selected: number
  matched: number
}
type Stored = {
  record: Edition
  view: Inspection
  outcome: Outcome
  source?: { source: Edition; same: number }
}
export type Entries = { items: Edition[]; offset: number; more: boolean }
type Match = { value: string; state: string; prior: string[]; reason: string; usable: boolean; code: string }
export type Comparison = {
  source: Edition
  priorStats: Record<string, number>
  priorNote: string
  changes: string[]
  items: Match[]
  counts: Record<string, number>
  missing: string[]
  inherited?: number[]
}
type Common = {
  project: string
  args: object
  execute: (message: string, fn: () => Promise<void>) => Promise<void>
}
function Original({ project, data: v, close }: { project: string; data: Stored; close: () => void }) {
  const { can } = useAccess()
  const [busy, setBusy] = useState(false)
  const [error, warn] = useState('')
  async function download() {
    setBusy(true)
    warn('')
    try {
      await downloadAxis(project, { record: v.record.id, confirmed: true }, v.record.digest, true)
    } catch (e) {
      warn((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Overlay
      title={
        <>
          <Archive size={17} />
          项目复算记录
        </>
      }
      size="gi-modal ga-modal"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <div className="gi-error" role="alert">
              {error}
            </div>
          )}
          <small>仅查看原归档，未按当前数据重新核算</small>
          {can('internal') && (
            <button className="primary" disabled={busy} onClick={download}>
              {busy ? '生成工作簿…' : '导出归档底稿'}
            </button>
          )}
        </>
      }
    >
      <header className="gi-title">
        <div>
          <b>{v.record.title}</b>
          <small>
            {v.record.actor} · {v.record.day} · {colLabel(v.view.column)}
          </small>
        </div>
        <strong>
          {v.record.matched} / {v.record.selected} 分项两侧对平
        </strong>
      </header>
      <p className="ga-note">{v.view.plan.note}</p>
      <p className="ga-note">
        报表批次　{v.record.sheet}
        <br />
        明细批次　{v.record.detail}
      </p>
      {v.source && (
        <p className="ga-note">
          核对过 {v.source.source.day}「{v.source.source.title}」，其中 {v.source.same} 项归属一致。
        </p>
      )}
      <p className="ga-note">{description({ ...v.view, scope: v.view.plan })}</p>
      <ResultTable out={v.outcome} />
      {Object.entries(v.outcome.excluded).map(([v, reason]) => (
        <p className="ga-note" key={v}>
          排除 {v} · {reason}
        </p>
      ))}
      <small>归档摘要　{v.record.digest}</small>
    </Overlay>
  )
}

export function linkTo(m?: Comparison) {
  return m ? { previous: m.source.id, previousDigest: m.source.digest } : {}
}

export function SaveFormula({
  project,
  args,
  execute,
  view,
  out,
  match,
}: Common & { view: Inspection; out: Outcome; match?: Comparison }) {
  const [title, name] = useState(() =>
    (view.cell.key[1] + ' · ' + view.cell.key[3] + ' 列 · ' + view.column.left).slice(0, 94),
  )
  const [receipt, finish] = useState<{ record: Edition; existing: boolean }>()
  return (
    <div className="gh-row">
      {receipt ? (
        <>
          <Archive size={16} />
          <b>{receipt.existing ? '已有相同复算记录' : '已存为项目口径'}</b>
          <span>
            {receipt.record.title} · {receipt.record.actor} · {receipt.record.digest.slice(0, 10)}
          </span>
        </>
      ) : (
        <>
          <label>
            口径名称
            <input maxLength={96} value={title} onChange={(e) => name(e.target.value)} />
          </label>
          <button
            className="secondary"
            disabled={!title.trim()}
            onClick={() =>
              execute('重核并保留本次口径', async () =>
                finish(
                  await batchApi<{ record: Edition; existing: boolean }>(project, 'gridAxisSave', {
                    ...args,
                    ...linkTo(match),
                    title,
                    confirmed: true,
                    token: out.token,
                  }),
                ),
              )
            }
          >
            <Archive size={15} />
            存为项目口径
          </button>
          <small>{match ? '参考 ' + match.source.title : '仅保留在本项目'} · 下期核实后可复用</small>
        </>
      )}
    </div>
  )
}

export function Prior({
  project,
  args,
  execute,
  view,
  refill,
  picks,
  used,
  apply,
}: Common & {
  view: Inspection
  refill: (v: Choice[]) => void
  picks: Choice[]
  used?: Comparison
  apply: (m?: Comparison) => void
}) {
  const [page, show] = useState<Entries>(view.history)
  const [q, search] = useState('')
  const [id, choose] = useState(used?.source.id || '')
  const [data, display] = useState<Stored>()
  const [review, check] = useState<Comparison | undefined>(used)
  const selected = page.items.find((r) => r.id === id) || page.items[0]
  const list = (offset: number) =>
    execute('查找项目口径', async () => {
      show(await batchApi<Entries>(project, 'gridAxisList', { ...args, q, offset }))
      choose('')
      check(undefined)
    })
  if (!view.history?.items.length) return null
  const compare = () =>
    execute('核实旧版与本期范围', async () =>
      check(
        await batchApi<Comparison>(project, 'gridAxisRecall', {
          ...args,
          previous: selected.id,
          previousDigest: selected.digest,
        }),
      ),
    )
  const possible = review?.items.filter((c, i) => c.usable && !picks[i].skip && !picks[i].code).length || 0
  function take(m: Comparison) {
    refill(
      picks.map((p, i) =>
        !p.skip && !p.code && m.items[i].usable ? { ...blank(), code: m.items[i].code } : p,
      ),
    )
    apply({ ...m, inherited: picks.flatMap((p, i) => (!p.skip && !p.code && m.items[i].usable ? [i] : [])) })
  }
  return (
    <section className="gh-source">
      <div className="gh-row">
        <History size={16} />
        <b>项目口径</b>
        {used ? (
          <>
            <span>
              {used.source.day} · {used.source.title}
            </span>
            <button
              className="link"
              onClick={() => {
                apply(undefined)
                check(undefined)
                refill(
                  picks.map((p, i) =>
                    used.inherited?.includes(i) && used.items[i].code === p.code ? blank() : p,
                  ),
                )
              }}
            >
              撤销带入
            </button>
          </>
        ) : (
          <>
            <select
              aria-label="选择历史归类"
              value={selected?.id || ''}
              onChange={(e) => {
                choose(e.target.value)
                check(undefined)
              }}
            >
              {!page.items.length && <option value="">无匹配记录</option>}
              {page.items.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.day}　{r.title} · {r.actor} · {r.digest.slice(0, 8)}
                </option>
              ))}
            </select>
            <button className="secondary" disabled={!selected} onClick={compare}>
              比较本期范围
            </button>
          </>
        )}
        {(used || selected) && (
          <button
            className="link"
            onClick={() =>
              execute('读取归档依据', async () =>
                display(
                  await batchApi<Stored>(project, 'gridAxisRecord', {
                    record: (used?.source || selected).id,
                  }),
                ),
              )
            }
          >
            查看原档
          </button>
        )}
      </div>
      {!used && (
        <details>
          <summary>按日期、口径或经办人检索</summary>
          <div className="gh-row">
            <input
              aria-label="查找归档口径"
              type="search"
              value={q}
              onChange={(e) => search(e.target.value)}
            />
            <button className="link" onClick={() => list(0)}>
              检索口径
            </button>
            <button
              aria-label="前一页口径"
              className="icon-btn"
              disabled={!page.offset}
              onClick={() => list(page.offset - 30)}
            >
              <ChevronLeft size={15} />
            </button>
            <button
              aria-label="后一页口径"
              className="icon-btn"
              disabled={!page.more}
              onClick={() => list(page.offset + 30)}
            >
              <ChevronRight size={15} />
            </button>
          </div>
        </details>
      )}
      {review && (
        <>
          <p>上次依据　{review.priorNote}</p>
          {review.changes.length > 0 ? (
            <p className="ga-attn">{review.changes.join('、')} 有变化，请独立核实本期分类。</p>
          ) : (
            <>
              <div className="gh-row">
                {Object.entries(review.counts).map(([s, n]) => (
                  <strong key={s}>
                    {s} {n}
                  </strong>
                ))}
                {review.missing.length > 0 && <span>本期未见 {review.missing.length} 项</span>}
                {!used && (
                  <button className="secondary" disabled={!possible} onClick={() => take(review)}>
                    <BookOpenCheck size={15} />
                    带入 {possible} 个待核候选
                  </button>
                )}
              </div>
              <details>
                <summary>逐条核对变动与原归属</summary>
                <div className="gh-compare">
                  {review.items.map((i) => (
                    <p key={i.value}>
                      {i.value}　{i.state}　{i.reason || i.code + ' ' + i.prior.join(' / ')}
                    </p>
                  ))}
                  {review.missing.map((v) => (
                    <p key={v}>{v}　本期未见</p>
                  ))}
                </div>
              </details>
              <small>仅补空白，不覆盖已选归类。旧排除项、改名项目与新增值须逐项确认。</small>
            </>
          )}
        </>
      )}
      {data && <Original project={project} data={data} close={() => display(undefined)} />}
    </section>
  )
}
