import { useState, useEffect } from 'react'
import { ArrowRight, CopyCheck, FileCheck2 } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { type Doc, type Draft, trace } from './trace'

type Plan = {
  id: string
  number: string
  original: string
  text: string
  revision: number
  plan: Pick<Draft, 'title' | 'category' | 'priority' | 'owner' | 'action' | 'criteria'>
}
type Suggestion = {
  token: string
  total: number
  unmatched: number
  ambiguous: number
  handled: number
  noPlan: number
  items: Plan[]
}
type Props = {
  project: string
  actor: string
  doc: Doc
  options: Doc[]
  close: () => void
  done: (msg: string) => void
}
export function ReusePlans({ project, actor, doc, options, close, done }: Props) {
  const rights = useAccess()
  const [from, select] = useState(options[0].id)
  const [result, set] = useState<{ from: string; data: Suggestion }>()
  const [ids, mark] = useState<string[]>([])
  const [ok, ack] = useState(false)
  const [busy, wait] = useState(false)
  const [person, name] = useState(actor)
  const [error, fail] = useState('')
  const info = result?.from === from ? result.data : undefined
  useEffect(() => {
    let live = true
    fail('')
    mark([])
    ack(false)
    trace<Suggestion>(project, 'suggest', { from, asset: doc.id })
      .then((data) => {
        if (live) set({ from, data })
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, doc.id, from])
  const choose = (next: string[]) => {
    mark(next)
    ack(false)
  }
  async function save() {
    if (!info) return
    wait(true)
    fail('')
    try {
      const r = await trace<{ count: number }>(project, 'reuse', {
        from,
        asset: doc.id,
        ids,
        token: info.token,
        actor: person,
        confirmed: ok,
      })
      done('已带入 ' + r.count + ' 项方案。请重新核对适用范围、计划日期和验收依据。')
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      size="wide tr-dialog"
      title="沿用实施方案"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={busy || !person.trim() || !info || !ok || !ids.length}
            onClick={save}
          >
            {busy ? <Spinner /> : <CopyCheck size={15} />}沿用所选 {ids.length} 项
          </button>
        </>
      }
    >
      <div className="tr tr-action">
        <label>
          参考发文
          <select aria-label="参考发文" disabled={busy} value={from} onChange={(e) => select(e.target.value)}>
            {options.map((d) => (
              <option key={d.id} value={d.id}>
                V{d.version} · {d.title}
              </option>
            ))}
          </select>
        </label>
        <div className="tr-note">
          <FileCheck2 size={16} />
          当前发文 V{doc.version}　{doc.title}
        </div>
        <small>
          请核对两份发文的制度、适用范围和上下文。只列出原文片段和条号完全一致且两边均唯一的可用方案。仅带入标题、类型、优先级、责任人、实施动作和验收标准。
        </small>
        {error && (
          <div className="tr-error" role="alert">
            {error}
          </div>
        )}
        {info ? (
          <>
            <strong>
              新发文共 {info.total} 项　·　可沿用 {info.items.length}　·　未匹配 {info.unmatched}　·　重复{' '}
              {info.ambiguous}　·　已处理 {info.handled}　·　无可用方案 {info.noPlan}
            </strong>
            {!!info.items.length && (
              <>
                <label className="tr-warn">
                  <input
                    checked={ids.length === info.items.length}
                    type="checkbox"
                    disabled={busy}
                    onChange={(e) => choose(e.target.checked ? info.items.map((r) => r.id) : [])}
                  />
                  全选可用方案
                </label>
                <div className="tr-plan-choices">
                  {info.items.map((r) => (
                    <div key={r.id}>
                      <label className="tr-warn">
                        <input
                          type="checkbox"
                          disabled={busy}
                          checked={ids.includes(r.id)}
                          onChange={(e) =>
                            choose(e.target.checked ? [...ids, r.id] : ids.filter((k) => k !== r.id))
                          }
                        />
                        <b>
                          {r.original} <ArrowRight size={12} /> {r.number}
                        </b>{' '}
                        {r.text}
                      </label>
                      <small>
                        {r.plan.title} · {r.plan.category} · {r.plan.priority}优先级 ·{' '}
                        {r.plan.owner || '待分派'} · 方案 V{r.revision}
                      </small>
                      <p>实施动作　{r.plan.action || '待填写'}</p>
                      <p>验收标准　{r.plan.criteria || '待填写'}</p>
                    </div>
                  ))}
                </div>
                <label className="tr-warn">
                  <input
                    type="checkbox"
                    disabled={busy || !ids.length}
                    checked={ok}
                    onChange={(e) => ack(e.target.checked)}
                  />
                  已确认适用范围。日期、取数、凭证、问题、签字和旧结论均不沿用。
                </label>
                <label>
                  经办人
                  <input
                    value={person}
                    disabled={busy || rights.team}
                    maxLength={40}
                    onChange={(e) => name(e.target.value)}
                  />
                </label>
              </>
            )}
          </>
        ) : (
          !error && <Spinner />
        )}
      </div>
    </Overlay>
  )
}
