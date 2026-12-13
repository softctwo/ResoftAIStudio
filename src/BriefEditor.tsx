import { useEffect, useRef, useState } from 'react'
import {
  ArrowDown,
  ArrowRight,
  CheckCircle2,
  Clock3,
  Database,
  FileText,
  MessageSquareText,
  NotebookPen,
  Sparkles,
} from 'lucide-react'
import { useAccess } from './Access'
import {
  changed,
  empty,
  focusOptions,
  nameOf,
  ready,
  roles,
  type Answer,
  type Brief,
  type Defaults,
  type Packet,
  type Question,
} from './briefing'

type EditorProps = {
  brief: Brief
  dirty: boolean
  selected: string
  pick: (id: string) => void
  defaults: Defaults
  model: boolean
  role: string
  setRole: (r: string) => void
  arrange: (minutes: number, focus: string, model: boolean) => void
  save: (q: Question, a: Answer) => void
  edited: (dirty: boolean) => void
}

function Evidence({ q, p }: { q: Question; p: Packet }) {
  return (
    <>
      <div className="bf-ask">
        <div className="bf-top">
          <span className="bf-id">{q.keyId}</span>
          <h3>{nameOf(q)}</h3>
          <div className="bf-gap" />
          <span>
            {q.role} · {q.minutes} 分钟
          </span>
        </div>
        <p>{q.question}</p>
        <div className="bf-test">
          <CheckCircle2 size={15} />
          <span>
            <b>准备样例</b>　{q.sample}
          </span>
        </div>
        {q.dtype && (
          <small>
            目标 {q.dtype}　{q.key ? '业务键　' : ''}
            {{ Y: '必填', N: '可空', C: '条件必填' }[q.required as 'Y' | 'N' | 'C']}
            {q.domain ? '　值域 ' + q.domain : ''}
          </small>
        )}
        {!!q.tags.length && (
          <div className="bf-tags">
            {q.tags.map((t) => (
              <span key={t}>{t}</span>
            ))}
          </div>
        )}
      </div>
      {q.prior && (
        <p className="bf-prior">
          <b>原版工作簿</b>　{q.prior}
        </p>
      )}
      {!!q.refs.length && (
        <details className="bf-lines">
          <summary>
            <FileText size={14} />
            已有原话 · {q.refs.map((r) => 'P' + r).join('、')}
          </summary>
          {q.refs.map((n) => (
            <p key={n}>
              <b>P{n}</b> {p.source.text.split('\n')[n - 1]}
            </p>
          ))}
        </details>
      )}
      {q.kind === '字段' && (
        <div className="bf-sources">
          <div className="bf-top">
            <Database size={15} />
            <b>{q.count ? '来源候选 · ' + q.count : '来源待定位'}</b>
            <small>{q.count ? '内部提示，不会写入答复' : '向数据负责人确认物理来源或台账'}</small>
          </div>
          {q.candidates.map((v) => (
            <div className="bf-choice" key={v.table + '.' + v.field}>
              <div>
                <b>
                  {v.table}.{v.field}
                </b>
                <small>
                  {v.name}　{v.type}　{v.key === 'Y' ? '主键　' : ''}
                  {v.nullable === 'Y' ? '可空' : v.nullable === 'N' ? '非空' : '可空性待核'}
                </small>
              </div>
              <div>
                <span>{v.why}</span>
                <small>{v.alerts.join(' · ')}</small>
              </div>
            </div>
          ))}
          {q.count > 3 && <small>展示前三项，其他候选请在客户字典核查。</small>}
        </div>
      )}
    </>
  )
}

function Response({
  q,
  original,
  defaults,
  save,
  edited,
  today,
}: {
  q: Question
  original?: Answer
  defaults: Defaults
  save: EditorProps['save']
  edited: EditorProps['edited']
  today: string
}) {
  const base = original || empty(defaults)
  const [d, set] = useState<Answer>(base)
  const [agreed, tick] = useState(false)
  const modified = changed(base, d)
  function update(v: Partial<Answer>) {
    const next = { ...d, ...v }
    set(next)
    tick(false)
    edited(changed(base, next))
  }
  const example =
    q.kind === '关联'
      ? '按原话说明两侧键、唯一性、未命中处理和业务确认情况'
      : q.kind === '筛选'
        ? '记录主表筛选表达式或上游已筛选的依据'
        : q.kind === '字段'
          ? '仅填真实答复，写明取自哪张表、哪个字段、加工和例外'
          : '只填写实际答复，无需重复问题'
  return (
    <section className="bf-answer">
      <div className="bf-top">
        <NotebookPen size={16} />
        <b>现场记录</b>
        <div className="bf-gap" />
        <div className="bf-tabs">
          {['已答复', '需补证'].map((x) => (
            <button key={x} aria-pressed={x === d.status} onClick={() => update({ status: x })}>
              {x}
            </button>
          ))}
        </div>
      </div>
      <textarea
        rows={3}
        maxLength={800}
        aria-label="答复原文"
        placeholder={example}
        value={d.answer}
        onChange={(e) => update({ answer: e.target.value.replace(/[\r\n\t]+/g, ' ') })}
      />
      <div className="bf-author">
        <label>
          答复人
          <input
            value={d.author}
            maxLength={40}
            placeholder="姓名或岗位"
            onChange={(e) => update({ author: e.target.value })}
          />
        </label>
        <label>
          答复日期
          <input type="date" max={today} value={d.day} onChange={(e) => update({ day: e.target.value })} />
        </label>
        <label>
          依据编号
          <input
            value={d.basis}
            maxLength={100}
            placeholder="纪要或变更单编号"
            onChange={(e) => update({ basis: e.target.value })}
          />
        </label>
      </div>

      {original && modified && (
        <label className="mt-check">
          <input type="checkbox" checked={agreed} onChange={(e) => tick(e.target.checked)} />
          核实更正内容，原答复保留在历史版本
        </label>
      )}
      <div className="bf-top">
        <small>
          {d.status === '需补证'
            ? '保留跟进记录，答复内容不作为取数依据'
            : '请核实答复人、日期和依据，仅登记真实回复。'}
        </small>
        <div className="bf-gap" />
        <button
          className="primary"
          disabled={!modified || !ready(d) || d.day > today || (!!original && !agreed)}
          onClick={() => save(q, d)}
        >
          保存并下一题
          <ArrowRight size={14} />
        </button>
      </div>
    </section>
  )
}

export function BriefEditor({
  brief: b,
  selected,
  pick,
  defaults,
  model,
  role,
  setRole,
  arrange,
  save,
  edited,
  today,
  dirty,
}: EditorProps & { today: string }) {
  const { packet: p, agenda: g, record: r } = b
  const { can } = useAccess()
  const editing = can('analysis') && r && !r.meeting && r.kind !== '核名待复核' && r.id === b.history[0]?.id
  const [filter, select] = useState('全部')
  const [text, search] = useState('')
  const [minutes, time] = useState(g.minutes)
  const [focus, choose] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  const visible = (c: Question) => role === roles[0] || c.role === role
  const answer = (q: Question) => p.answers[q.keyId]
  const tabs = ['全部', '本次', '未答', '需补证', '已答复', ...(p.defects ? ['核名'] : [])]
  const list = (value: string) =>
    p.cards.filter(visible).filter((c) => {
      const v = answer(c)
      if (value === '本次') return g.items.includes(c.keyId)
      if (value === '未答') return !v
      if (value === '核名') return !!c.defect
      return value === '全部' || value === v?.status
    })
  const q = p.cards.find((q) => q.keyId === selected) || p.cards[0]
  const matching = list(filter).filter((q) =>
    [
      q.keyId,
      q.label,
      q.field,
      q.fieldId,
      q.question,
      ...q.tags,
      ...q.candidates.map((c) => c.table + '.' + c.field),
    ]
      .join(' ')
      .toLowerCase()
      .includes(text.trim().toLowerCase()),
  )
  if (filter === '本次') matching.sort((a, b) => g.items.indexOf(a.keyId) - g.items.indexOf(b.keyId))
  const current = answer(q)
  const best = matching[0]?.keyId
  const within = matching.includes(q)
  useEffect(() => {
    if (!dirty && best && !within) pick(best)
  }, [dirty, best, within, pick])
  useEffect(() => {
    const el = ref.current
    const active = el?.querySelector<HTMLButtonElement>('button[aria-pressed=true]')
    if (active && el) {
      const offset = active.getBoundingClientRect().top - el.getBoundingClientRect().top
      if (offset < 0 || offset + active.offsetHeight > el.clientHeight)
        el.scrollTop += offset - el.clientHeight / 3
    }
    const body = ref.current?.parentElement?.querySelector('.bf-evidence')
    body?.scrollTo({ top: 0 })
  }, [selected, r?.id])
  const pending = p.cards.filter((c) => answer(c)?.status === '需补证').length
  return (
    <div className="bf-editor">
      <div className="bf-banner">
        <div className="bf-top">
          <h3>{p.source.title}</h3>
          <span>
            {p.table} · {p.cards.length} 题
          </span>
          <div className="bf-gap" />
          <b>
            {r?.resolved || 0} 已答复　{pending} 需补证
          </b>
        </div>
        <div className="bf-plan">
          <b>
            <Clock3 size={15} />
            {g.focus} · {g.used}/{g.minutes} 分钟
          </b>
          <button
            className="link"
            onClick={() => {
              select('本次')
              setRole(roles[0])
              search('')
              if (g.items.length) pick(g.items[0])
            }}
          >
            本次 {g.items.length} 题<ArrowDown size={12} />
          </button>
          <small>另有 {g.left} 项待安排</small>
          <div className="bf-gap" />
          {r && can('analysis') && (
            <>
              <select aria-label="会议时长" value={minutes} onChange={(e) => time(Number(e.target.value))}>
                {[15, 30, 45, 60, 90, 120].map((v) => (
                  <option key={v} value={v}>
                    {v} 分钟
                  </option>
                ))}
              </select>
              <select aria-label="访谈重点" value={focus} onChange={(e) => choose(e.target.value)}>
                <option value="">智能选择</option>
                {focusOptions.map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
              <button className="secondary" onClick={() => arrange(minutes, focus, model && !focus)}>
                <Sparkles size={14} />
                重排议程
              </button>
            </>
          )}
        </div>
        <small>
          {g.mode}　·　{g.reason}
        </small>
        {!!p.defects && (
          <div className="bf-caution">
            <b>{p.defects} 行目标字段需核名</b>
            <span>可分别记录答复。请按字段 ID 核对并更新工作簿，完成前无法转为访谈。</span>
            <button
              className="link"
              onClick={() => {
                select('核名')
                setRole(roles[0])
                search('')
              }}
            >
              定位字段
              <ArrowDown size={13} />
            </button>
          </div>
        )}
      </div>
      <div className="bf-layout">
        <div className="bf-sidebar">
          <div className="bf-fields">
            <select value={role} aria-label="岗位范围" onChange={(e) => setRole(e.target.value)}>
              {roles.map((x) => (
                <option value={x} key={x}>
                  {x}（{p.cards.filter((c) => x === roles[0] || x === c.role).length}）
                </option>
              ))}
            </select>
            <input
              aria-label="查找访谈问题"
              placeholder="搜索名称、字段或风险"
              value={text}
              onChange={(e) => search(e.target.value)}
            />
          </div>
          <div className="bf-tabs">
            {tabs.map((v) => (
              <button key={v} onClick={() => select(v)} aria-pressed={filter === v}>
                {v} {list(v).length}
              </button>
            ))}
          </div>
          <div className="bf-bank" ref={ref}>
            {!matching.length && <p className="bf-prior">本筛选下没有问题。</p>}
            {matching.map((c) => (
              <button key={c.keyId} aria-pressed={c.keyId === q.keyId} onClick={() => pick(c.keyId)}>
                <span className="bf-id">{c.keyId}</span>
                <span>
                  <b>{c.label}</b>
                  <small>
                    {c.defect ? '第 ' + c.row + ' 行 · ' + c.fieldId : c.role}
                    {c.field ? ' · ' + c.field : ''}
                  </small>
                </span>
                <em className={answer(c)?.resolved ? 'good' : c.level === 0 || answer(c) ? 'warn' : ''}>
                  {answer(c)?.status || c.priority}
                </em>
              </button>
            ))}
          </div>
        </div>
        <div className="bf-evidence">
          {!within && (
            <button
              className="link"
              onClick={() => {
                if (matching[0]) pick(matching[0].keyId)
                else {
                  setRole(roles[0])
                  select('全部')
                  search('')
                }
              }}
            >
              {matching.length ? '当前题不在筛选范围，切到首条结果' : '清除筛选，显示当前题'}
            </button>
          )}
          {(within || dirty) && (
            <>
              {' '}
              {p.holds?.[q.keyId] && (
                <p className="bf-caution">
                  <b>旧版答复需复核</b>
                  {p.holds[q.keyId].join('、')}。请核对依据并重新记录。
                </p>
              )}
              <Evidence q={q} p={p} />
              {editing ? (
                <Response key={r.id + q.keyId} {...{ q, defaults, save, edited, today }} original={current} />
              ) : current ? (
                <div className="bf-answer">
                  <b>
                    {current.status} · {current.author} · {current.day} · {current.basis}
                  </b>
                  <p>{current.answer}</p>
                </div>
              ) : (
                <small>
                  <MessageSquareText size={14} />{' '}
                  {r
                    ? '本题暂无答复'
                    : '预览不会写入项目。保存提纲后可记录答复、安排会议或分岗位下载 Excel。'}
                </small>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
