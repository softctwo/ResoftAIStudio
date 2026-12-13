import { useState } from 'react'
import { FileDown, ArrowLeft, ListPlus, ChevronRight, ClipboardCheck } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { type Call } from './meeting'
import { workbook, display, type Trial } from './trial'
import './trial-supplement.css'

type Item = { number: number; subject: string; title: string; state: string }
type Input = {
  project: string
  call: Call
  args: object
  trial: Trial
  check: { items: Item[]; token: string; page: number; target: string }
  disabled: boolean
}
type Field = {
  name: string
  label: string
  before: string | null
  after: string | null
  position: string
  key: boolean
  trigger: boolean
}
type Source = { index: number; basedOn: string; table: string; id: string; changes: Field[] }
type Spot = {
  number: number
  subject: string
  title: string
  id: string
  sections: Source[]
  kind: string
  action: string
}
type Plan = {
  table: string
  base: number
  token: string
  free: number
  numbers: number[]
  rows: Spot[]
  skipped: { number: number; subject: string; title: string; action: string; reason: string }[]
}

export default function TrialSupplement(props: Input) {
  const [open, show] = useState(false)
  const { can } = useAccess()
  if (!can('analysis')) return null
  return (
    <>
      <button className="secondary" disabled={props.disabled} onClick={() => show(true)}>
        <ListPlus size={16} />
        准备补测样例
      </button>
      {open && <Prepare {...props} close={() => show(false)} />}
    </>
  )
}

function Prepare({ check, call, project, args, trial, close }: Input & { close: () => void }) {
  const gaps = check.items.filter((v) => v.state === '未检出')
  const slots = 20 - trial.data.cases.length
  const max = Math.min(slots, 6)
  const [wanted, select] = useState(() => gaps.slice(0, max).map((g) => g.number))
  const [plan, review] = useState<Plan>()
  const [loading, wait] = useState('')
  const [error, fail] = useState('')
  const [saved, done] = useState(false)
  const { can } = useAccess()
  const request = {
    ...args,
    probeToken: check.token,
    numbers: wanted,
    target: check.target,
    page: check.page,
  }
  const change = (n: number) => {
    select((prev) => (prev.includes(n) ? prev.filter((j) => j !== n) : [...prev, n]))
    done(false)
    fail('')
    review(undefined)
  }
  async function run(file: boolean) {
    if (loading || !wanted.length) return
    fail('')
    wait(file ? '正在复核并导出' : '逐项试算并核实原记录')
    try {
      if (file && plan) {
        await workbook(
          project,
          'trialSupplementFile',
          { ...request, token: plan.token },
          '业务补测-' + trial.schema.target.table + '-第' + trial.header.number + '轮',
        )
        done(true)
      } else {
        review(await call<Plan>('trialSupplement', request))
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  return (
    <Overlay
      title={
        <>
          <ListPlus size={18} />
          追加补测样例 · 第 {trial.header.number} 轮
        </>
      }
      size="tv-window tx-window"
      onClose={() => {
        if (!loading) close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="ts-error">
              {error}
            </div>
          )}
          {loading ? (
            <>
              <Spinner />
              {loading}
            </>
          ) : (
            <small>仅供本项目使用。新增样例由业务独立判断，整份工作簿需重新确认。</small>
          )}
          <span className="ts-space" />
          <button className="secondary" disabled={!!loading} onClick={close}>
            <ArrowLeft size={14} />
            返回检出检查
          </button>
          {can('internal') && (
            <button className="primary" disabled={!!loading || !plan?.rows.length} onClick={() => run(true)}>
              <FileDown size={15} />
              下载补测工作簿
            </button>
          )}
        </>
      }
    >
      <div className="ts-content tx-content">
        <div className="ts-title">
          <b>{trial.schema.title}</b>
          <small>
            {trial.data.date} · 原 {trial.data.cases.length} 笔
          </small>
          <span className="ts-space" />
          <small>保留已有输入和预期，只追加独立记录</small>
        </div>
        {saved && (
          <div className="tx-ready" role="status">
            业务填好新增预期、确认人和依据后，返回验算底稿，选择「新一轮验算」导入这份工作簿。
          </div>
        )}
        {!slots && (
          <div role="status" className="ts-warning">
            当前样例已满 20 笔。请另行组织下一批数据，保留原底稿作对照。
          </div>
        )}
        <div className="tx-layout">
          <section>
            <div className="ts-title">
              <b>未检出项</b>
              <span className="ts-space" />
              <small>
                已选 {wanted.length} / {max}
              </small>
            </div>
            <div className="tx-pick">
              {gaps.map((g) => (
                <label key={g.number}>
                  <input
                    type="checkbox"
                    disabled={!!loading || (!wanted.includes(g.number) && wanted.length >= max)}
                    checked={wanted.includes(g.number)}
                    onChange={() => change(g.number)}
                  />
                  <span>
                    {g.subject}
                    <b>{g.title}</b>
                  </span>
                </label>
              ))}
            </div>
            <button
              className="secondary"
              disabled={!!loading || !wanted.length || !!plan}
              onClick={() => run(false)}
            >
              匹配补测输入
              <ChevronRight size={15} />
            </button>
          </section>
          {!plan ? (
            <div className="ts-empty">
              <ClipboardCheck size={20} />
              <div>
                <b>把新样例加到原文件中</b>
                <p>
                  从已纳入的主记录中挑选参考行，调整触发字段和必要的业务键，检查改动能否区分两个方案。每次最多补
                  6 笔。
                </p>
              </div>
              <small>
                需要补测关联字段时，一并追加隔离的关联行。无法区分或会影响原样例结果时，保留人工核实。请在导出前确认原样例已经脱敏。
              </small>
            </div>
          ) : (
            <div className="tx-preview">
              <div className="ts-title ts-metrics">
                <b>可追加 {plan.rows.length} 笔</b>
                <small>
                  保留 {plan.base} 笔　·　剩余 {plan.free} 个空位
                </small>
              </div>
              {plan.rows.map((row) => (
                <Review key={row.id} row={row} />
              ))}
              {plan.skipped.map((g) => (
                <div key={g.number} className="ts-warning">
                  <b>
                    {g.subject} · {g.title}
                  </b>
                  <p>{g.reason}</p>
                  {g.action}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </Overlay>
  )
}

function Review({ row: v }: { row: Spot }) {
  return (
    <section className="ts-review tx-review">
      <div className="ts-title">
        <b>
          {v.id} · {v.subject}
        </b>
        <small>{v.title}</small>
        <span className="ts-space" />
        <em>可区分{v.kind}</em>
      </div>
      {v.sections.map((s) => (
        <div key={s.index} className="tx-source">
          <small>
            {s.index ? '关联输入' + s.index : '主表'} {s.table} · 仅列出与 {s.basedOn} 不同的输入
          </small>
          <div className="tx-table">
            <table>
              <thead>
                <tr>
                  <th>位置</th>
                  <th>字段</th>
                  <th>参考 {s.basedOn}</th>
                  <th>新增 {s.id}</th>
                  <th>用途</th>
                </tr>
              </thead>
              <tbody>
                {s.changes.map((c) => (
                  <tr key={c.name} data-trigger={c.trigger}>
                    <td>{c.position}</td>
                    <td>
                      {c.name}
                      <small>{c.label}</small>
                    </td>
                    <td>{display(c.before)}</td>
                    <td>{display(c.after)}</td>
                    <td>{c.trigger ? '触发差别' : c.key ? '区分主键' : '配套调整'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
      <p>{v.action}</p>
    </section>
  )
}
