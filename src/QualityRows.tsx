import { QualityTrace } from './QualityTrace'
import { SinglePosition } from './QualitySingle'
import { WireLocate } from './QualityWire'
import { compound, triggers } from './trigger-fields'
import { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, ScanSearch, Search } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { count } from './batch'
import { qa, type Detail, type Page, type Inspection, type Snapshot, type Hit } from './quality'

function showValue(value: string) {
  return !value
    ? '∅'
    : value.trim() !== value || /[\u200b-\u200f\ufeff]/.test(value)
      ? JSON.stringify(value).replace(/[\u200b-\u200f\ufeff]/g, (c) => '\\u' + c.charCodeAt(0).toString(16))
      : value
}

function Reading({ item, field, target }: { item?: Snapshot | null; field: string; target: string }) {
  const d = item?.decision
  if (!d) return null
  const term = Object.hasOwn(d.terms, field) ? d.terms[field] : ''
  if (field !== target && !term) return null
  return (
    <small
      className={
        'qa-reading' +
        (field === target ? (d.failed === null ? ' skipped' : d.failed ? ' failed' : ' passed') : '')
      }
    >
      {field === target ? d.label + ' · ' + d.target : term}
    </small>
  )
}

export function Inspect({
  project,
  run,
  hit,
  close,
}: {
  project: string
  run: Detail
  hit: Pick<Hit, 'rule' | 'reason' | 'change'> & { id?: number; identity?: string; conditionLine?: number }
  close: () => void
}) {
  const [data, show] = useState<Inspection>()
  const [error, fail] = useState('')
  const [only, toggle] = useState(false)
  const rule = run.config.plan.rules.find((r) => r.id === hit.rule)!
  useEffect(() => {
    qa<Inspection>(project, 'inspect', {
      id: run.id,
      ...(hit.conditionLine ? { condition: hit.rule, line: hit.conditionLine } : { hit: hit.id }),
    })
      .then(show)
      .catch((e) => fail(e.message))
  }, [project, run.id, hit.id, hit.rule, hit.conditionLine])
  const current = data?.current,
    previous = data?.previous
  const identity = current?.identity || previous?.identity || hit.identity
  const refs = triggers(rule)
  const except = compound(rule.check)
    ? rule.arg
        .split('!')[1]
        ?.split('&')
        .map((v) => v.split('=')[0])
    : undefined
  const fields = run.config.headers.filter(
    (k) => !only || current?.values[k] !== previous?.values[k] || k === rule.field || refs.includes(k),
  )
  return (
    <Overlay
      size="qa-suggest"
      title={
        <>
          <ScanSearch size={19} />
          原始记录核验
        </>
      }
      onClose={close}
    >
      <div className="qa qa-stack">
        <div className="qa-bar">
          <b>
            {hit.rule}　{rule.message}
          </b>
          <span className="qa-chip">{data?.condition || hit.change}</span>
        </div>
        <p className="qa-note">
          {rule.field}　·　{hit.reason}
          {data?.held && '　·　历史异常尚未重验'}
        </p>
        {error ? (
          <div className="form-error">{error}</div>
        ) : !data ? (
          <Spinner />
        ) : (
          <>
            <div className="qa-bar">
              <b>{identity ? JSON.parse(identity).join(' / ') : '业务键未对齐'}</b>
              {(current?.origin || previous?.origin) && (hit.conditionLine || hit.id) && (
                <QualityTrace
                  project={project}
                  id={run.id}
                  target={rule.field}
                  selection={
                    hit.conditionLine ? { condition: rule.id, line: hit.conditionLine } : { hit: hit.id! }
                  }
                />
              )}
              {previous?.wire && (
                <WireLocate
                  key={'prior' + previous.line}
                  project={project}
                  wire={previous.wire}
                  row={previous.line}
                  name={rule.field}
                  version="上轮"
                />
              )}
              {current?.wire && (
                <WireLocate
                  key={'current' + current.line}
                  project={project}
                  wire={current.wire}
                  row={current.line}
                  name={rule.field}
                  version="本轮"
                />
              )}
              {current && previous && (
                <label className="qa-consent">
                  <input type="checkbox" checked={only} onChange={(e) => toggle(e.target.checked)} />
                  只看变化和检查字段
                </label>
              )}
            </div>
            <div className="qa-scroll">
              <table className="qa-inspect">
                <thead>
                  <tr>
                    <th>字段</th>
                    {run.parent && (
                      <th>
                        {previous
                          ? (previous.wire?.record || run.config.single?.method === 'xml'
                              ? '上轮 · 记录 '
                              : '上轮 · 源行 ') + previous.line
                          : '上轮无对应记录'}
                      </th>
                    )}
                    <th>
                      {current
                        ? (current.wire?.record || run.config.single?.method === 'xml'
                            ? '本轮 · 记录 '
                            : '本轮 · 源行 ') + current.line
                        : '本轮无对应记录'}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {fields.map((k) => (
                    <tr key={k} className={rule.field === k ? 'qa-target' : ''}>
                      <td>
                        {k} {run.config.plan.keys.includes(k) && <small>业务键</small>}
                        {refs.includes(k) && <small>{except?.includes(k) ? '例外字段' : '触发字段'}</small>}
                      </td>
                      {run.parent && (
                        <td>
                          <span>{previous ? showValue(previous.values[k]) : '—'}</span>
                          <Reading item={previous} field={k} target={rule.field} />
                          <SinglePosition original={previous?.original} field={k} />
                        </td>
                      )}
                      <td
                        className={
                          current && previous && current.values[k] !== previous.values[k] ? 'qa-diff' : ''
                        }
                      >
                        <span>{current ? showValue(current.values[k]) : '—'}</span>
                        <Reading item={current} field={k} target={rule.field} />
                        <SinglePosition original={current?.original} field={k} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <small>
              {(current?.original || previous?.original) && (
                <>下方注明字段在原件中的位置，原文中的空格用 ␠ 标识。</>
              )}
              空单元格显示为 ∅。首尾空白加引号标记。改变列顺序不会影响按名称比对。记录仅在当前项目内可查。
            </small>
          </>
        )}
      </div>
    </Overlay>
  )
}
export function EvidenceRows({
  project,
  run,
  rule,
  change,
  setRule,
  setChange,
}: {
  project: string
  run: Detail
  rule: string
  change: string
  setRule: (v: string) => void
  setChange: (v: string) => void
}) {
  const [q, search] = useState('')
  const [page, turn] = useState(1)
  const [result, display] = useState<Page>()
  const [error, fail] = useState('')
  const [hit, inspect] = useState<Hit>()
  const [current, toggle] = useState(false)
  useEffect(() => {
    let alive = true
    display(undefined)
    fail('')
    const timer = setTimeout(
      () =>
        qa<Page>(project, 'rows', { id: run.id, page, rule, change, q, current })
          .then((r) => {
            if (alive) display(r)
          })
          .catch((e) => {
            if (alive) fail(e.message)
          }),
      q ? 250 : 0,
    )
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [run.id, project, rule, change, q, page, current])
  const pages = Math.max(1, Math.ceil((result?.total || 0) / (result?.size || 25)))
  return (
    <div className="qa-stack">
      <div className="qa-line qa-filter">
        <select
          aria-label="按规则筛选"
          value={rule}
          onChange={(e) => {
            setRule(e.target.value)
            turn(1)
          }}
        >
          <option value="">全部规则</option>
          {run.config.plan.rules.map((r) => (
            <option value={r.id} key={r.id}>
              {r.id} · {r.field}
            </option>
          ))}
        </select>
        <select
          aria-label="按复测变化筛选"
          value={change}
          onChange={(e) => {
            setChange(e.target.value)
            toggle(false)
            turn(1)
          }}
        >
          <option value="">全部变化</option>
          {Object.entries(run.summary!.changes).map(([k, v]) => (
            <option key={k} value={k}>
              {k} · {count(v)}
            </option>
          ))}
        </select>
        <div className="qa-search">
          <Search size={14} />
          <input
            placeholder="业务键、触发值或行号"
            value={q}
            onChange={(e) => {
              search(e.target.value)
              turn(1)
            }}
          />
        </div>
        {run.parent && (
          <label className="qa-consent">
            <input
              type="checkbox"
              checked={current}
              onChange={(e) => {
                toggle(e.target.checked)
                setChange('')
                turn(1)
              }}
            />
            仅本轮异常
          </label>
        )}
      </div>
      {error ? (
        <div className="form-error">{error}</div>
      ) : !result ? (
        <Spinner />
      ) : !result.total ? (
        <p className="qa-nothing">没有匹配的记录</p>
      ) : (
        <>
          <div className="qa-scroll">
            <table className="qa-hits">
              <thead>
                <tr>
                  <th>规则</th>
                  <th>业务键</th>
                  <th>变化</th>
                  <th>异常源行</th>
                  <th>触发值摘要</th>
                  <th>检查要求</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {result.items.map((row) => (
                  <tr key={row.id}>
                    <td>{row.rule}</td>
                    <td>{row.identity ? JSON.parse(row.identity).join(' / ') : '未对齐'}</td>
                    <td>
                      <span
                        className={
                          'qa-tag ' + (row.change === '本轮未检出' ? 'ok' : row.line ? 'bad' : 'watch')
                        }
                      >
                        {row.change}
                      </span>
                    </td>
                    <td>{row.line ? '本轮 ' + row.line : '上轮 ' + row.prior}</td>
                    <td>
                      <span className="qa-cut" title={row.actual}>
                        {row.actual || '∅'}
                      </span>
                    </td>
                    <td>{row.reason}</td>
                    <td>
                      <button className="link" onClick={() => inspect(row)}>
                        核验源行
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="qa-bar">
            <small>
              共 {count(result.total)} 项　·　每页 {result.size} 项。无本轮异常时显示上轮触发值。
            </small>
            <div className="qa-line">
              <button
                className="icon-btn"
                aria-label="上一页"
                disabled={page === 1}
                onClick={() => turn(page - 1)}
              >
                <ChevronLeft size={15} />
              </button>
              {page} / {pages}
              <button
                className="icon-btn"
                aria-label="下一页"
                disabled={page === pages}
                onClick={() => turn(page + 1)}
              >
                <ChevronRight size={15} />
              </button>
            </div>
          </div>
        </>
      )}
      {hit && <Inspect project={project} run={run} hit={hit} close={() => inspect(undefined)} />}
    </div>
  )
}
