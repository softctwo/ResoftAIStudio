import { useState, useEffect } from 'react'
import { FileDown, ListTree, Plus, Search, Sigma, X } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { amount, keyLabel } from './batch'
import { file, labels, type Call, type Act } from './deltas'
import type { EvidenceRow, Example, Options, Rollup, Used, Meta } from './delta-lookup'

export const readyRollup = ({ aggregate: g, keys, amount, day, currency }: Options) =>
  !g ||
  (g.note.trim().length >= 4 &&
    g.identity.every((k) => k && ![amount, day, currency].includes(k)) &&
    g.identity.some((k) => !keys.includes(k)) &&
    new Set(g.identity).size === g.identity.length &&
    (g.expected === null || (Number.isSafeInteger(g.expected) && g.expected > 0 && g.expected <= 1000000)))
export function RollupSetup({
  config,
  headers,
  change,
}: {
  config: Options
  headers: string[]
  change: (aggregate?: Rollup) => void
}) {
  const g = config.aggregate
  const choices = headers.filter((v) => ![config.amount, config.day, config.currency].includes(v))
  return (
    <section className="dl-agg-setup">
      <div className="dl-row">
        <b>每个业务键</b>
        <div className="dl-filters">
          <button aria-pressed={!g} onClick={() => change(undefined)}>
            匹配一行
          </button>
          <button
            aria-pressed={!!g}
            onClick={() => {
              if (!g) change({ method: 'sum', identity: [''], note: '', expected: null })
            }}
          >
            按流水汇总
          </button>
        </div>
        {!g && <small>重键拦截，适合余额快照</small>}
      </div>
      {g && (
        <>
          <div className="dl-cols">
            {g.identity.map((v, i) => (
              <label key={i}>
                流水标识 {i + 1}
                <span className="dl-id">
                  <select
                    aria-label={'流水标识 ' + (i + 1)}
                    value={v}
                    onChange={(e) =>
                      change({ ...g, identity: g.identity.map((s, k) => (k === i ? e.target.value : s)) })
                    }
                  >
                    <option value="">请选择唯一流水号或组合列</option>
                    {choices.map((k) => (
                      <option value={k} disabled={v !== k && g.identity.includes(k)} key={k}>
                        {k}
                      </option>
                    ))}
                  </select>
                  {g.identity.length > 1 && (
                    <button
                      className="link"
                      aria-label={'移除流水标识 ' + (i + 1)}
                      onClick={() => change({ ...g, identity: g.identity.filter((_, k) => i !== k) })}
                    >
                      <X size={15} />
                    </button>
                  )}
                </span>
              </label>
            ))}
            <label>
              全表数据行数（选填）
              <input
                type="number"
                aria-label="全表数据行数"
                min="1"
                max="1000000"
                step="1"
                placeholder="含未选键和其他日期"
                value={g.expected ?? ''}
                onChange={(e) =>
                  change({ ...g, expected: e.target.value === '' ? null : Number(e.target.value) })
                }
              />
            </label>
            {g.identity.length < 4 && (
              <button className="link" onClick={() => change({ ...g, identity: [...g.identity, ''] })}>
                <Plus size={14} />
                添加组合列
              </button>
            )}
          </div>
          <label>
            汇总依据
            <input
              aria-label="汇总依据"
              placeholder="明确每笔入账范围、正负方向和冲销处理"
              maxLength={180}
              value={g.note}
              onChange={(e) => change({ ...g, note: e.target.value })}
            />
          </label>
          <small>
            只汇总可以相加的发生额。流水标识在所取日期范围内须全表唯一，含未选业务键。分机构编号可加选机构列。单笔金额或币种异常会拦截该组。
          </small>
        </>
      )}
    </section>
  )
}

export function RuleInfo({ plan }: { plan: Meta }) {
  const g = plan.config.aggregate
  if (!g) return null
  const s = plan.stats
  return (
    <div className="dl-rule-info">
      <b>
        <Sigma size={15} />
        按流水汇总
      </b>
      <span>
        查重列　{g.identity.join(' / ')}　·　全表重复 {s.duplicates} 笔　·　无效标识 {s.badIds} 笔
      </span>
      <small>
        {g.note}
        {g.expected && '　·　全表 ' + g.expected + ' 笔已核对'}
        　·　重复和无效按取数范围统计，未选键涉及的异常也会计入
      </small>
    </div>
  )
}

export function Examples({ row: r }: { row: EvidenceRow }) {
  if (!r.examples)
    return (
      <>
        {r.lines.join('、') || '—'}
        {r.hits > 6 && ' 等 ' + r.hits + ' 行'}
      </>
    )
  return (
    <details className="dl-examples">
      <summary>
        {r.hits.toLocaleString('zh-CN')} 笔 · 第 {r.lines[0]}
        {r.hits > 1 ? ' 至 ' + r.last : ''} 行
      </summary>
      <div>
        正向 {amount(r.positive!)} 元<br />
        负向 {amount(r.negative!)} 元<br />
        零值 {r.zeros} 笔
      </div>
      {r.examples.map((e) => (
        <small key={e.line}>
          第 {e.line} 行 · {keyLabel(e.ids)} · {amount(e.value)} 元
        </small>
      ))}
      {r.hits > 3 && <small>仅显示首两笔和末笔，保存后可查全部</small>}
      <small>摘要　{r.fingerprint?.slice(0, 12)}</small>
    </details>
  )
}
export function Net({ row: r }: { row: EvidenceRow }) {
  return (
    <>
      {amount(r.value ?? null)}
      {r.gross && <small>绝对额 {amount(r.gross)}</small>}
      {r.offset && r.offset !== '0' && <small className="dl-offset">抵消 {amount(r.offset)}</small>}
    </>
  )
}

export type ArchiveAccess = {
  project: string
  call: Call
  act: Act
  id: string
  proof: string
  revision: number
  internal: boolean
}
type Result = {
  page: number
  total: number
  size: number
  items: (Example & { currency: string; day: string; key: string[] })[]
}

export function Trail({
  access,
  plan,
  business,
}: {
  access: ArchiveAccess
  plan: Used
  business: Map<string, string>
}) {
  const [ref, select] = useState('')
  const { id, proof, revision, project, act } = access
  const args = { id, proof, revision, kind: plan.config.kind }
  return (
    <>
      <button className="link" onClick={() => select(plan.rows[0].ref)}>
        <ListTree size={15} />
        核对流水
      </button>
      {access.internal && (
        <button className="link" onClick={() => act(() => file(project, 'proofTrail', args))}>
          <FileDown size={15} />
          流水明细包
        </button>
      )}
      {ref && <Trace refId={ref} select={select} {...{ access, business, plan }} close={() => select('')} />}
    </>
  )
}

function Trace({
  refId,
  select,
  business,
  access,
  plan,
  close,
}: {
  refId: string
  select: (r: string) => void
  business: Map<string, string>
  access: ArchiveAccess
  plan: Used
  close: () => void
}) {
  const [text, find] = useState('')
  const [search, set] = useState({ query: '', page: 1 })
  const [v, show] = useState<Result>()
  const [error, fail] = useState('')
  const row = plan.rows.find((r) => r.ref === refId)!
  const { id, revision, proof, call } = access
  const cfg = plan.config
  useEffect(() => {
    let alive = true
    show(undefined)
    fail('')
    void call<Result>('proofLines', { id, revision, proof, kind: cfg.kind, ref: refId, ...search })
      .then((v) => {
        if (alive) show(v)
      })
      .catch((e) => {
        if (alive) fail(e.message)
      })
    return () => {
      alive = false
    }
  }, [id, revision, proof, refId, cfg.kind, search, call])
  const pages = Math.ceil((v?.total || 0) / (v?.size || 100))
  return (
    <Overlay
      size="dl-pop"
      title={
        <>
          <ListTree size={16} />
          核对流水 · 调查 R{revision}
        </>
      }
      onClose={close}
      footer={
        <>
          <span>
            {v
              ? '筛选后 ' +
                v.total.toLocaleString('zh-CN') +
                ' 笔 · ' +
                v.page +
                ' / ' +
                Math.max(1, pages) +
                ' 页'
              : error
                ? '读取失败'
                : '读取原始流水中'}
          </span>
          <div className="dl-gap" />
          <button
            className="secondary"
            disabled={!v || v.page < 2}
            onClick={() => set({ ...search, page: search.page - 1 })}
          >
            上一页
          </button>
          <button
            className="secondary"
            disabled={!v || v.page >= pages}
            onClick={() => set({ ...search, page: search.page + 1 })}
          >
            下一页
          </button>
          <button className="primary" onClick={close}>
            关闭
          </button>
        </>
      }
    >
      <div className="dl-body">
        <div className="dl-row dl-intro">
          <b>
            {labels[cfg.kind]} · {plan.name}
          </b>
          <span>
            {cfg.reportDay} · {plan.sha.slice(0, 12)}
          </span>
        </div>
        <div className="dl-cols">
          <label>
            业务键
            <select
              aria-label="本版核查业务键"
              value={refId}
              onChange={(e) => {
                select(e.target.value)
                find('')
                set({ page: 1, query: '' })
              }}
            >
              {plan.rows.map((r) => (
                <option value={r.ref} key={r.ref}>
                  {business.get(r.ref)} · {r.hits} 笔
                </option>
              ))}
            </select>
          </label>
          <label>
            流水标识或行号
            <input
              maxLength={128}
              placeholder="输入关键字"
              value={text}
              onChange={(e) => find(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') set({ page: 1, query: text.trim() })
              }}
            />
          </label>
          <div className="dl-row">
            <button className="secondary" onClick={() => set({ page: 1, query: text.trim() })}>
              <Search size={14} />
              检索流水
            </button>
            <button
              className="link"
              onClick={() => {
                find('')
                set({ page: 1, query: '' })
              }}
            >
              重置
            </button>
          </div>
        </div>
        <div className="dl-values">
          {['整组净额', '正向发生', '负向发生', '抵消金额'].map((s, i) => (
            <div key={s}>
              <small>
                {s} · {row.currency} 元
              </small>
              <b>{amount([row.value, row.positive, row.negative, row.offset][i]!)}</b>
            </div>
          ))}
        </div>
        <small>
          整组 {row.hits} 笔，含零值 {row.zeros} 笔。检索只筛选下方明细，整组金额保持不变。
        </small>
        {error ? (
          <p className="dl-risk" role="alert">
            {error}
          </p>
        ) : !v ? (
          <Spinner />
        ) : v.items.length ? (
          <div className="mt-scroll dl-table">
            <table className="mt-table">
              <thead>
                <tr>
                  {[
                    '原行号',
                    '流水标识 · ' + cfg.aggregate!.identity.join(' / '),
                    '日期',
                    '币种',
                    '原值 · ' + cfg.unit,
                    '折合元值',
                  ].map((v) => (
                    <th key={v}>{v}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {v.items.map((e) => (
                  <tr key={e.line}>
                    <td>{e.line}</td>
                    <td>{keyLabel(e.ids)}</td>
                    <td>{e.day}</td>
                    <td>{e.currency}</td>
                    <td>{e.raw}</td>
                    <td>{amount(e.value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p>在本组已引用的流水中没有找到相符项</p>
        )}
        <small>本组 SHA-256　{row.fingerprint}</small>
      </div>
    </Overlay>
  )
}
