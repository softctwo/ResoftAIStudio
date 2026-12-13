import { useState } from 'react'
import { ArrowLeft, ArrowRight, Check, FileSearch2, Link2, Search, Waypoints } from 'lucide-react'
import { keyLabel } from './batch'
import { Overlay } from './common'
import { display, labels, names, type Cell, type Detail, type Stage, type Trace } from './delta-fields'
import type { Facts } from './deltas'
import './delta-fields.css'

function EvidencePath({ r, trace, facts }: { r: Detail; trace: Trace; facts: Facts }) {
  const base = r.cells.base
  const column = trace.columns.find((v) => v.left === r.field)!
  const index = trace.config.fields.indexOf(r.field)
  function step(s: Stage | 'left' | 'right', value?: Cell, n?: number) {
    const stage = s === 'left' || s === 'right' ? null : trace.sources.find((v) => v.stage === s)
    const rule =
      s === 'left'
        ? '本次'
        : s === 'right'
          ? facts.run.scheme === '历史报送'
            ? '历史报送'
            : '基准'
          : labels[s]
    const location = s === 'left' || s === 'right' ? facts.run.docs[s].name : stage?.name
    const field = s === 'left' || s === 'right' ? column[s] : stage?.config.columns[index]
    const sheet = stage?.config.source.sheet
    const line = n || value?.line
    const status =
      value?.error || value?.invalid
        ? 'invalid'
        : !value || value.absent
          ? 'absent'
          : base?.value == null || base.invalid
            ? 'unknown'
            : s === 'base'
              ? 'expected'
              : value.value === base.value
                ? 'same'
                : 'different'
    return (
      <div className={'df-node ' + status}>
        <div className="df-flex">
          <b>{rule}</b>
          <span className="df-state">
            {
              {
                same: '一致',
                different: '偏离',
                absent: value ? '未取到值' : '未提供',
                invalid: '待核',
                expected: '核对基准',
                unknown: '待核',
              }[status]
            }
          </span>
        </div>
        {value?.error ? (
          <strong>{value.error}</strong>
        ) : (
          <strong className="df-raw">{display(value?.raw)}</strong>
        )}
        {value?.invalid && <small>原值不符合字段规则</small>}
        {value?.value != null && value.raw !== value.value && <small>规范值 {display(value.value)}</small>}
        {location && (
          <small>
            {location}
            {sheet ? ' · ' + sheet : ''}
          </small>
        )}
        {field && (
          <small>
            {field}
            {line ? ' · 第 ' + line + ' 行' : value?.lines?.length ? ' · 行 ' + value.lines.join(' / ') : ''}
          </small>
        )}
      </div>
    )
  }
  const target = facts.items.find((v) => v.ref === r.ref)!
  return (
    <div className="df-path">
      <div className="df-flex">
        <b>{keyLabel(target.key)}</b>
        {target.currency && <span>{target.currency}</span>}
        <b>
          {r.field}
          {column.right !== r.field ? ' / ' + column.right : ''}
        </b>
        <small>
          {column.label} · {column.required ? '必填' : '允许空值'}
        </small>
        <span className="df-gap" />
        <small>{r.ref}</small>
      </div>
      {r.errors.length > 0 && <div className="df-issue">{r.errors.join('　')}</div>}
      <div className="df-tree">
        {step('base', base)}
        <div className="df-branches">
          <div>
            {step('source', r.cells.source)}
            <ArrowRight size={16} />
            {step('built', r.cells.built)}
            <ArrowRight size={16} />
            {step('left', r.left, r.ll)}
          </div>
          <div>
            {step('ledger', r.cells.ledger)}
            <span />
            {facts.run.scheme === '历史报送' ? step('before', r.cells.before) : <span />}
            {facts.run.scheme === '历史报送' ? <ArrowRight size={16} /> : <span />}
            {step('right', r.right, r.rl)}
          </div>
        </div>
      </div>
      <div className="df-clues">
        <strong>{r.state}</strong>
        {r.steps.map((s) => (
          <span key={s}>{s}</span>
        ))}
        {r.signals.map((s) => (
          <span key={s}>{s}</span>
        ))}
        {!r.errors.length && !r.signals.length && !r.steps.length && (
          <small>可定位偏离侧，仍需核实来源、加工版本或调整记录。</small>
        )}
      </div>
    </div>
  )
}

export function EvidenceGrid({ trace, facts }: { trace: Trace; facts: Facts }) {
  const [filter, choose] = useState(trace.blocked && trace.counts[names[3]] ? names[3] : '')
  const [word, type] = useState('')
  const [offset, select] = useState(0)
  const [field, limit] = useState('')
  const namesByKey = new Map(facts.items.map((v) => [v.ref, keyLabel(v.key)]))
  const list = trace.records.filter(
    (r) =>
      (!filter || filter === r.state) &&
      (!field || r.field === field) &&
      [
        namesByKey.get(r.ref),
        r.ref,
        r.field,
        r.left.raw,
        r.right.raw,
        ...Object.values(r.cells).map((c) => c.raw),
        ...r.errors,
        ...r.signals,
        ...r.steps,
      ]
        .join(' ')
        .toLowerCase()
        .includes(word.trim().toLowerCase()),
  )
  const size = 6
  const begin = Math.floor(offset / size) * size
  const item = list[offset]
  return (
    <div className="df-inspect">
      <div className="df-flex">
        <div className="df-tabs">
          {['', ...names, ...(trace.counts['两侧符合应报'] ? ['两侧符合应报'] : [])].map((s) => (
            <button
              key={s}
              aria-pressed={filter === s}
              disabled={!!s && !trace.counts[s]}
              onClick={() => {
                choose(s)
                select(0)
              }}
            >
              {s || '全部'} {s ? trace.counts[s] || 0 : trace.records.length}
            </button>
          ))}
        </div>
        <span className="df-gap" />
        <select
          aria-label="按核查字段筛选"
          value={field}
          onChange={(e) => {
            limit(e.target.value)
            select(0)
          }}
        >
          <option value="">全部字段</option>
          {trace.columns.map((c) => (
            <option key={c.left}>{c.left}</option>
          ))}
        </select>
        <label className="dl-search">
          <Search size={14} />
          <input
            placeholder="键值、原值或线索"
            value={word}
            onChange={(e) => {
              type(e.target.value)
              select(0)
            }}
          />
        </label>
      </div>
      {!trace.coverage.full && (
        <div className="df-issue">
          调查项共 {trace.coverage.changes} 处待核字段，当前核查 {trace.records.length} 处。
          {trace.coverage.uncoveredKeys > 0 && (
            <span>另有 {trace.coverage.uncoveredKeys} 个业务键未覆盖。</span>
          )}
          {trace.coverage.other && <span>另有金额差异或规则异常。</span>}
          其余事项须另补依据。
        </div>
      )}
      <div className="df-pick-list">
        <div className="df-table">
          <div className="df-table-head">
            {['业务键', '核查字段', '本次', '独立应报', '基准', '定位'].map((k) => (
              <span key={k}>{k}</span>
            ))}
          </div>
          {list.slice(begin, begin + size).map((r, i) => (
            <button key={begin + i} aria-pressed={i + begin === offset} onClick={() => select(i + begin)}>
              {[
                namesByKey.get(r.ref),
                r.field,
                display(r.left.raw),
                display(r.cells.base?.raw),
                display(r.right.raw),
                r.state,
              ].map((v, j) => (
                <span
                  key={j}
                  title={v}
                  className={
                    (j === 2 && r.current) || (j === 4 && r.historical) ? 'off' : j === 3 ? 'basis' : ''
                  }
                >
                  {v}
                </span>
              ))}
            </button>
          ))}
        </div>
        {!list.length && <p>当前筛选未命中已核查字段。</p>}
      </div>
      <div className="df-flex df-pages">
        <small>
          {list.length ? '第 ' + (offset + 1) + ' / ' + list.length + ' 处，选择行查看各环节取值。' : '0 处'}
        </small>
        <span className="df-gap" />
        <button className="link" disabled={!offset} onClick={() => select(offset - 1)}>
          <ArrowLeft size={14} />
          上一处
        </button>
        <button className="link" disabled={offset >= list.length - 1} onClick={() => select(offset + 1)}>
          下一处
          <ArrowRight size={14} />
        </button>
      </div>
      {item && <EvidencePath r={item} trace={trace} facts={facts} />}
      {trace.shared && <small>多个环节来自同一文件，须另核实各列来源和独立性。</small>}
      {trace.sources.map((s) => (
        <details key={s.stage} className="df-reference">
          <summary>
            {s.role} · {s.name}
            {s.config.source.sheet ? ' / ' + s.config.source.sheet : ''}　已定位 {s.filled} /{' '}
            {trace.records.length} 处
          </summary>
          <p>{s.config.basis}</p>
          <small>
            读取 {s.stats.read} 行 · 其他日期 {s.stats.otherDay} 行 · 其他币种 {s.stats.otherCurrency} 行 ·
            缺键 {s.stats.blank} 行
          </small>
          <small>
            业务键 {s.config.keys.join(' + ')} · 报告日 {s.config.day}
            {s.config.currency ? ' · 币种 ' + s.config.currency : ''}
          </small>
          <small>{trace.columns.map((c, i) => c.left + ' ← ' + s.config.columns[i]).join('　')}</small>
          <small>SHA-256 {s.sha}</small>
        </details>
      ))}
    </div>
  )
}

export default function FieldEvidence({
  trace,
  facts,
  remove,
}: {
  trace?: Trace
  facts: Facts
  remove?: () => void
}) {
  const [open, set] = useState(false)
  const [ack, confirm] = useState(false)
  if (!trace) return null
  return (
    <section className="df-summary">
      <div className="df-flex">
        <Waypoints size={16} />
        <b>字段核查</b>
        <span>
          {trace.keys} 个业务键 · {trace.records.length} 处取值
        </span>
        {!trace.coverage.full && <strong>部分核查</strong>}
        {Object.entries(trace.counts).map(([k, n]) => (
          <span key={k}>
            {k} {n}
          </span>
        ))}
        <span className="df-gap" />
        <button className="link" onClick={() => set(true)}>
          <FileSearch2 size={14} />
          查看字段证据
        </button>
        {remove && (
          <button className="link" onClick={() => confirm(!ack)}>
            <Link2 size={14} />
            {ack ? '取消' : '解除字段引用'}
          </button>
        )}
      </div>
      {ack && remove && (
        <div className="df-flex">
          <small>当前编制稿将移除全部环节的匹配结果，保留项目原件和已存版本。</small>
          <button className="link" onClick={remove}>
            <Check size={14} />
            确认解除字段引用
          </button>
        </div>
      )}
      {open && (
        <Overlay
          size="dl-pop df-pop"
          onClose={() => set(false)}
          title={
            <>
              <Waypoints size={18} />
              字段证据 · {facts.run.date}
            </>
          }
          footer={
            <button className="secondary" onClick={() => set(false)}>
              返回调查
            </button>
          }
        >
          <div className="dl-body">
            <EvidenceGrid trace={trace} facts={facts} />
          </div>
        </Overlay>
      )}
    </section>
  )
}
