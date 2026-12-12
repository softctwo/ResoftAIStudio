import { useState } from 'react'
import { CheckCircle2, ShieldAlert } from 'lucide-react'
import type { Entry } from './Knowledge'
import { formatTime } from './domain'

export type Body = Pick<Entry, 'title' | 'kind' | 'area' | 'context' | 'solution' | 'acceptance' | 'rules'>
export type Row = {
  origin: string
  revision: number
  entry: Body | null
  eligible?: boolean
  status?: string
  message?: string
  current?: Body
  version?: number
}
type Proof = { digest: string; authenticated: boolean }
export type Plan = Proof & { items: Row[]; token: string; size?: number }
export type Receipt = Proof & {
  id: string
  created: number
  actor: string
  direction: string
  items: { revision: number; title: string; kind: string; state: string; version?: number }[]
}
const headings: Record<keyof Body, string> = {
  title: '标题',
  kind: '类型',
  area: '业务模块',
  context: '适用场景',
  solution: '处理方案',
  acceptance: '验收标准',
  rules: '规则内容',
}

export function Signature({ value }: { value: Proof }) {
  return (
    <div className="lx-seal">
      <div className="qa-line">
        {value.authenticated ? (
          <>
            <CheckCircle2 size={16} />
            <b>组织密钥已校验</b>
          </>
        ) : (
          <>
            <ShieldAlert size={16} />
            <b>仅有内容摘要</b>
          </>
        )}
        <small>
          {value.authenticated
            ? '共享密钥已匹配，仍须核实接收方授权。'
            : '摘要不能证明来源，请从可信渠道核对完整摘要。'}
        </small>
      </div>
      <code>SHA-256　{value.digest}</code>
    </div>
  )
}

export function History({ rows }: { rows: Receipt[] }) {
  const [active, focus] = useState(0)
  const current = rows[active]
  if (!current) return <p className="qa-nothing">本项目暂无离线交换记录</p>
  return (
    <div className="lx-split">
      <nav>
        {rows.map((r, n) => (
          <button className={n === active ? 'active' : ''} onClick={() => focus(n)} key={r.id}>
            <b>
              {r.direction} {r.items.length} 条　·　{r.actor}
            </b>
            <small>
              {formatTime(r.created)}　·　{r.digest.slice(0, 8)}
            </small>
          </button>
        ))}
      </nav>
      <section className="qa-stack">
        <Signature value={current} />
        <div className="qa-scroll">
          <table>
            <thead>
              <tr>
                {['类型', '标题', '来源版', '本地版', '处置'].map((x) => (
                  <th key={x}>{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {current.items.map((r, n) => (
                <tr key={n}>
                  <td>{r.kind}</td>
                  <td>{r.title}</td>
                  <td>V{r.revision}</td>
                  <td>{r.version ? 'V' + r.version : '—'}</td>
                  <td>
                    <span className={'qa-tag ' + (r.state === '待复核' ? 'watch' : '')}>{r.state}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <small>仅列本项目最近 150 次交换。导出记录表示已生成文件，接收结果以对方回执为准。</small>
      </section>
    </div>
  )
}

export function Review({
  plan,
  incoming,
  chosen,
  choose,
}: {
  plan: Plan
  incoming: boolean
  chosen: string[]
  choose: (v: string[]) => void
}) {
  const [index, set] = useState(0)
  const { items } = plan
  const current = items[index]
  const eligible = items.filter((i) => i.eligible)
  const labels = Object.keys(headings) as (keyof Body)[]
  return (
    <>
      <Signature value={plan} />
      <div className="qa-bar">
        <b>
          {incoming ? '待接收知识' : '待导出知识'}　{items.length} 条
        </b>
        {incoming ? (
          <div className="qa-line">
            <span>
              可新增 {items.filter((r) => r.status === '可新增').length}　可更新{' '}
              {items.filter((r) => r.status === '可更新').length}　跳过 {items.length - eligible.length}
            </span>
            {eligible.length > 0 && (
              <button
                className="link"
                onClick={() => choose(chosen.length === eligible.length ? [] : eligible.map((r) => r.origin))}
              >
                {chosen.length === eligible.length ? '清空选择' : '全选可接收项'}
              </button>
            )}
          </div>
        ) : (
          <span>仅包含下列条目、来源版本和匿名条目标识</span>
        )}
      </div>
      <div className="lx-split">
        <nav>
          {items.map((row, n) => (
            <div key={row.origin} className={index === n ? 'active' : ''}>
              {incoming && (
                <input
                  type="checkbox"
                  aria-label={'选择 ' + (row.entry?.title || '受限条目')}
                  disabled={!row.eligible}
                  checked={chosen.includes(row.origin)}
                  onChange={(e) => {
                    set(n)
                    choose(
                      e.target.checked ? [...chosen, row.origin] : chosen.filter((k) => k !== row.origin),
                    )
                  }}
                />
              )}
              <button onClick={() => set(n)}>
                <b>{row.entry?.title || '未通过内容审查'}</b>
                <small>
                  {row.entry?.kind}　V{row.revision}
                  {incoming && (
                    <span className={'qa-tag ' + (row.eligible ? 'ok' : 'watch')}>{row.status}</span>
                  )}
                </small>
              </button>
            </div>
          ))}
        </nav>
        <section>
          {current.message && (
            <div className={current.eligible ? 'qa-note' : 'qa-warn'}>{current.message}</div>
          )}
          {current.entry && (
            <div className={'lx-diff ' + (current.current ? 'both' : '')}>
              {current.current && (
                <header>
                  <b>字段</b>
                  <b>本地 V{current.version}</b>
                  <b>接收 V{current.revision}</b>
                </header>
              )}
              {labels
                .filter((k) => k !== 'rules' || current.entry?.rules || current.current?.rules)
                .map((k) => (
                  <div
                    key={k}
                    className={
                      current.current && current.entry![k] !== current.current[k] ? 'lx-changed' : ''
                    }
                  >
                    <b>{k === 'solution' && current.entry?.kind === '产品需求' ? '研发需求' : headings[k]}</b>
                    {current.current && <p>{current.current[k] || '—'}</p>}
                    <p>{current.entry![k] || '—'}</p>
                  </div>
                ))}
            </div>
          )}
        </section>
      </div>
    </>
  )
}
