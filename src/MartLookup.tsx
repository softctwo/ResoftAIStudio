import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  ChevronRight,
  Database,
  FileSpreadsheet,
  Route,
  ShieldCheck,
} from 'lucide-react'
import { saveBlob } from './domain'
import { display, layers, num, roleNames, scopeLabel, type LookupPlan, type LookupAnswer } from './mart'

type Props = {
  plan: LookupPlan
  answer?: LookupAnswer
  back: () => void
  run: () => void
  test: () => void
}

function download(content: string) {
  saveBlob(
    new Blob([Uint8Array.from(atob(content), (c) => c.charCodeAt(0))], {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    }),
    '跨层追查-内部核对.xlsx',
  )
}

function ReadPath({ plan: p, answer: r }: Pick<Props, 'plan' | 'answer'>) {
  const [index, select] = useState(0)
  const selected = p.bindings[index]
  const columns = { ...selected.scope, ...selected.fields }
  const names = { ...roleNames, ...Object.fromEntries(p.options.extra.map((v, i) => ['x' + (i + 1), v])) }
  return (
    <div className="mt-lookup-path">
      <div className="mt-lookup-links" aria-label="取数视图">
        {p.bindings.map((v, i) => {
          const block = r?.evidence[i]
          return (
            <button type="button" aria-pressed={i === index} key={v.id} onClick={() => select(i)}>
              <small>{layers[v.layer]}</small>
              <strong>{v.label}</strong>
              {block ? (
                <b className={block.rows.length ? '' : 'quiet'}>
                  {block.rows.length ? num(block.rows.length) + ' 笔' : '未命中'}
                </b>
              ) : (
                <code>{v.fields.key}</code>
              )}
            </button>
          )
        })}
      </div>
      <details open={!r} key={r ? 'answer' : 'plan'}>
        <summary>
          <Database size={14} /> {selected.table} · 查看字段与只读 SQL
        </summary>
        <div className="mt-tags">
          {Object.entries(columns).map(([k, v]) => (
            <span key={k}>
              {names[k]} · {v}
              {k === 'value' ? '（' + selected.unit + '）' : ''}
            </span>
          ))}
        </div>
        <pre>{selected.sql}</pre>
        {r && <small>两次取数一致 · {r.evidence[index].digest.slice(0, 16)}</small>}
      </details>
    </div>
  )
}

function Records({ answer: r }: { answer: LookupAnswer }) {
  return (
    <div className="mt-lookup-rows">
      <div className="mt-heading">
        <h3>各层原值</h3>
        <small>
          {r.issues.some((i) => i.check.startsWith('DIFF.'))
            ? '橙色标出同一组合键的差异字段'
            : '保留重复行'}{' '}
          · 按原币种统一金额单位
        </small>
      </div>
      <div className="mt-table">
        <table>
          <thead>
            <tr>
              <th>视图 · 行号</th>
              {r.labels.map((label, i) => (
                <th key={i}>{label}</th>
              ))}
              <th>原单位</th>
              <th>折合元</th>
            </tr>
          </thead>
          <tbody>
            {r.evidence.flatMap((b) =>
              b.rows.map((x, n) => (
                <tr key={b.id + ':' + n}>
                  <td>
                    <strong>{x.ref}</strong>
                    <small>{layers[b.layer]}</small>
                  </td>
                  {x.values.map((v, i) => (
                    <td
                      key={i}
                      className={x.changed.includes(i) ? 'mt-path-difference' : undefined}
                      title={x.changed.includes(i) ? '同一组合键的跨层差异' : undefined}
                    >
                      {v == null || v === '' ? <span className="mt-missing">{display(v)}</span> : v}
                    </td>
                  ))}
                  <td>{b.unit}</td>
                  <td>{x.yuan ?? <span className="mt-bad">无效金额</span>}</td>
                </tr>
              )),
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function Differences({ answer: r }: { answer: LookupAnswer }) {
  const [stage, choose] = useState('')
  const found = stage ? r.issues.filter((i) => i.stage === stage) : r.issues
  return (
    <div className="mt-lookup-issues">
      <div className="mt-heading">
        <h3>差异与复核 · {num(found.length)} 项</h3>
        <select aria-label="筛选追查环节" value={stage} onChange={(e) => choose(e.target.value)}>
          <option value="">全部环节</option>
          {[...new Set(r.issues.map((i) => i.stage))].map((s) => (
            <option key={s} value={s}>
              {r.stages[s]}
            </option>
          ))}
        </select>
      </div>
      <div className="mt-table">
        <table>
          <thead>
            <tr>
              <th>环节 / 定位</th>
              <th>字段</th>
              <th>发现</th>
              <th>预期</th>
              <th>实际</th>
              <th>差额</th>
            </tr>
          </thead>
          <tbody>
            {found.map((x, i) => (
              <tr key={stage + '-' + i}>
                <td>
                  {r.stages[x.stage]}
                  <small>{x.ref || x.key}</small>
                </td>
                <td>{x.field}</td>
                <td>
                  <details>
                    <summary>{x.reason}</summary>
                    <small>
                      {x.key}
                      <br />
                      {x.advice}
                    </small>
                  </details>
                </td>
                <td>{display(x.expected)}</td>
                <td>{display(x.actual)}</td>
                <td>{x.delta || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default function MartLookup({ plan: p, answer: r, back, run, test }: Props) {
  const start = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    start.current?.focus({ preventScroll: true })
    if (
      start.current &&
      (start.current.getBoundingClientRect().top < 55 ||
        start.current.getBoundingClientRect().bottom > window.innerHeight - 160)
    )
      start.current.scrollIntoView({ block: 'center' })
  }, [r])
  return (
    <section className="mt-lookup">
      <div className="mt-heading">
        <div className="mt-line">
          <button className="link" onClick={back}>
            <ArrowLeft size={15} />
            返回问数
          </button>
          <ChevronRight size={14} />
          <h3 ref={start} tabIndex={-1}>
            <Route size={17} />
            跨层追查 <code>{p.key}</code>
          </h3>
        </div>
        <div className="mt-line">
          {r && (
            <button className="secondary" onClick={() => download(r.workbook)}>
              <FileSpreadsheet size={15} />
              下载追查底稿
            </button>
          )}
          <button className="link" onClick={test}>
            配置联测
            <ArrowRight size={14} />
          </button>
        </div>
      </div>
      <div className="mt-lookup-scope">
        <span>{scopeLabel(p.scope)}</span>
        <span>{p.options.combine === 'sum' ? '同键分路求和' : '多路并集'}</span>
        <span>{p.bindings.length} 个视图</span>
        {r && (
          <span className="mt-verified">
            <CheckCircle2 size={14} />
            复读一致
          </span>
        )}
      </div>
      {r && (
        <div className={'mt-lookup-result ' + (r.issues.length ? 'review' : !r.total ? 'empty' : '')}>
          <strong>
            {r.issues.length ? '优先核实 · ' : ''}
            {r.outcome}
            {!!r.issues.length && (
              <span className="mt-path-first">
                {' '}
                · {r.issues[0].field}
                {' · '}
                {r.issues[0].check.startsWith('DIFF.') ? (
                  <>
                    {display(r.issues[0].expected)} → {display(r.issues[0].actual)}
                  </>
                ) : (
                  r.issues[0].reason
                )}
              </span>
            )}
          </strong>
          <span>
            命中 {num(r.total)} 笔 · 待核 {num(r.issues.length)} 项
          </span>
          <p>{r.advice}</p>
        </div>
      )}
      <ReadPath plan={p} answer={r} />
      {r ? (
        <>
          {r.total > 0 && <Records answer={r} />}
          {r.issues.length > 0 && <Differences answer={r} />}
          <small>
            结果指纹 {r.digest.slice(0, 16)}　{p.notice} 底稿含业务原值，仅限项目内部使用。
          </small>
        </>
      ) : (
        <section className="mt-lookup-confirm">
          <div>
            <strong>按完整业务键逐层定位</strong>
            <p>
              沿用联测字段与单位。仅使用上方的报告日、机构、批次和业务键，其他筛选条件不带入。每个视图最多{' '}
              {p.limit} 笔，整体最多 300 笔、2 MiB，超限停止。
            </p>
            <small>{p.notice}</small>
          </div>
          <button className="primary" onClick={run}>
            <ShieldCheck size={16} />
            确认只读追查
          </button>
        </section>
      )}
    </section>
  )
}
