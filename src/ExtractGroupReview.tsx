import { useState } from 'react'
import { ArrowLeft, Database, Play } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { pairsLabel } from './MappingJoin'
import { extract, type Problem, type PlanSource, type Scene, type Design, type Binding } from './extract'
import './extract-groups.css'

export type SharedSource = PlanSource & {
  system: string
  refs: { scene: string; role: string; join: string[]; size: number }[]
}
export type SharedPlan = Pick<Design, 'metadata' | 'metaTag' | 'version' | 'digest'> & {
  sources: SharedSource[]
  scenes: (Scene & { where: string; sources: string[] })[]
  warnings: number
  issues: (Problem & { scene: string })[]
  scope: string
  date: string
  total: number
  references: number
}
export type Check = {
  scope: string
  token: string
  reused: string[][]
  bindings: (Binding & { demo: boolean; renamed: string[] })[]
}

export const basis = (p: SharedPlan) => ({
  version: p.version,
  date: p.date,
  digest: p.digest,
  metaTag: p.metaTag,
  scenes: p.scenes.map((s) => s.id),
  scope: p.scope,
})

export function GroupInput({ plan, index }: { plan: SharedPlan; index: number }) {
  const src = plan.sources[index]
  return (
    <div className="eg-input">
      <b>
        {src.system || '来源系统待核'} · {src.table}
      </b>
      <span>本表只需绑定一次。{src.fields.length} 列含筛选和关联所需字段。</span>
      <details>
        <summary>查看 {src.refs.length} 个使用场景和范围</summary>
        {src.refs.map((r) => (
          <div key={r.scene}>
            {r.scene} · {r.role} · {r.size} 列　
            {plan.scenes.find((s) => s.id === r.scene)?.where || '全部主表记录'}{' '}
            {r.join.length > 0 && ' · 关联 ' + pairsLabel(r.join)}
          </div>
        ))}
      </details>
    </div>
  )
}

type Props = {
  project: string
  actor: string
  plan: SharedPlan
  check: Check
  close: () => void
  started: (id: string) => void
}
export default function ExtractGroupReview({ project, actor, plan, check, close, started }: Props) {
  const [note, record] = useState('')
  const [ack, sign] = useState(false)
  const [share, consent] = useState(false)
  const [busy, lock] = useState(false)
  const [error, fail] = useState('')
  const sources = new Map(plan.sources.map((x) => [x.key, x]))
  const repeated = new Set(check.reused.flat())
  const sample = new Set(check.bindings.filter((x) => x.demo).map((x) => x.key))
  async function start() {
    if (busy) return
    lock(true)
    fail('')
    try {
      const result = await extract<{ id: string }>(project, 'groupStart', {
        ...basis(plan),
        actor,
        note: note.trim(),
        bindings: check.bindings,
        confirmed: ack,
        acceptShared: share,
        token: check.token,
      })
      started(result.id)
    } catch (e) {
      fail((e as Error).message)
      lock(false)
    }
  }
  return (
    <Overlay
      title="核实整组联调范围"
      size="results eg-box"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <span role="alert" className="eg-warn">
              {error}
            </span>
          )}
          <button className="secondary" disabled={busy} onClick={close}>
            <ArrowLeft size={15} />
            返回绑定
          </button>
          <button
            className="primary"
            disabled={busy || !ack || !note.trim() || (!share && !!repeated.size)}
            onClick={start}
          >
            {busy ? <Spinner /> : <Play size={15} />}按序执行 {plan.scenes.length} 场
          </button>
        </>
      }
    >
      <div className="eg-review">
        <div className="eg-note">
          <Database size={19} />
          <div>
            <b>
              V{plan.version} · {plan.date} · {actor}
            </b>
            <p>
              {plan.references} 次源表引用合并为 {plan.sources.length}{' '}
              次材料绑定。表头与首行可读，执行时再校验全量数据。各场单独保留证据、登记异常和复测。
            </p>
          </div>
        </div>
        <h3>输入材料</h3>
        <div className="eg-scroll">
          {check.bindings.map((b) => {
            const s = sources.get(b.key)!
            return (
              <details className="eg-binding" key={b.key}>
                <summary>
                  <b>
                    {s.system || '系统待核'} · {s.table}
                  </b>{' '}
                  ← {b.name} {b.source.sheet && ' / ' + b.source.sheet}
                  　表头第 {b.source.header} 行 · {s.fields.length} 列 · {b.renamed.length} 列改名 ·{' '}
                  {s.refs.length} 场{b.demo && <i>合成材料</i>}
                  {repeated.has(b.key) && <i>跨表共用</i>}
                </summary>
                <small>SHA-256　{b.sha}</small>
                <div className="eg-alias">
                  {s.fields.map((f) => (
                    <span key={f}>
                      {f} ← {b.columns[f]}
                    </span>
                  ))}
                </div>
              </details>
            )
          })}
        </div>
        <h3>按场景核实筛选与关联</h3>
        <div className="eg-scroll">
          <table>
            <thead>
              <tr>
                <th>目标表与场景</th>
                <th>物理来源</th>
                <th>编译后的取数范围</th>
                <th>提示</th>
              </tr>
            </thead>
            <tbody>
              {plan.scenes.map((s) => (
                <tr key={s.id}>
                  <td>
                    <b>
                      {s.id} · {s.name}
                    </b>
                    <small>
                      {s.target} · {s.total} 字段
                    </small>
                  </td>
                  <td>
                    {s.sources.map((k) => {
                      const src = sources.get(k)!
                      const r = src.refs.find((x) => x.scene === s.id)!
                      return (
                        <div key={k}>
                          {r.role} · {src.table}
                          {!!r.join.length && <small>{pairsLabel(r.join)}</small>}
                        </div>
                      )
                    })}
                  </td>
                  <td>
                    <code>{s.where || '全部主表记录'}</code>
                  </td>
                  <td>
                    {s.sources.some((k) => sample.has(k)) && <i>演练</i>}
                    {s.warnings ? (
                      <details>
                        <summary>{s.warnings} 项提示</summary>
                        {plan.issues
                          .filter((i) => i.scene === s.id)
                          .map((i, n) => (
                            <small key={n}>
                              {i.sheet} · 第 {i.rowNo} 行 · {i.message} {i.suggestion}
                            </small>
                          ))}
                      </details>
                    ) : (
                      '—'
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <label className="eg-field">
          取数依据
          <input
            maxLength={240}
            value={note}
            disabled={busy}
            onChange={(e) => {
              record(e.target.value)
              sign(false)
            }}
            placeholder="材料交接单、筛选范围、日期和核对说明"
          />
        </label>
        {!!repeated.size && (
          <label className="eg-ack eg-warn">
            <input
              type="checkbox"
              disabled={busy}
              checked={share}
              onChange={(e) => consent(e.target.checked)}
            />
            已核实 {repeated.size} 张不同来源表跨表共用相同材料的依据。
          </label>
        )}
        <label className="eg-ack">
          <input type="checkbox" checked={ack} onChange={(e) => sign(e.target.checked)} disabled={busy} />
          已核实材料授权、字段绑定、报送日及逐场取数范围，同意在项目内保存联调证据。
        </label>
      </div>
    </Overlay>
  )
}
