import { compound } from './trigger-fields'
import { useState, useEffect } from 'react'
import { ListChecks, ChevronRight, ChevronLeft, Search } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { type Batch, type BatchCondition, batchApi, count, keyLabel } from './batch'
import './batch-coverage.css'

type Row = {
  key: string[]
  reason: string
  line: number | null
  original: number | null
  origin: number | null
}
type Page = { items: Row[]; total: number }
const pending = (s: BatchCondition) => !!(s.unknown || s.holds || !s.triggered)

function Lines({ run, project, item }: { run: Batch; project: string; item: BatchCondition }) {
  const [kind, choose] = useState<'holds' | 'unknown' | 'exempt'>(
    item.holds ? 'holds' : item.unknown ? 'unknown' : 'exempt',
  )
  const [q, find] = useState('')
  const [page, go] = useState(1)
  const [result, show] = useState<Page>()
  const [error, fail] = useState('')
  const total = item[kind] || 0
  useEffect(() => {
    if (!total) return
    let active = true
    fail('')
    show(undefined)
    const timer = setTimeout(
      () => {
        batchApi<Page>(project, 'records', {
          view: 'conditions',
          id: run.id,
          rule: item.id,
          kind,
          page,
          size: 15,
          q,
        })
          .then((v) => {
            if (active) show(v)
          })
          .catch((e) => {
            if (active) fail(e.message)
          })
      },
      q ? 205 : 0,
    )
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [project, run.id, item.id, kind, total, q, page])
  const detail = run.mode === 'detail'
  return (
    <>
      {!!item.holds && (
        <p className="bt-explain">
          {Object.entries(item.reasons)
            .map(([v, n]) => v + ' ' + count(n))
            .join('　·　')}
          。
          {item.manual
            ? '按组核对或原键不唯一，请查逐笔明细，留存复核底稿。'
            : '请核实原异常的状态变化和来源，不能仅凭金额对平关单。'}
        </p>
      )}
      {!item.triggered && (
        <p className="bt-explain">本版没有触发样本。请核对筛选范围、字段选择和码值后复测。</p>
      )}
      {total > 0 && (
        <>
          <div className="bt-bar">
            {(['holds', 'unknown', 'exempt'] as const).map(
              (k) =>
                !!item[k] && (
                  <button
                    className="secondary"
                    aria-pressed={k === kind}
                    key={k}
                    onClick={() => {
                      choose(k)
                      find('')
                      go(1)
                    }}
                  >
                    {k === 'holds' ? '历史未重验' : k === 'exempt' ? '符合例外' : '触发值待核'}{' '}
                    {count(item[k] || 0)}
                  </button>
                ),
            )}
            <label>
              <Search size={15} />
              <input
                aria-label="查找条件记录"
                placeholder={detail ? '查业务键' : '查汇总维度'}
                maxLength={160}
                value={q}
                onChange={(e) => {
                  find(e.target.value)
                  go(1)
                }}
              />
            </label>
          </div>
          {error ? (
            <div className="form-error">{error}</div>
          ) : !result ? (
            <Spinner />
          ) : (
            <>
              <div className="bt-table">
                <table>
                  <thead>
                    <tr>
                      <th>{detail ? '业务主键' : '汇总维度'}</th>
                      {kind === 'holds' && <th>首次异常</th>}
                      <th>本版源行</th>
                      <th>核查原因</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.items.map((row, i) => (
                      <tr key={i}>
                        <td>{keyLabel(row.key)}</td>
                        {kind === 'holds' && (
                          <td>
                            V{row.origin} · 第 {count(row.original!)} 行
                          </td>
                        )}
                        <td>{row.line ? '第 ' + count(row.line) + ' 行' : '无唯一对应'}</td>
                        <td>{row.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!result.total && <p>没有找到对应记录</p>}
              </div>
              <div className="bt-page">
                <small>
                  共 {count(result.total)} 项　
                  {!!item.holds && !!(item.unknown || item.exempt) && '各清单可能重叠。'}
                  行号对应本次材料，详见内部底稿。
                </small>
                {result.total > 15 && (
                  <>
                    <button
                      className="icon-btn"
                      aria-label="上一页"
                      disabled={page === 1}
                      onClick={() => go(page - 1)}
                    >
                      <ChevronLeft size={14} />
                    </button>
                    {page} / {Math.ceil(result.total / 15)}
                    <button
                      className="icon-btn"
                      aria-label="下一页"
                      disabled={page >= Math.ceil(result.total / 15)}
                      onClick={() => go(page + 1)}
                    >
                      <ChevronRight size={14} />
                    </button>
                  </>
                )}
              </div>
            </>
          )}
        </>
      )}
    </>
  )
}

export function BatchCoverage({ run, project }: { run: Batch; project: string }) {
  const check = run.checks.find((c) => c.label === '条件覆盖')
  const list = run.summary.conditions || []
  const [open, view] = useState(false)
  const [rid, choose] = useState('')
  if (!check) return null
  const item = list.find((v) => v.id === rid) || list.find(pending) || list[0]
  const missing = check.status !== 'ok'
  return (
    <>
      <div className={'bt-summary ' + (missing ? 'needs-review' : '')}>
        <ListChecks size={17} />
        <strong>条件覆盖</strong>
        <span>{check.note}</span>
        {item && (
          <button type="button" className="link" onClick={() => view(true)}>
            {missing ? '核对触发范围' : '查看触发范围'} <ChevronRight size={14} />
          </button>
        )}
      </div>
      {open && item && (
        <Overlay size="bt-overlay" title="批次条件覆盖" onClose={() => view(false)}>
          <div className="bt-content">
            <div className="bt-bar">
              <b>
                {run.name} · V{run.revision}
              </b>
              {list.length > 1 && (
                <select
                  aria-label="选择批次条件规则"
                  value={item.id}
                  onChange={(e) => choose(e.target.value)}
                >
                  {list.map((s) => (
                    <option key={s.id} value={s.id}>
                      {pending(s) ? '待核 · ' : ''}
                      {s.id} · {s.field}
                    </option>
                  ))}
                </select>
              )}
            </div>
            <div className="bt-condition">
              <b>
                {item.id}　{item.field}{' '}
                {run.config.rules.some((r) => r.id === item.id && r.check === 'blank_when') ? '禁填' : '必填'}
              </b>
              <span>触发条件　{item.condition}</span>
              {run.config.rules.some((r) => r.id === item.id && compound(r.check)) && (
                <small>符合例外 {count(item.exempt || 0)} 项</small>
              )}
            </div>
            <div className="bt-numbers">
              {(
                [
                  ['实际触发', item.triggered],
                  ['未触发', item.inactive],
                  ['触发值待核', item.unknown],
                  ['历史未重验', item.holds],
                ] as const
              ).map(([label, n], i) => (
                <div key={label}>
                  <small>{label}</small>
                  <strong className={(i > 1 && n) || (!i && !n) ? 'bt-warn' : ''}>{count(n)}</strong>
                </div>
              ))}
            </div>
            <Lines key={item.id} project={project} run={run} item={item} />
            {!pending(item) && <p>系统已统计触发范围。请在规则检查中另查触发后的违规和处置记录。</p>}
          </div>
        </Overlay>
      )}
    </>
  )
}
