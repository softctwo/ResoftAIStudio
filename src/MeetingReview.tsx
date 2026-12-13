import { useState } from 'react'
import {
  ArrowRight,
  BookOpenCheck,
  ClipboardList,
  MessagesSquare,
  Search,
  Sparkles,
  UserRound,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { type Call, type Choice, type Plan, type Session, payload, points } from './meeting'
import './meeting-review.css'

type Item = {
  id: string
  group: string
  topic: string
  role: string
  flags: string[]
  topics: string[]
  pairs: number[][]
  refs: number[]
  proposal?: Partial<Choice>
  question: string
  sample: string
  writable: boolean
}
type Summary = {
  entries: Item[]
  groups: Record<string, number>
  pairs: number
  answered: number
  changed: number
}
type Advice = { model: string; picks: Record<string, { topic: string; owner: string; question: string }> }
type Props = {
  s: Session
  call: Call
  model: boolean
  update: (v: Partial<Plan>) => void
  open: (k: string, id?: string) => void
}
const lanes = ['全部', '补访有答', '待追问', '有风险', '待核实', '已核实']
const level = (name: string) => lanes.indexOf(name)

export function MeetingReview({ s, call, update, open, model }: Props) {
  const [summary, show] = useState<Summary>()
  const [visible, toggle] = useState(false)
  const [group, filter] = useState('全部')
  const [keyword, search] = useState('')
  const [current, focus] = useState('')
  const [error, warn] = useState('')
  const [working, busy] = useState(false)
  const [advice, tell] = useState<Advice>()
  const [selected, mark] = useState<string[]>([])
  const [page, move] = useState(0)
  const a = s.analysis
  const targets = new Map(a.fields.map((f) => [f.id, f]))
  const sources = new Map(a.columns.map((c) => [c.field, c]))
  const sorted = [...(summary?.entries || [])].sort((x, y) => level(x.group) - level(y.group))
  const list = sorted.filter((e) => {
    const f = targets.get(e.id)!
    return (
      (group === '全部' || (group === '按问答定位' && e.pairs.length > 0) || e.group === group) &&
      [f.name, f.field, e.group, e.topic, e.role, ...e.flags, ...f.suggestion.choices]
        .join(' ')
        .toLowerCase()
        .includes(keyword.trim().toLowerCase())
    )
  })
  const end = Math.max(0, Math.ceil(list.length / 10) - 1)
  const rows = list.slice(page * 10, page * 10 + 10)
  const fields = rows.filter((e) => !['已核实', '补访有答'].includes(e.group)).map((e) => e.id)
  const active = rows.find((e) => e.id === current) || rows[0]
  const chosen = active && targets.get(active.id)
  const pick = chosen && s.plan.picks[chosen.position]
  const prediction = active && advice?.picks[active.id]
  const nChanges = sorted.filter((e) => e.proposal && selected.includes(e.id)).length
  const nQuestions = sorted.filter((e) => e.writable && selected.includes(e.id)).length
  async function start() {
    busy(true)
    toggle(true)
    show(undefined)
    filter('全部')
    focus('')
    move(0)
    mark([])
    warn('')
    tell(undefined)
    search('')
    try {
      show(await call<Summary>('fieldReview', payload(s)))
    } catch (e) {
      warn((e as Error).message)
    } finally {
      busy(false)
    }
  }
  async function ask() {
    busy(true)
    warn('')
    try {
      const data = await call<Advice>('fieldAdvice', { ...payload(s), fields })
      tell({ model: data.model, picks: { ...advice?.picks, ...data.picks } })
    } catch (e) {
      warn((e as Error).message)
    } finally {
      busy(false)
    }
  }
  function apply() {
    const records = new Map(sorted.filter((e) => selected.includes(e.id)).map((e) => [e.id, e]))
    const picks = s.plan.picks.map((d) => {
      const e = records.get(d.id)
      if (!e) return d
      return e.proposal
        ? { ...d, ...e.proposal, ack: false }
        : e.writable
          ? { ...d, note: e.question, ack: false }
          : d
    })
    update({ picks })
    toggle(false)
  }
  function choose(id: string, add: boolean) {
    focus(id)
    mark(add ? [...selected, id] : selected.filter((k) => k !== id))
  }
  const pending = sorted.filter((e) => e.writable || e.proposal)
  const countPairs = a.fields.reduce(
    (total, f) => total + f.suggestion.quotes.filter((v) => v.prompt).length,
    0,
  )
  return (
    <>
      <button className="mr-start" onClick={start} disabled={working}>
        <BookOpenCheck size={20} />
        <span>
          <b>核对取数依据</b>
          <small>{countPairs ? '已关联 ' + countPairs + ' 组问答 · ' : ''}分派追问、比对前后答复</small>
        </span>
        <ArrowRight size={16} />
      </button>
      {visible && (
        <Overlay
          title="取数依据核对"
          size="mr-pop"
          onClose={() => toggle(false)}
          footer={
            <>
              {error && (
                <div className="form-error" role="alert">
                  {error}
                </div>
              )}
              <span>
                {selected.length
                  ? '追问 ' + nQuestions + ' 项 · 取数草稿 ' + nChanges + ' 项，均需核实'
                  : '带入时保留原话和人工修改，不会自动确认。'}
              </span>
              <button className="secondary" onClick={() => toggle(false)}>
                {selected.length ? '放弃选择' : '返回'}
              </button>
              <button className="primary" disabled={!selected.length || working} onClick={apply}>
                带入草稿 {selected.length} 项
              </button>
            </>
          }
        >
          {!summary ? (
            working ? (
              <Spinner />
            ) : (
              <div className="mr-empty">请重新研判后再核对。</div>
            )
          ) : (
            <>
              <div className="mr-top">
                <div>
                  <b>{a.target.label}</b>　{a.target.table}
                  <small>
                    共 {summary.entries.length} 个字段 · 匹配 {summary.pairs} 组问答 · 保护 {summary.changed}{' '}
                    项已修改决策
                  </small>
                </div>
                <button
                  className="secondary"
                  disabled={!model || working || !fields.length}
                  title="仅发送本页预设风险标签与数量，不向模型发送原话、字段或业务值"
                  onClick={ask}
                >
                  <Sparkles size={15} />
                  {!model ? '本机模型未连接' : working ? '核对中…' : 'AI 复核本页'}
                </button>
              </div>
              <div className="mr-tools">
                <div>
                  {[...lanes, ...(summary.pairs ? ['按问答定位'] : [])].map((k) => (
                    <button
                      key={k}
                      aria-pressed={k === group}
                      onClick={() => {
                        filter(k)
                        move(0)
                        focus('')
                      }}
                    >
                      {k}{' '}
                      <span>
                        {k === '全部'
                          ? sorted.length
                          : k === '按问答定位'
                            ? summary.answered
                            : summary.groups[k] || 0}
                      </span>
                    </button>
                  ))}
                </div>
                <label>
                  <Search size={15} />
                  <input
                    placeholder="字段、来源或风险"
                    value={keyword}
                    onChange={(e) => {
                      move(0)
                      focus('')
                      search(e.target.value)
                    }}
                  />
                </label>
              </div>
              {active && chosen && pick ? (
                <div className="mr-split">
                  <div className="mr-left">
                    <div className="mr-row mr-th">
                      <span />
                      <b>目标字段</b>
                      <b>取数建议 / 当前值</b>
                      <b>核实重点</b>
                    </div>
                    {rows.map((e) => {
                      const f = targets.get(e.id)!
                      const d = s.plan.picks[f.position]
                      const source = e.proposal?.field || d.field
                      return (
                        <div key={e.id} className={'mr-row' + (active.id === e.id ? ' mr-active' : '')}>
                          <span>
                            {(e.proposal || e.writable) && (
                              <input
                                type="checkbox"
                                aria-label={'带入 ' + f.field}
                                checked={selected.includes(e.id)}
                                onChange={(v) => choose(e.id, v.target.checked)}
                              />
                            )}
                          </span>
                          <button onClick={() => focus(e.id)}>
                            <b>{f.name || f.field}</b>
                            <small>{f.field}</small>
                          </button>
                          <button onClick={() => focus(e.id)}>
                            {source || e.proposal?.rule || d.rule || '待核实'}
                            <small>
                              {e.proposal
                                ? '补访建议 · ' + e.proposal.rule
                                : source
                                  ? d.rule || '缺少加工方式'
                                  : d.action}
                            </small>
                          </button>
                          <button onClick={() => focus(e.id)}>
                            <b className={'mr-status mr-s' + level(e.group)}>{e.group}</b>
                            <small>{e.topic}</small>
                          </button>
                        </div>
                      )
                    })}
                    <div className="mr-pages">
                      <span>
                        可带入 {pending.length} 项 · 筛选后 {list.length} 行
                      </span>
                      <button disabled={page === 0} onClick={() => move(page - 1)}>
                        上一页
                      </button>
                      {page + 1} / {end + 1}
                      <button disabled={page >= end} onClick={() => move(page + 1)}>
                        下一页
                      </button>
                    </div>
                  </div>
                  <div className="mr-proof" key={chosen.id}>
                    <div className="mr-caption">
                      <b>{chosen.name}</b>
                      <span>
                        <UserRound size={13} />
                        {active.role}
                      </span>
                    </div>
                    <small>
                      {chosen.field}　{chosen.type}　
                      {chosen.key === 'Y' ? '主键' : chosen.required === 'Y' ? '必填' : '核对适用范围'}
                    </small>
                    {chosen.suggestion.choices.length > 0 && (
                      <div className="mr-sources">
                        {chosen.suggestion.choices.map((k) => {
                          const c = sources.get(k)
                          return (
                            <div key={k}>
                              <b>{k.includes('.') ? k : [a.origin.table, k].filter(Boolean).join('.')}</b>
                              <small>
                                {c?.name}　{c?.type}
                              </small>
                            </div>
                          )
                        })}
                      </div>
                    )}
                    {!!active.flags.length && <p className="mr-risk">{active.flags.join(' · ')}</p>}
                    <h4>
                      <MessagesSquare size={15} />
                      访谈依据　{active.refs.length} 段
                    </h4>
                    {active.refs.map((n) => {
                      const pair = active.pairs.find((v) => v.includes(n))
                      return (
                        <p key={n} className={active.proposal?.refs?.includes(n) ? 'mr-last' : ''}>
                          <b>
                            P{n} {pair ? (pair[0] === pair[1] ? '问答' : pair[0] === n ? '问' : '答') : ''}
                          </b>
                          　{a.lines[n - 1]}
                        </p>
                      )
                    })}
                    {!active.refs.length && <p>尚未定位到明确段落。请核对是否需要补访。</p>}
                    <div className="mr-memo">
                      <h4>
                        <ClipboardList size={15} />
                        {active.proposal ? '补访取数草稿' : active.writable ? '追问草稿' : '核实提示'}
                      </h4>
                      {active.proposal && (
                        <b>
                          {active.proposal.field} · {active.proposal.rule}　
                          {points(active.proposal.refs || [])}
                        </b>
                      )}
                      <p>{active.question}</p>
                      <small>{active.sample}</small>
                    </div>
                    {prediction && (
                      <div className="mr-prediction">
                        <b>
                          <Sparkles size={14} /> AI 建议先核对{prediction.topic}
                        </b>
                        <p>{prediction.question}</p>
                        <small>{advice?.model} · 仅依据风险标签排序</small>
                      </div>
                    )}
                    <button
                      className="link"
                      disabled={!!selected.length}
                      onClick={() => {
                        toggle(false)
                        open('全部', chosen.id)
                      }}
                    >
                      前往字段核实 <ArrowRight size={14} />
                    </button>
                  </div>
                </div>
              ) : (
                <div className="mr-empty">当前范围没有匹配的字段。</div>
              )}
            </>
          )}
        </Overlay>
      )}
    </>
  )
}
