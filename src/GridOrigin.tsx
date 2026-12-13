import { useState } from 'react'
import { LocateFixed, ShieldCheck } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { amount, batchApi, label, sides, type ResultRow, type Side } from './batch'
type CellView = {
  name: string
  sha: string
  sheet: string
  addr: string
  label: string
  unit: string
  raw: string
  amount: string | null
  cols: string[]
  rows: { n: number; values: string[] }[]
}
type Pair = Record<Side, CellView | null>
export default function GridOrigin({ row, project, id }: { row: ResultRow; project: string; id: string }) {
  const access = useAccess()
  const [view, show] = useState<Pair>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  async function open() {
    wait(true)
    fail('')
    try {
      show(await batchApi<Pair>(project, 'gridTrace', { id, k: row.k }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <>
      <div className="bc-grid-point">
        {sides.map((s) => (
          <div key={s}>
            <b>
              {label(s)} {row[s === 'left' ? 'leftAddr' : 'rightAddr'] || '缺失'}
            </b>
            <span>{row[s === 'left' ? 'leftTitle' : 'rightTitle'] || '—'}</span>
          </div>
        ))}
        {access.can('batch') && (
          <button className="link" disabled={busy} onClick={open}>
            {busy ? <Spinner /> : <LocateFixed size={14} />}查看原格
          </button>
        )}
        {error && (
          <small role="alert" className="bw-error">
            {error}
          </small>
        )}
      </div>
      {view && (
        <Overlay title="原格核验" onClose={() => show(undefined)} size="bc-origin">
          <div className="bw">
            <div className="bc-origin-title">
              <span>{row.key.join(' / ')}</span>
              <b>差额 {amount(row.delta)} 元</b>
            </div>
            <div className="bc-origin-sides">
              {sides.map((s) => {
                const v = view[s]
                if (!v)
                  return (
                    <section key={s}>
                      <h3>{label(s)}缺少该指标</h3>
                    </section>
                  )
                return (
                  <section key={s}>
                    <h3>
                      {label(s)} · {v.sheet}!{v.addr}
                    </h3>
                    <small>
                      {v.name}　{v.label}
                    </small>
                    <div className="bc-origin-scroll">
                      <table>
                        <thead>
                          <tr>
                            <th></th>
                            {v.cols.map((c) => (
                              <th key={c}>{c}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {v.rows.map((r) => (
                            <tr key={r.n}>
                              <th>{r.n}</th>
                              {r.values.map((z, i) => (
                                <td
                                  key={i}
                                  title={v.cols[i] + r.n + '  ' + z}
                                  className={v.cols[i] + r.n === v.addr ? 'hit' : ''}
                                >
                                  {z || '∅'}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <div className="bc-origin-title">
                      <span>
                        原值 {v.raw || '空白'} {v.unit}
                      </span>
                      <b>{v.amount === null ? '金额无效' : amount(v.amount) + ' 元'}</b>
                    </div>
                    <small title={v.sha}>
                      <ShieldCheck size={14} />
                      已核对来源、地址与原值 · SHA-256　{v.sha.slice(0, 16)}…
                    </small>
                  </section>
                )
              })}
            </div>
            <p>按原表行号与列标显示选定单元格、临近值及编码位置。省略中间行列和原格式，∅ 表示空白。</p>
          </div>
        </Overlay>
      )}
    </>
  )
}
