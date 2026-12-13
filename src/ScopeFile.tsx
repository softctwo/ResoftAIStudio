import { useState } from 'react'
import { ClipboardList } from 'lucide-react'
import { Spinner } from './common'
import { qa } from './quality'
import './scope-return.css'

type Props = {
  project: string
  actor: string
  payload: object
  token: string
  again: boolean
  busy: boolean
  wait: (v: boolean) => void
  registered: (id: string) => void
}
export default function ScopeFile({ project, actor, payload, token, again, busy, wait, registered }: Props) {
  const [owner, assign] = useState('')
  const [due, schedule] = useState('')
  const [note, write] = useState('')
  const [accepted, confirm] = useState(false)
  const [error, fail] = useState('')
  const ready = accepted && actor.trim() && note.trim().length >= 4 && (again || (owner.trim() && due))
  async function create() {
    if (!ready || busy) return
    wait(true)
    fail('')
    try {
      const out = await qa<{ id: string }>(project, 'scopeFile', {
        ...payload,
        token,
        actor,
        owner,
        due,
        note,
        confirmed: true,
      })
      registered(out.id)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <section className="qr-file">
      <div className="qa-line">
        <ClipboardList size={17} />
        <strong>{again ? '追加到原退回单' : '登记送测退回'}</strong>
        <span>不会启动规则检查</span>
      </div>
      <small>
        {again
          ? '沿用当前责任人和期限，保留各轮现场。'
          : '将本次预检和原材料保存在本项目。相同材料和同一口径指向同一张单。'}
      </small>
      <div className="qr-fields">
        {!again && (
          <>
            <label>
              责任人
              <input
                maxLength={40}
                value={owner}
                onChange={(e) => assign(e.target.value)}
                placeholder="负责核实取数的同事"
              />
            </label>
            <label>
              重送期限
              <input type="date" value={due} onChange={(e) => schedule(e.target.value)} />
            </label>
          </>
        )}
        <label>
          待核事项
          <input
            maxLength={600}
            value={note}
            onChange={(e) => write(e.target.value)}
            placeholder="说明需回查的范围或提取批次，不填客户明细"
          />
        </label>
      </div>
      {error && (
        <div role="alert" className="form-error">
          {error}
        </div>
      )}
      <div className="qa-bar">
        <label className="qa-consent">
          <input type="checkbox" checked={accepted} onChange={(e) => confirm(e.target.checked)} />
          已核对送测约定、退回原因和材料留存授权
        </label>
        <button className="secondary" disabled={busy || !ready} onClick={create}>
          {busy ? <Spinner /> : null}
          {again ? '确认追加退回' : '登记并查看退回单'}
        </button>
      </div>
    </section>
  )
}
