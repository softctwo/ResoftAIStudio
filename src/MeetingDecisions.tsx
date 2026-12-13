import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleCheckBig,
  ClipboardCheck,
  Flag,
  Search,
} from 'lucide-react'
import { Overlay } from './common'
import { MeetingQuotes } from './MeetingQuotes'
import {
  eligible,
  freeRule,
  isReady,
  points,
  scope,
  type Action,
  type Call,
  type Choice,
  type Field,
  type Index,
  type Outcome,
  type Session,
} from './meeting'

type Props = {
  s: Session
  data: Index
  ids: string[]
  setIds: (v: string[]) => void
  set: (rows: Choice[]) => void
  model: boolean
  act: Action
  call: Call
  back: () => void
}

const choices: Outcome[] = ['采用', '保留原值', '待追问']
const defaultQuestion = '请核实来源与加工方式，并提供验收样本。'
const concern = (f: Field) => f.suggestion.questions.join(' ') || defaultQuestion
const status = (d: Choice) => (d.action === '待追问' ? '待追问' : isReady(d) ? '已核实' : '待核实')
const filters = ['全部', '待核实', '待追问', '冲突', '需复核', '有依据', '已核实']

function Multi({ s, set, close }: { s: Session; set: (r: Choice[]) => void; close: () => void }) {
  const p = s.plan.picks
  const candidates = s.analysis.fields.filter((f, i) => eligible(f, p[i], s.analysis.origin.table))
  const [note, record] = useState('')
  const [marked, check] = useState<Set<string>>(new Set())
  const choose = (id: string, add: boolean) => {
    const n = new Set(marked)
    if (add) n.add(id)
    else n.delete(id)
    check(n)
  }
  const apply = () => {
    set(p.map((d) => (marked.has(d.id) ? { ...d, note: note.trim(), ack: true } : d)))
    close()
  }
  return (
    <Overlay
      title="核对有明确依据的字段"
      size="mt-dialog"
      onClose={close}
      footer={
        <>
          <button className="secondary" onClick={close}>
            取消
          </button>
          <button className="primary" disabled={!marked.size || !note.trim()} onClick={apply}>
            确认所选 {marked.size} 项
          </button>
        </>
      }
    >
      <div className="mt-work mt-bulk">
        <p>只列出取数原话完整、没有冲突或类型预警且不覆盖旧值的候选。勾选前请逐项核对下列原话和来源。</p>
        <small>
          {scope(s.analysis)}
          {!s.analysis.origin.id && ' · 手工来源，请在下方写明核实依据'}
        </small>
        <div className="mt-scroll">
          <table className="mt-table">
            <thead>
              <tr>
                <th>
                  <input
                    type="checkbox"
                    aria-label="选择全部明确候选"
                    checked={marked.size === candidates.length}
                    onChange={(e) => check(new Set(e.target.checked ? candidates.map((f) => f.id) : []))}
                  />
                </th>
                <th>目标字段</th>
                <th>来源与加工</th>
                <th>引用原话</th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((f) => {
                const d = p[f.position]
                return (
                  <tr key={f.id}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={'选择 ' + f.field}
                        checked={marked.has(f.id)}
                        onChange={(e) => choose(f.id, e.target.checked)}
                      />
                    </td>
                    <td>
                      <b>{f.name}</b>
                      <small>{f.field}</small>
                    </td>
                    <td>
                      {d.field || '独立取值'}
                      <small>{d.rule}</small>
                    </td>
                    <td>
                      {d.refs.map((n) => (
                        <p key={n}>
                          P{n}　{s.analysis.lines[n - 1]}
                        </p>
                      ))}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <label>
          共同核实依据
          <input
            placeholder="如 业务负责人核定表、确认邮件编号或样本核对结论"
            value={note}
            maxLength={500}
            onChange={(e) => record(e.target.value)}
          />
        </label>
      </div>
    </Overlay>
  )
}

function RowEditor({
  s,
  data,
  d,
  f,
  patch,
}: {
  s: Session
  data: Index
  d: Choice
  f: Field
  patch: (v: Partial<Choice>) => void
}) {
  const [search, change] = useState('')
  const a = s.analysis
  const suggested = f.suggestion
  const canKeep = !!f.prior[3] && (freeRule(f.prior[3]) || f.prior.slice(0, 3).every(Boolean))
  const from = suggested.choices
  const [backupSearch, queryBackup] = useState('')
  const priority = d.rule === '优先级'
  const backups = a.columns.filter((c) => c.table && c.table !== a.origin.table)
  const alternatives = backups.filter(
    (c) =>
      c.field === d.backup ||
      (c.field + ' ' + c.name).toLowerCase().includes(backupSearch.trim().toLowerCase()),
  )
  const options = a.columns
    .filter((c) => !priority || c.table === a.origin.table)
    .filter((c) => (c.field + ' ' + c.name).toLowerCase().includes(search.toLowerCase().trim()))
  const fields = options
    .filter((c) => from.includes(c.field))
    .concat(options.filter((c) => !from.includes(c.field)))
    .slice(0, 120)
  const selected = a.columns.find((c) => c.field === d.field)
  const issues = [...suggested.flags, ...suggested.alerts]
  const setAction = (action: Outcome) => {
    const original = concern(f)
    let note = d.note
    if (action === '待追问' && d.action !== action) note = original
    if (
      action !== '待追问' &&
      d.action === '待追问' &&
      (note === original || suggested.questions.join(' ') === note || note.startsWith('原取数与访谈结果'))
    )
      note = ''
    patch({ action, note })
  }
  return (
    <div className="mt-decision">
      <div className="mt-card-head">
        <h3>字段决策</h3>
        <span className="mt-label">{points(d.refs) || '尚未引用'}</span>
      </div>
      <div className="mt-tabs mt-selection">
        {choices.map((k) => (
          <button
            className={k === d.action ? 'on' : ''}
            disabled={k === '保留原值' && !canKeep}
            key={k}
            onClick={() => setAction(k)}
          >
            {k}
          </button>
        ))}
      </div>
      {f.prior.slice(0, 10).some(Boolean) && (
        <div className="mt-prior">
          <small>原有取数</small>
          <b>{f.prior.slice(0, 10).filter(Boolean).join(' · ')}</b>
        </div>
      )}
      {!!issues.length && (
        <div className="mt-caution">
          <b>{issues.join(' · ')}</b>
          {suggested.questions.map((q) => (
            <p key={q}>{q}</p>
          ))}
          {issues.some((v) => ['人工补录', '人工调整', '需确认', '口径冲突', '复杂加工'].includes(v)) && (
            <p>需要后续明确答复。请在纪要末尾追加业务确认，写明目标、物理来源和加工方式后再次研判。</p>
          )}
        </div>
      )}
      {d.action === '采用' && (
        <>
          <label>
            加工方式
            <select
              value={d.rule}
              onChange={(e) =>
                patch({
                  rule: e.target.value,
                  field:
                    freeRule(e.target.value) ||
                    (e.target.value === '优先级' && selected?.table !== a.origin.table)
                      ? ''
                      : d.field,
                  backup: e.target.value === '优先级' ? d.backup || '' : '',
                  codes: e.target.value === '字典转换' ? d.codes : '',
                  value: '',
                })
              }
            >
              <option value="">选择加工方式</option>
              {(a.joins?.length ? [...data.operations, '优先级'] : data.operations).map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </select>
          </label>
          {!freeRule(d.rule) && (
            <>
              {a.columns.length > 25 && (
                <input placeholder="筛选来源字段" value={search} onChange={(e) => change(e.target.value)} />
              )}
              <label>
                来源字段
                <select value={d.field} onChange={(e) => patch({ field: e.target.value })}>
                  <option value="">选择物理源字段</option>
                  {selected && !fields.includes(selected) && (
                    <option value={d.field}>
                      {d.field} · {selected.name}
                    </option>
                  )}
                  {fields.map((x) => (
                    <option key={x.field} value={x.field}>
                      {x.field} · {x.name}
                    </option>
                  ))}
                </select>
              </label>
              {options.length > 120 && <small>显示匹配的前 120 项，请按中文或物理名筛选</small>}
              {selected && (
                <small>
                  {selected.type}　
                  {selected.nullable === 'Y' ? '可空' : selected.nullable === 'N' ? '非空' : '可空性未知'}　
                  {from.includes(selected.field) ? '候选来源' : '手工指定'}
                </small>
              )}
              {!a.columns.length && (
                <div className="mt-caution">未选择物理来源，请返回纪要补充或登记追问。</div>
              )}
            </>
          )}
          {priority && (
            <label>
              主值为空时取
              {backups.length > 25 && (
                <input
                  placeholder="筛选备用字段"
                  value={backupSearch}
                  onChange={(e) => queryBackup(e.target.value)}
                />
              )}
              <select value={d.backup || ''} onChange={(e) => patch({ backup: e.target.value })}>
                <option value="">选择关联表备用字段</option>
                {alternatives
                  .filter((c, i) => i < 120 || c.field === d.backup)
                  .map((c) => (
                    <option key={c.field} value={c.field}>
                      {c.field} · {c.name}
                    </option>
                  ))}
              </select>
              <small>主字段为 NULL 才取备用值。请一并核对关联原话。</small>
            </label>
          )}
          {d.rule === '字典转换' && (
            <label>
              转码对照
              <input
                maxLength={2000}
                value={d.codes}
                onChange={(e) => patch({ codes: e.target.value })}
                placeholder="01→A；02→B"
              />
            </label>
          )}
          {!['当期日期', '置空', '优先级'].includes(d.rule) &&
            (d.rule === '常量' || d.rule === '字典转换' || f.key !== 'Y') && (
              <label>
                {d.rule === '常量' ? '常量值' : '默认值（选填）'}
                <input
                  maxLength={128}
                  value={d.value}
                  onChange={(e) => patch({ value: e.target.value })}
                  placeholder={d.rule === '常量' ? '按原话填写常量' : '使用默认值需引用确认原话'}
                />
              </label>
            )}
        </>
      )}
      <label>
        {d.action === '待追问' ? '追问内容' : '复核依据'}
        <textarea
          value={d.note}
          rows={3}
          onChange={(e) => patch({ note: e.target.value.replace(/[\n\r]+/g, ' ') })}
          maxLength={500}
          placeholder={
            d.action === '待追问' ? '需业务或数据人员补充的事实' : '手工来源、风险、覆盖旧值时必须说明依据'
          }
        />
      </label>
      {d.action !== '待追问' && (
        <label className="mt-check">
          <input type="checkbox" checked={d.ack} onChange={(e) => patch({ ack: e.target.checked })} />
          已核对原话、取数与风险提示
        </label>
      )}
    </div>
  )
}

export function MeetingDecisions({ s, data, ids, setIds, set, act, call, model, back }: Props) {
  const {
    analysis: a,
    plan: { picks: p },
  } = s
  const [bulk, multi] = useState(false)
  const [q, find] = useState('')
  const [key, filter] = useState(ids[1] || '全部')
  const candidates = a.fields.filter((f, i) => eligible(f, p[i], s.analysis.origin.table)).length
  const visible = a.fields.filter(
    (f, i) =>
      (key === '全部' || key === status(p[i]) || (key === f.suggestion.risk && key !== '待追问')) &&
      (f.name + ' ' + f.field + ' ' + p[i].field).toLowerCase().includes(q.toLowerCase().trim()),
  )
  const f = a.fields.find((k) => ids[0] === k.id) || visible[0] || a.fields[0]
  const d = p[f.position]
  const patch = (v: Partial<Choice>) => set(p.map((r) => (r.id === d.id ? { ...r, ack: false, ...v } : r)))
  const active = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    const el = active.current,
      parent = el?.parentElement
    if (!el || !parent) return
    const e = el.getBoundingClientRect(),
      b = parent.getBoundingClientRect()
    if (e.top < b.top || e.bottom > b.bottom) parent.scrollTop += e.top - b.top - 25
  }, [f.id, key])
  const view = (field: Field) => setIds([field.id, key])
  const move = (dir: number) => {
    if (visible.length) {
      const i = visible.indexOf(f)
      view(visible[(i + dir + visible.length) % visible.length])
    }
  }
  const next = p.findIndex((x, i) => i > f.position && !isReady(x))
  const count = p.filter(isReady).length
  return (
    <section className="mt-card mt-select-panel">
      <div className="mt-card-head mt-review-head">
        <div>
          <ClipboardCheck size={17} />
          <h2>字段核实</h2>
          <span className="mt-label">
            {count} / {p.length} 已处理
          </span>
          <small>含 {p.filter((x) => x.action === '待追问').length} 项追问</small>
        </div>
        <div>
          <button className="link" onClick={back}>
            补充纪要
          </button>
          <button className="secondary" onClick={() => multi(true)} disabled={!candidates}>
            批量核对 {candidates} 项
          </button>
          <button
            className="secondary"
            disabled={count === p.length}
            onClick={() => {
              filter('全部')
              find('')
              setIds([p[next < 0 ? p.findIndex((x) => !isReady(x)) : next].id, '全部'])
            }}
          >
            下一待核项
            <ArrowRight size={14} />
          </button>
        </div>
      </div>
      <div className="mt-decisions">
        <section className="mt-targets">
          <div className="mt-target-controls">
            <label className="mt-search">
              <Search size={14} />
              <input
                placeholder="字段、来源"
                value={q}
                onChange={(e) => {
                  find(e.target.value)
                  setIds(['', key])
                }}
              />
            </label>
            <select
              value={key}
              aria-label="筛选字段"
              onChange={(e) => {
                filter(e.target.value)
                setIds(['', e.target.value])
              }}
            >
              {filters.map((k) => (
                <option value={k} key={k}>
                  {k}
                </option>
              ))}
            </select>
          </div>
          <div className="mt-target-list">
            {visible.map((k) => {
              const item = p[k.position],
                waiting = item.action === '待追问'
              return (
                <button
                  key={k.id}
                  ref={k === f ? active : undefined}
                  className={k === f ? 'chosen' : ''}
                  onClick={() => view(k)}
                >
                  {waiting ? (
                    <Flag className="mt-flag" size={14} />
                  ) : isReady(item) ? (
                    <CircleCheckBig size={15} className="mt-ok" />
                  ) : (
                    <span className="mt-dot" />
                  )}
                  <span>
                    <b>{k.name || k.field}</b>
                    <small>{k.field}</small>
                  </span>
                  <em>{k.suggestion.risk === '冲突' ? '冲突' : status(item)}</em>
                </button>
              )
            })}
            {!visible.length && <small>没有符合条件的字段。</small>}
          </div>
          <div className="mt-list-foot">
            <small>显示 {visible.length} 项</small>
            <div>
              <button
                className="mt-nudge"
                aria-label="上一字段"
                disabled={visible.length < 2}
                onClick={() => move(-1)}
              >
                <ChevronLeft size={15} />
              </button>
              <button
                className="mt-nudge"
                aria-label="下一字段"
                disabled={visible.length < 2}
                onClick={() => move(1)}
              >
                <ChevronRight size={15} />
              </button>
            </div>
          </div>
        </section>
        {!visible.length ? (
          <div className="mt-empty">
            <b>当前条件下没有待处理的字段</b>
            <button
              className="link"
              onClick={() => {
                find('')
                filter('全部')
                setIds([])
              }}
            >
              查看全部字段
            </button>
          </div>
        ) : (
          <>
            <div className="mt-evidence">
              <div className="mt-field">
                <div>
                  <span className="mt-code">{f.field}</span>
                  <h2>{f.name}</h2>
                </div>
                <div>
                  <span className="mt-label">{f.type}</span>
                  {f.key === 'Y' && <span className="mt-label">主键</span>}
                  <span className="mt-label">
                    {f.required === 'Y' ? '必填' : f.required === 'C' ? '条件必填' : '选填'}
                  </span>
                </div>
                <small>
                  {a.target.table}　←　{scope(a)}
                </small>
                {!!f.domain && <small>值域　{f.domain}</small>}
              </div>
              <MeetingQuotes key={f.id} {...{ a, f, d, patch, call, act, model }} />
              <div className="mt-logic">
                <h3>候选取数</h3>
                <div>
                  {[f.suggestion.origin, f.suggestion.rule, f.suggestion.backup, f.suggestion.constant]
                    .filter(Boolean)
                    .join(' · ') || '依据不足，需人工确认'}
                </div>
                {f.suggestion.choices.length > 0 && (
                  <small>相关字段　{f.suggestion.choices.join('、')}</small>
                )}
                {!!f.suggestion.quotes.length && (
                  <details>
                    <summary>查看逐段识别结果</summary>
                    {f.suggestion.quotes.map((x, i) => (
                      <p key={i}>
                        P{x.line}　
                        {[x.fields.join('、'), x.rule, x.flags.join('、')].filter(Boolean).join(' · ') ||
                          '仅命中目标名称'}
                      </p>
                    ))}
                  </details>
                )}
              </div>
            </div>
            <div className="mt-editor">
              <RowEditor key={f.id} {...{ s, data, f, d, patch }} />
              {isReady(d) && (
                <div className="mt-verified">
                  <Check size={14} />
                  {d.action === '待追问' ? '已记录追问，仍不会放行联调' : '已核实，等待整体验证'}
                </div>
              )}
            </div>
          </>
        )}
      </div>
      {bulk && <Multi s={s} set={set} close={() => multi(false)} />}
    </section>
  )
}
