import { useEffect, useState } from 'react'
import { ArrowUpRight, ChevronLeft, ChevronRight, ShieldCheck, Sparkles } from 'lucide-react'
import { useAccess } from './Access'
import { Spinner } from './common'
import { count } from './batch'
import { qa, type Detail, type Hit } from './quality'
import { Inspect } from './QualityRows'
import { formatTime } from './domain'
import type { Counsel, Dispatch, Subset } from './govern'

const labels: Record<string, string> = {
  passed: '通过',
  persisting: '仍异常',
  missing: '未对应',
  skipped: '跳过',
  unknown: '键不明',
  moved: '换组',
}
export function Coverage({ proof: p }: Pick<Dispatch, 'proof'>) {
  const first = p.revision === p.latest
  return (
    <section className="gv-proof">
      <div className="qa-bar">
        <b>
          <ShieldCheck size={16} />
          原业务键核验
        </b>
        <span className={'qa-tag ' + (p.eligible ? 'ok' : 'watch')}>
          {p.eligible ? '满足核验条件' : '暂不可核验'}
        </span>
      </div>
      <p>
        第 {p.revision} 轮分派 {count(p.initial)} 笔　·　第 {p.latest} 轮同组异常 {count(p.live)} 笔
      </p>
      {p.added > 0 && (
        <small>
          整改中新增 {count(p.added)} 笔，按业务键去重后共核对 {count(p.total)} 笔，涉及 {p.rounds} 轮。
        </small>
      )}
      {!first && (
        <>
          <div className="gv-tally">
            {Object.entries(labels).map(([k, v]) => (
              <span key={k}>
                {v}
                <b>{count(p.counts[k])}</b>
              </span>
            ))}
          </div>
          {p.counts.moved > 0 && <small>换组单独统计，仍按原始业务键判断通过情况。</small>}
        </>
      )}
      <p className={p.eligible ? 'gv-success' : 'gv-alert'}>
        {p.blocks.join('。') || '原始业务键已逐笔通过，请核实处置证据和适用口径。'}
      </p>
      {!!p.examples.length && (
        <details>
          <summary>未通过的原行示例 · {p.examples.length} 笔</summary>
          {p.examples.map((v) => (
            <p key={v.round + '-' + v.original}>
              第 {v.round} 轮原行 {v.original} →{' '}
              {v.current ? '本轮第 ' + v.current + ' 行' : '未找到唯一记录'}　
              {v.condition || labels[v.reason]}
              {v.moved ? ' · 已换组' : ''}
            </p>
          ))}
        </details>
      )}
    </section>
  )
}

export function Leads({
  data,
  project,
  model,
  visit,
}: {
  data: Dispatch
  project: string
  model?: boolean
  visit: (id: string) => void
}) {
  const [result, show] = useState(data.advice)
  const [busy, pending] = useState(false)
  const [error, fail] = useState('')
  const access = useAccess()
  const compare = async () => {
    pending(true)
    fail('')
    try {
      show(
        await qa<Counsel>(project, 'govAdvise', {
          id: data.proof.run,
          code: data.item.code,
          version: data.item.version,
          model: true,
        }),
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      pending(false)
    }
  }
  return (
    <section className="gv-leads">
      <div className="qa-bar">
        <b>
          <Sparkles size={15} />
          排查建议
        </b>
        {access.can('analysis') && model && (
          <button disabled={busy} className="link" onClick={compare}>
            {busy ? <Spinner /> : '本地模型排序'}
          </button>
        )}
      </div>
      <small>{result.mode} · 仅作排查参考</small>
      {error && <div className="form-error">{error}</div>}
      <ol>
        {result.steps.map((s) => (
          <li key={s.title}>
            <b>{s.title}</b>
            <p>{s.instruction}</p>
          </li>
        ))}
      </ol>
      {!!result.similar.length && (
        <div>
          <h3>项目内同类整改 · 已核验</h3>
          {result.similar.map((r, i) => (
            <article key={i}>
              <button className="link" onClick={() => visit(r.ticket)}>
                {r.name} · {r.rule}
                <ArrowUpRight size={13} />
              </button>
              <p>
                {r.cause}　{r.measure}
              </p>
              <small>依据 {r.reference}</small>
            </article>
          ))}
        </div>
      )}
    </section>
  )
}

export function Evidence({ data, project }: { data: Dispatch; project: string }) {
  const { item, proof } = data
  const [original, scope] = useState(!item.current)
  const [page, turn] = useState(1)
  const [subset, display] = useState<Subset>()
  const [focused, select] = useState<{ hit: Hit; run: Detail }>()
  const [error, fail] = useState('')
  const [busy, pending] = useState(false)
  useEffect(() => {
    let stale = false
    display(undefined)
    fail('')
    qa<Subset>(project, 'govRows', { id: proof.run, code: item.code, page, original })
      .then((r) => {
        if (!stale) display(r)
      })
      .catch((e) => {
        if (!stale) fail(e.message)
      })
    return () => {
      stale = true
    }
  }, [project, item.code, proof.run, page, original])
  const inspect = async (hit: Subset['items'][number]) => {
    if (!subset) return
    pending(true)
    fail('')
    try {
      const run = await qa<Detail>(project, 'detail', { id: subset.run })
      select({ run, hit: { ...hit, prior: null, id: hit.hit, rule: item.rule } })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      pending(false)
    }
  }
  return (
    <section className="qa-stack">
      <div className="qa-bar">
        <div className="qa-line">
          {[false, true].map((v) => (
            <button
              key={String(v)}
              className={v === original ? 'primary' : 'secondary'}
              disabled={busy}
              onClick={() => {
                scope(v)
                turn(1)
              }}
            >
              {v ? '分派原行' : '本轮异常'} · {count(v ? item.initial : item.current)}
            </button>
          ))}
        </div>
        <small>仅供项目内查证，请勿复制敏感字段到反馈中。</small>
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {!subset && !error ? (
        <Spinner />
      ) : (
        subset &&
        (!subset.items.length ? (
          <p>该组本轮未检出异常。切换到分派原行可查看处理前的触发记录。</p>
        ) : (
          <>
            <div className="qa-scroll">
              <table>
                <thead>
                  <tr>
                    <th>第 {subset.revision} 轮源行</th>
                    <th>业务键</th>
                    <th>被检值</th>
                    <th>变化</th>
                    <th>触发原因</th>
                    <th>取证</th>
                  </tr>
                </thead>
                <tbody>
                  {subset.items.map((v) => (
                    <tr key={v.hit}>
                      <td>{v.line}</td>
                      <td>{v.identity ? JSON.parse(v.identity).join(' / ') : '未对齐'}</td>
                      <td>{v.actual || '∅'}</td>
                      <td>{v.change}</td>
                      <td>{v.reason}</td>
                      <td>
                        <button className="link" disabled={busy} onClick={() => inspect(v)}>
                          核验源行
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="qa-line">
              <button
                aria-label="上一页"
                className="icon-btn"
                disabled={page === 1}
                onClick={() => turn(page - 1)}
              >
                <ChevronLeft size={15} />
              </button>
              {page} / {Math.ceil(subset.total / subset.size)}
              <button
                aria-label="下一页"
                className="icon-btn"
                disabled={page * subset.size >= subset.total}
                onClick={() => turn(page + 1)}
              >
                <ChevronRight size={15} />
              </button>
              <small>共 {count(subset.total)} 条</small>
            </div>
          </>
        ))
      )}
      {focused && <Inspect project={project} {...focused} close={() => select(undefined)} />}
    </section>
  )
}

export function History({ data }: { data: Dispatch }) {
  return (
    <div className="gv-log">
      {data.history.map((h) => (
        <details key={h.version}>
          <summary>
            <b>{h.event}</b> · {h.actor}　
            <small>
              {formatTime(h.at)} · 第 {h.round} 轮 · v{h.version}
            </small>
          </summary>
          <p>{h.note}</p>
          <p>
            {h.item.status}　{h.item.owner}　{h.item.due}
          </p>
          {h.item.reference && (
            <>
              <p>
                {h.item.cause}　{h.item.analysis}
              </p>
              <p>{h.item.measure}</p>
              <p>依据 {h.item.reference}</p>
            </>
          )}
          {h.item.signed && <small>核验摘要 {h.item.signed}</small>}
        </details>
      ))}
      {data.history.length === 150 && <small>仅显示最近 150 次处理记录。</small>}
    </div>
  )
}
