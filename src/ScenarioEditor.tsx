import { useState } from 'react'
import { Check, ChevronRight, CopyPlus, Plus, Search, Trash2, Undo2 } from 'lucide-react'
import type { Target } from './ScenarioComparison'

export type Source = {
  id: string
  system: string
  table: string
  label: string
  keys: string
  archive: boolean
}
type Question = {
  id: string
  owner: string
  topic: string
  ask: string
  fields: string[]
  evidence: string
  base: number
}
type Helper = { source: string; role: string; fields: string[] }
type Template = {
  base: number
  source: string
  title: string
  reason: string
  split: string
  matched: number
  helpers: Helper[]
}
export type Summary = {
  id: string
  digest: string
  state: string
  actor: string
  created: number
  expert?: string
}
export type Plan = {
  round: string
  questions: Question[]
  menu: Source[]
  alternatives: string[]
  title: string
  grain: string
  limit: number
  routes: Template[]
  history: Summary[]
  total: number
}
type Link = { source: string; role: string; condition: string }
type Rule = { fid: string; kind: string; value: string }
type Route = {
  base: number
  source: string
  title: string
  scope: string
  closed: boolean
  links: Link[]
  rules: Rule[]
}
export type Reply = {
  routes: Route[]
  grain: string
  overlap: string
  omitted: { base: number; reason: string }[]
}
function basic(r: Pick<Route, 'base' | 'source' | 'title'>): Route {
  return { base: r.base, source: r.source, title: r.title, scope: '', closed: false, links: [], rules: [] }
}
export function initial(plan: Plan): Reply {
  return { routes: plan.routes.map(basic), grain: '', overlap: '', omitted: [] }
}
function patch<T>(data: T[], i: number, change: Partial<T>) {
  return data.map((v, k) => (k === i ? { ...v, ...change } : v))
}
export function sourceLabel(menu: Source[], id: string) {
  const s = menu.find((x) => x.id === id)
  return s ? s.system + ' / ' + s.table : id
}
function SourceSelect({
  sources,
  id,
  onSelect,
  label,
}: {
  sources: Source[]
  id: string
  onSelect: (v: string) => void
  label: string
}) {
  return (
    <select aria-label={label} value={id} onChange={(e) => onSelect(e.target.value)}>
      <option value="">选择来源表</option>
      {sources
        .filter((k) => !k.archive)
        .map((s) => (
          <option key={s.id} value={s.id}>
            {s.system} / {s.table} · {s.label}
          </option>
        ))}
    </select>
  )
}
function Prompts({ items, fields }: { items: Question[]; fields: Target[] }) {
  return (
    <div className="si-asks">
      {items.map((q) => (
        <div key={q.id}>
          <b>{q.topic}</b>
          <span>{q.owner}</span>
          <p>{q.ask}</p>
          <small>{q.evidence}</small>
          {q.fields.length > 0 && (
            <details>
              <summary>涉及 {q.fields.length} 项</summary>
              {fields
                .filter((f) => q.fields.includes(f.id))
                .map((f) => f.name + ' ' + f.field)
                .join('、')}
            </details>
          )}
        </div>
      ))}
    </div>
  )
}
function RuleInputs({
  r,
  change,
  menu,
  fields,
}: {
  r: Route
  change: (v: Partial<Route>) => void
  menu: Source[]
  fields: Target[]
}) {
  return (
    <div className="si-block">
      <div className="si-line">
        <strong>字段例外 · {r.rules.length}</strong>
        <button
          className="link"
          onClick={() => change({ rules: [...r.rules, { fid: '', kind: '置空', value: '' }] })}
        >
          <Plus size={14} />
          新增例外
        </button>
      </div>
      <small>不填则由 Agent 选列。只能限定到表。置空、常量和报告日期会标为专家指定。</small>
      {r.rules.map((rule, j) => {
        const set = (v: Partial<Rule>) => change({ rules: patch(r.rules, j, v) })
        return (
          <div key={j} className="si-row">
            <select value={rule.fid} aria-label="例外字段" onChange={(e) => set({ fid: e.target.value })}>
              <option value="">选择目标字段</option>
              {fields.map((f) => (
                <option
                  key={f.id}
                  value={f.id}
                  disabled={r.rules.some((v, i) => i !== j && v.fid === f.id)}
                >
                  {f.name} · {f.field}
                </option>
              ))}
            </select>
            <select
              aria-label="例外口径"
              value={rule.kind}
              onChange={(e) => set({ kind: e.target.value, value: '' })}
            >
              {['置空', '常量', '当期日期', '暂缓', '限定来源'].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
            {rule.kind === '限定来源' ? (
              <SourceSelect
                label="指定取值表"
                sources={menu.filter((s) => s.id === r.source || r.links.some((v) => v.source === s.id))}
                id={rule.value}
                onSelect={(value) => set({ value })}
              />
            ) : ['暂缓', '常量'].includes(rule.kind) ? (
              <input
                aria-label="口径参数"
                maxLength={96}
                placeholder={rule.kind === '常量' ? '文本值，保留前导零' : '暂缓原因'}
                value={rule.value}
                onChange={(e) => set({ value: e.target.value })}
              />
            ) : (
              <span />
            )}
            <button
              className="link"
              aria-label="移除例外"
              onClick={() => change({ rules: r.rules.filter((_, i) => i !== j) })}
            >
              <Trash2 size={15} />
            </button>
          </div>
        )
      })}
    </div>
  )
}

export function ScenarioEditor({
  plan,
  reply: d,
  update,
  fields,
  onSearch,
}: {
  plan: Plan
  reply: Reply
  update: (v: Reply) => void
  fields: Target[]
  onSearch: (q: string) => void
}) {
  const [current, choose] = useState(0)
  const [query, search] = useState('')
  const [sid, setSource] = useState('')
  const [criteria, show] = useState(false)
  const { routes, omitted } = d
  const { menu } = plan
  const idx = Math.max(0, Math.min(routes.length - 1, current))
  const r = routes[idx] as Route | undefined
  const template = plan.routes.find((t) => t.base === r?.base)
  const src = menu.find((s) => s.id === r?.source)
  const items = plan.questions.filter((q) => q.base && q.base === r?.base)
  const filter = menu.filter(
    (s) =>
      !plan.routes.some((t) => t.source === s.id) &&
      !s.archive &&
      [s.label, s.system, s.table, s.id].join(' ').toLowerCase().includes(query.trim().toLowerCase()),
  )
  const set = (v: Partial<Reply>) => update({ ...d, ...v })
  const change = (v: Partial<Route>) => set({ routes: patch(routes, idx, v) })
  const add = (t: Route) => {
    set({ routes: [...routes, t], omitted: omitted.filter((x) => x.base !== t.base) })
    choose(routes.length)
    show(false)
  }
  const drop = () => {
    const rest = routes.filter((_, i) => i !== idx)
    if (!r) return
    set({
      routes: rest,
      omitted:
        r.base && !rest.some((v) => v.base === r.base)
          ? [...omitted, { base: r.base, reason: '' }]
          : omitted,
    })
    choose(Math.max(idx - 1, 0))
  }
  return (
    <>
      <div className="si-preamble">
        <div>
          <b>{plan.title}</b>
          <span>
            {plan.questions.length} 个问题 · {fields.length} 个目标字段 · 最多 {plan.limit} 路
          </span>
        </div>
        <p>
          {plan.questions[0].ask}　<span>键线索 · {plan.grain}</span>
        </p>
        <div className="si-inputs">
          <label>
            粒度与唯一键
            <input
              placeholder="一行代表什么，哪些键应唯一"
              maxLength={400}
              value={d.grain}
              onChange={(e) => set({ grain: e.target.value })}
            />
          </label>
          <label>
            重叠与迁移处理
            <input
              maxLength={400}
              placeholder="权威来源、迁移日和防重规则"
              value={d.overlap}
              onChange={(e) => set({ overlap: e.target.value })}
            />
          </label>
        </div>
        <details>
          <summary>全表问题与备选来源 · {plan.questions.filter((q) => !q.base).length} 项</summary>
          <Prompts fields={fields} items={plan.questions.filter((q) => !q.base)} />
        </details>
      </div>
      <div className="si-split">
        <div className="si-nav">
          <div className="si-line">
            <strong>出数分路</strong>
            <small>
              已填 {routes.filter((t) => t.scope.trim()).length} / {routes.length}
            </small>
          </div>
          {routes.map((v, i) => (
            <button key={i} type="button" aria-pressed={i === idx} onClick={() => choose(i)}>
              <span>{v.scope.trim() ? <Check size={14} /> : String(i + 1).padStart(2, '0')}</span>
              <div>
                <b>{v.title || '待命名'}</b>
                <small>
                  {sourceLabel(menu, v.source)} · {v.closed ? '限定' : '仅范围'}
                </small>
              </div>
              <ChevronRight size={14} />
            </button>
          ))}
          <button
            className="secondary"
            onClick={() => show(!criteria)}
            disabled={routes.length >= plan.limit}
          >
            <Plus size={14} />
            补充其他主表
          </button>
          {criteria && (
            <div className="si-add">
              <label>
                查找主表
                <input
                  placeholder="系统、表名或 S 编号"
                  value={query}
                  onChange={(e) => {
                    search(e.target.value)
                    setSource('')
                  }}
                />
              </label>
              {plan.total > menu.length && (
                <button className="link" disabled={!query.trim()} onClick={() => onSearch(query)}>
                  <Search size={14} />
                  查完整字典
                </button>
              )}
              <SourceSelect sources={filter} id={sid} label="补充主表" onSelect={setSource} />
              <button
                className="secondary"
                disabled={!sid}
                onClick={() => {
                  add(basic({ base: 0, source: sid, title: sourceLabel(menu, sid).slice(0, 96) }))
                  setSource('')
                }}
              >
                加入分路
              </button>
            </div>
          )}
          {omitted.map((row, i) => (
            <div className="si-add" key={row.base}>
              <b>已排除 · {plan.routes[row.base - 1].title}</b>
              <input
                aria-label="排除依据"
                placeholder="迁移、合并或排除依据"
                maxLength={400}
                value={row.reason}
                onChange={(e) => set({ omitted: patch(omitted, i, { reason: e.target.value }) })}
              />
              <button
                className="link"
                onClick={() => add(basic(plan.routes[row.base - 1]))}
                disabled={routes.length >= plan.limit}
              >
                <Undo2 size={13} />
                恢复分路
              </button>
            </div>
          ))}
        </div>
        {!r ? (
          <div className="si-note">补充出数主表或恢复分路，至少保留一路已确认的业务范围。</div>
        ) : (
          <div className="si-edit" key={idx}>
            <div className="si-line">
              <strong>
                {src?.system} / {src?.table}
              </strong>
              <span className="si-badge">
                {template ? '初稿 ' + r.base + ' · 命中线索 ' + template.matched + ' 列' : '补充主表'}
              </span>
              <button
                className="link"
                disabled={routes.length >= plan.limit}
                onClick={() => add(basic({ ...r, title: (r.title + ' · 拆分').slice(0, 96) }))}
              >
                <CopyPlus size={15} />
                同源拆分
              </button>
              <button className="link si-minus" onClick={drop}>
                移出本路
              </button>
            </div>
            <div className="si-ask">
              <b>建议问 {src?.system}</b>
              <p>{items[0]?.ask || '本路具体覆盖哪些客群，哪些记录应排除？与其他来源重叠时如何处理？'}</p>
              <small>
                {template?.reason || src?.label} · 来源键 {src?.keys}
              </small>
            </div>
            <div className="si-inputs">
              <label>
                场景名
                <input value={r.title} maxLength={96} onChange={(e) => change({ title: e.target.value })} />
              </label>
              <label>
                出数条件
                <input
                  placeholder="纳入客群、排除条件、生效时间"
                  maxLength={600}
                  value={r.scope}
                  onChange={(e) => change({ scope: e.target.value })}
                />
              </label>
            </div>
            <div className="si-block">
              <div className="si-line">
                <label>
                  <input
                    type="checkbox"
                    checked={r.closed}
                    onChange={(e) =>
                      change({
                        closed: e.target.checked,
                        links: e.target.checked
                          ? (template?.helpers || [])
                              .slice(0, 32)
                              .map((h) => ({ source: h.source, role: h.role, condition: '' }))
                          : [],
                      })
                    }
                  />
                  限定主表和关联表
                </label>
                {r.closed && (
                  <button
                    className="link"
                    onClick={() =>
                      change({ links: [...r.links, { source: '', role: '补充属性', condition: '' }] })
                    }
                  >
                    <Plus size={14} />
                    新增关联
                  </button>
                )}
              </div>
              {!r.closed && (
                <small>
                  仅确认出数范围。
                  {template?.helpers.length
                    ? '待核关联 · ' +
                      template.helpers
                        .map((h) => sourceLabel(menu, h.source) + '（' + h.role + '）')
                        .join('、')
                    : '关联表线索保留待核。'}
                </small>
              )}
              {r.closed && !r.links.length && <small>当前只允许从本路主表中选择字段。</small>}
              {r.links.map((v, j) => {
                const edit = (val: Partial<Link>) => change({ links: patch(r.links, j, val) })
                return (
                  <div key={j} className="si-row">
                    <SourceSelect
                      sources={menu.filter(
                        (s) => s.id !== r.source && !r.links.some((h, i) => i !== j && h.source === s.id),
                      )}
                      id={v.source}
                      label="关联来源"
                      onSelect={(source) => edit({ source })}
                    />
                    <select
                      value={v.role}
                      aria-label="关联角色"
                      onChange={(e) => edit({ role: e.target.value })}
                    >
                      {['补充属性', '明细汇总', '关联待核'].map((u) => (
                        <option key={u}>{u}</option>
                      ))}
                    </select>
                    <input
                      aria-label="关联或汇总依据"
                      value={v.condition}
                      maxLength={400}
                      placeholder="关联键、基数或聚合口径"
                      onChange={(e) => edit({ condition: e.target.value })}
                    />
                    <button
                      className="link"
                      aria-label="移除关联"
                      onClick={() => change({ links: r.links.filter((_, i) => i !== j) })}
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                )
              })}
            </div>
            <RuleInputs {...{ r, change, menu, fields }} />
            {items.length > 1 && (
              <details open>
                <summary>本路追问 · {items.length - 1} 项</summary>
                <Prompts items={items.slice(1)} fields={fields} />
              </details>
            )}
          </div>
        )}
      </div>
    </>
  )
}
