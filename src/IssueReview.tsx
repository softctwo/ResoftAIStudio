import { useState } from 'react'
import { ChevronDown, ChevronLeft, ChevronRight, AlertCircle } from 'lucide-react'
import type { Match, Plan, Review, Code } from './issues'

export function IssueReview({
  plan,
  match,
  accept,
  toggle,
  recalculate,
  busy,
  onDirty,
}: {
  plan: Plan
  match: Match
  accept: number[]
  toggle: (line: number) => void
  recalculate: (rules: Code[]) => void
  busy: boolean
  onDirty: (value: boolean) => void
}) {
  const { stats, rows, codes } = plan
  const [group, scope] = useState(stats['错误'] ? '错误' : stats['待核对'] ? '待核对' : '')
  const [page, to] = useState(0)
  const [choices, set] = useState(codes)
  const dirty = choices.some((c, i) => c.value !== codes[i].value)
  const filtered = rows.filter((r) => !group || r.action === group)
  const size = 20
  const missing = codes.some((c) => !c.value)
  return (
    <>
      {!!codes.length && (
        <details className="ix-block" open={missing || undefined}>
          <summary>
            值转换 · {codes.length} 种外部取值 {missing ? ' · 有未识别的取值' : ' · 查看转换明细'}
          </summary>
          <div className="ix-codes">
            {choices.map(({ key, raw, value, count }, i) => (
              <label key={i}>
                <span>
                  {match.fields.find((f) => f.key === key)?.label}　{raw} × {count}
                </span>
                <select
                  disabled={busy}
                  aria-label={'转换 ' + raw}
                  value={value}
                  onChange={(e) => {
                    const updated = choices.map((c, n) =>
                      n !== i ? c : { ...c, custom: true, value: e.target.value },
                    )
                    set(updated)
                    onDirty(updated.some((c, n) => c.value !== codes[n].value))
                  }}
                >
                  <option value="" disabled>
                    请选择标准值
                  </option>
                  {Object.keys(match.options[key]).map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          <button
            className="secondary"
            disabled={!dirty || busy}
            onClick={() => recalculate(choices.filter((c) => c.custom && c.value))}
          >
            应用转换并重新预检
          </button>
        </details>
      )}
      <div className="ix-tabs" role="group" aria-label="预检结果">
        {['', '新增', '更新', '待核对', '不变', '错误'].map((v) => (
          <button
            key={v}
            disabled={v !== '' && !stats[v]}
            aria-pressed={v === group}
            onClick={() => {
              scope(v)
              to(0)
            }}
          >
            {v || '全部'} <b>{v ? stats[v] || 0 : rows.length}</b>
          </button>
        ))}
      </div>
      {dirty ? (
        <div className="ix-hint">转换规则已更改，请先应用并重新预检。</div>
      ) : stats['错误'] ? (
        <div className="ix-hint">
          有 {stats['错误']} 条记录需要修订。可调整值转换或返回修改列对应，错误消除后才能整表写入。
        </div>
      ) : stats['待核对'] ? (
        <div className="ix-hint">
          待核对行默认跳过。展开记录对照本地值与文件值，确认后只采纳外部有变动的字段。原始证据始终保留。
        </div>
      ) : null}
      <div className="ix-rows">
        {filtered.slice(page * size, page * size + size).map((r) => (
          <IssueRow
            key={r.line}
            row={r}
            disabled={busy || dirty}
            selected={accept.includes(r.line)}
            toggle={() => toggle(r.line)}
          />
        ))}
      </div>
      {filtered.length > size && (
        <div className="ix-line ix-end">
          <button className="icon-btn" aria-label="预检上一页" disabled={!page} onClick={() => to(page - 1)}>
            <ChevronLeft size={17} />
          </button>
          {page + 1} / {Math.ceil(filtered.length / size)}
          <button
            className="icon-btn"
            aria-label="预检下一页"
            disabled={(page + 1) * size >= filtered.length}
            onClick={() => to(page + 1)}
          >
            <ChevronRight size={17} />
          </button>
        </div>
      )}
    </>
  )
}

function IssueRow({
  row: r,
  toggle,
  selected,
  disabled,
}: {
  row: Review
  toggle: () => void
  selected: boolean
  disabled: boolean
}) {
  const content = (
    <>
      <small>第 {r.line} 行</small>
      <em data-action={r.action}>{r.action}</em>
      <div>
        <b>
          {r.external || '无编号'}　{r.title || '无标题'}
        </b>
        <p>{[r.category, r.owner, r.status].filter(Boolean).join(' · ')}</p>
        {!!r.errors.length && <span className="ix-risk">{r.errors.join('，')}</span>}
        {!!r.risks.length && (
          <span className="ix-risk">
            <AlertCircle size={13} />
            {r.risks.join('，')}
          </span>
        )}
      </div>
      {selected && <strong>将采纳</strong>}
      {!!r.changes.length && <ChevronDown size={15} />}
    </>
  )
  if (!r.changes.length) return <div className="ix-row">{content}</div>
  return (
    <details>
      <summary className="ix-row">{content}</summary>
      <div className="ix-change">
        <div>
          <b>变更字段</b>
          <b>上次外部值</b>
          <b>当前台账</b>
          <b>本次文件</b>
        </div>
        {r.changes.map((c) => (
          <div key={c.field}>
            <b>{c.field}</b>
            <span>{c.before || '—'}</span>
            <span>{c.local || '—'}</span>
            <strong>{c.after}</strong>
          </div>
        ))}
        {r.action === '待核对' && (
          <label className="ix-check">
            <input type="checkbox" checked={selected} onChange={toggle} disabled={disabled} />
            已核对编号及内容，采纳第 {r.line} 行变更
          </label>
        )}
      </div>
    </details>
  )
}
