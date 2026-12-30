import { useEffect, useState, useRef } from 'react'
import { ArrowLeft, ArrowRight, Download, GitMerge, ShieldAlert, CheckCircle2, RefreshCw } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { count, type Material } from './batch'
import { extract, exportFile, type DeskProps, type RunHead } from './extract'
import { formatTime } from './domain'
import './extract-groups.css'
import './extract-merge.css'

type Kind = 'conflict' | 'same' | 'gap' | 'reuse' | 'all'
type Totals = { rows: number; covered: number; missing: number; reused: number; selected: number }
type Config = {
  group: string
  target: string
  version: number
  date: string
  digest: string
  rows: number
  demo: boolean
  note: string
  keys: string[]
  headers: string[]
  omitted: string[]
  parts: {
    id: string
    scene: string
    name: string
    where: string
    table: string
    file: string
    rows: number
    source: number
  }[]
  sources: {
    name: string
    columns: string[]
    rows: number
    sha: string
    spec: { header: number; sheet: string }
  }[]
}
type Job = {
  id: string
  config: Config
  created: number
  state: string
  actor: string
  step: string
  processed: number
  sha: string
  output: Material | null
  review: { actor: string; note: string; time: number }
  summary: Totals & {
    duplicate: number
    conflict: number
    affected: number
    sources: Totals[]
    counts: Partial<Record<Kind, number>>
    exclusive?: boolean
    overlaps?: { left: string; right: string; reason: string; sample: { field: string; value: string }[] }[]
    overlapKeys?: string[][]
  }
}
type Plan = { token: string; config: Config; current: Job | null }
type Row = {
  part?: number
  source: number
  line: number
  seq?: number
  pos?: number
  key?: string[]
  values: (string | null)[]
  changed?: number[]
}
type Results = { page: number; kind: Kind; total: number; size: number; items: Row[] }
type Actions = Pick<DeskProps, 'actor' | 'compare' | 'test'>
const names: Record<Kind, string> = {
  conflict: '同键不同值',
  same: '同键同值',
  reuse: '主表行多取',
  gap: '未取源行',
  all: '全部输出',
}
const kinds = Object.keys(names) as Kind[]
const ready = (v: Job) => v.state === 'blocked' || v.state === 'ready'
const active = (v: Job) => ['queued', 'running', 'stopping'].includes(v.state)

function Entries({ project, job }: { project: string; job: Job }) {
  const c = job.config,
    s = job.summary
  const [kind, choose] = useState<Kind>(() => kinds.find((k) => s.counts[k]) || 'all')
  const [page, to] = useState(1)
  const [data, set] = useState<Results>()
  const [error, fail] = useState('')
  const [retry, again] = useState(0)
  const [jump, type] = useState('')
  const hit = useRef<HTMLTableRowElement>(null)
  const [located, locate] = useState(0)
  useEffect(() => {
    if (located && data) hit.current?.scrollIntoView({ block: 'center', inline: 'nearest' })
  }, [data, located])
  useEffect(() => {
    let alive = true
    set(undefined)
    fail('')
    extract<Results>(project, 'mergeRows', { id: job.id, kind, page })
      .then((v) => {
        if (alive) set(v)
      })
      .catch((e) => {
        if (alive) fail(e.message)
      })
    return () => {
      alive = false
    }
  }, [job.id, project, kind, page, retry])
  const gap = kind === 'gap'
  const total = s.counts[kind] || 0
  const size = data?.size || 25
  const pages = Math.ceil(total / size)
  const pos = Number(jump)
  const direct = kind === 'all' && Number.isInteger(pos) && pos > 0 && pos <= total
  return (
    <>
      <div className="eg-stats em-counts">
        {kinds.map((k) => (
          <button
            key={k}
            disabled={!s.counts[k]}
            aria-pressed={k === kind}
            onClick={() => {
              choose(k)
              to(1)
              type('')
            }}
          >
            {names[k]}
            <b>{count(s.counts[k] || 0)}</b>
          </button>
        ))}
      </div>
      <div>
        <div className="eg-row em-entries">
          <h3>
            {names[kind]} · {count(total)} {gap ? '行' : '笔'}
          </h3>
          {kind === 'all' ? (
            <form
              className="eg-row"
              onSubmit={(e) => {
                e.preventDefault()
                if (direct) {
                  to(Math.ceil(pos / size))
                  locate((v) => v + 1)
                }
              }}
            >
              <input
                type="search"
                aria-label="定位合并序号"
                placeholder="合并序号"
                value={jump}
                inputMode="numeric"
                onChange={(e) => type(e.target.value)}
              />
              <button className="link" disabled={!direct}>
                定位
              </button>
            </form>
          ) : (
            <small>
              {gap
                ? '只展示绑定列，核实是否属于本次报送范围。'
                : kind === 'reuse'
                  ? '按同一原件、工作表和起始行聚集，逐笔列示。'
                  : kind === 'conflict'
                    ? '按完整业务主键聚集，标注取值不同的字段。'
                    : '同一业务主键的各列值均相同，仍需核实取数范围。'}
            </small>
          )}
          {pages > 1 && (
            <div className="eg-end eg-row">
              <button disabled={page <= 1 || !data} className="link" onClick={() => to(page - 1)}>
                上一页
              </button>
              {page} / {pages}
              <button disabled={page >= pages || !data} className="link" onClick={() => to(page + 1)}>
                下一页
              </button>
            </div>
          )}
        </div>
        {error ? (
          <p className="bw-error" role="alert">
            {error}{' '}
            <button className="link" onClick={() => again((v) => v + 1)}>
              重试
            </button>
          </p>
        ) : !data ? (
          <Spinner />
        ) : (
          <div className="eg-scroll em-details" key={kind + page}>
            <table>
              <thead>
                <tr>
                  <th>主表与原行</th>
                  {gap ? (
                    <th>已绑定来源列</th>
                  ) : (
                    <>
                      <th>场景与序号</th>
                      <th>业务主键</th>
                      {c.headers.map((h) => (
                        <th key={h}>{h}</th>
                      ))}
                    </>
                  )}
                </tr>
              </thead>
              <tbody>
                {data.items.map((r, i) => {
                  const src = c.sources[r.source]
                  const part = r.part === undefined ? null : c.parts[r.part]
                  return (
                    <tr
                      key={i}
                      ref={direct && pos === r.pos ? hit : null}
                      className={direct && pos === r.pos ? 'eg-on' : ''}
                    >
                      <td>
                        <strong>
                          主表 {r.source + 1} · 第 {count(r.line)} 行
                        </strong>
                        <small>
                          {src.name}
                          {src.spec.sheet && ' / ' + src.spec.sheet}
                        </small>
                      </td>
                      {gap ? (
                        <td>
                          <div className="em-values">
                            {r.values.map((v, j) => (
                              <span key={j}>
                                <b>{src.columns[j]}</b> {v || '（空）'}
                              </span>
                            ))}
                          </div>
                        </td>
                      ) : (
                        <>
                          <td>
                            <strong>{part?.scene}</strong>
                            <small>
                              场内 {r.seq} · 合并 {r.pos}
                            </small>
                          </td>
                          <td>
                            <code>{r.key?.join(' / ')}</code>
                          </td>
                          {r.values.map((v, j) => (
                            <td key={j} className={r.changed?.includes(j) ? 'em-diff' : ''}>
                              {v ?? '（空）'}
                            </td>
                          ))}
                        </>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  )
}

function Range({ config: c, job }: { config: Config; job?: Job }) {
  const s = job && ready(job) ? job.summary : null
  return (
    <details className="em-range" open={!s}>
      <summary>
        取数条件与主表覆盖 · {c.parts.length} 场 · {c.sources.length} 张主表
      </summary>
      <p>
        {c.note}　Mapping V{c.version} · {c.digest.slice(0, 14)}
      </p>
      <div className="eg-scroll">
        <table>
          <thead>
            <tr>
              <th>场景</th>
              <th>主表</th>
              <th>已执行取数条件</th>
              <th>输出笔数</th>
            </tr>
          </thead>
          <tbody>
            {c.parts.map((p) => (
              <tr key={p.id}>
                <td>
                  <strong>{p.scene}</strong>
                  <small>{p.name}</small>
                </td>
                <td>
                  {p.source + 1} · {p.table}
                  <small>{p.file}</small>
                </td>
                <td>
                  <code>{p.where || '全量'}</code>
                </td>
                <td>{count(p.rows)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {c.sources.map((v, i) => {
        const n = s?.sources[i]
        return (
          <div key={i}>
            <b>
              主表 {i + 1} · {v.name} {v.spec.sheet} · {count(v.rows)} 行
            </b>
            <small>
              表头第 {v.spec.header} 条 · {v.sha.slice(0, 14)}
              {n &&
                '　已取 ' +
                  count(n.covered) +
                  ' 行　未取 ' +
                  count(n.missing) +
                  ' 行　多取 ' +
                  count(n.reused) +
                  ' 行　输出 ' +
                  count(n.selected) +
                  ' 笔'}
            </small>
          </div>
        )
      })}
    </details>
  )
}

export function Merge({
  project,
  group,
  target,
  back,
  actions,
  id,
}: {
  project: string
  group?: string
  target?: string
  back: () => void
  actions?: Actions | { actor: string; investigation: true }
  id?: string
}) {
  const { can } = useAccess()
  const [plan, load] = useState<Plan>()
  const [job, show] = useState<Job>()
  const [note, write] = useState('')
  const [accepted, agree] = useState(false)
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [mode, select] = useState<'stop' | 'export' | 'review' | ''>('')
  const [retry, again] = useState(0)
  const c = job?.config || plan?.config
  const trial = actions && 'investigation' in actions
  const pending = job && active(job)
  const done = job && ready(job)
  const s = done ? job.summary : null
  const attention = !!(s?.missing || c?.omitted.length)
  const unproven = !!(s && (s.exclusive === false || s.reused))
  const doc = job?.output
  const backSafe = () => {
    if (!busy) back()
  }
  useEffect(() => {
    let alive = true
    fail('')
    if (id)
      extract<Job>(project, 'mergeRecord', { id })
        .then((v) => {
          if (alive) show(v)
        })
        .catch((e) => {
          if (alive) fail(e.message)
        })
    else
      extract<Plan>(project, 'mergePlan', { group, target })
        .then((v) => {
          if (alive) {
            load(v)
            show(v.current || undefined)
          }
        })
        .catch((e) => {
          if (alive) fail(e.message)
        })
    return () => {
      alive = false
    }
  }, [project, group, target, id, retry])
  useEffect(() => {
    if (!job || !pending || busy || error) return
    let alive = true
    const timer = window.setTimeout(() => {
      extract<Job>(project, 'mergeRecord', { id: job.id })
        .then((v) => {
          if (alive) show(v)
        })
        .catch((e) => {
          if (alive) fail(e.message)
        })
    }, 800)
    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [project, job, pending, busy, error])
  async function run(op: 'mergeBuild' | 'mergeUse' | 'mergeCancel' | 'mergeFile') {
    wait(true)
    fail('')
    try {
      const info = { id: job?.id, actor: actions?.actor, confirmed: true }
      if (op === 'mergeFile') await exportFile(project, op, info)
      else
        show(
          await extract<Job>(project, op, {
            ...info,
            group,
            target,
            note,
            acceptExceptions: accepted,
            token: op === 'mergeBuild' ? plan?.token : job?.sha,
          }),
        )
      select('')
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={id ? '追溯合并送测依据' : '跨场景核对与合并送测'}
      size="results eg-box"
      onClose={backSafe}
      footer={
        <>
          {actions && pending && can('batch') && job.state !== 'stopping' && (
            <button
              className="secondary eg-stop"
              disabled={busy}
              onClick={() => (mode === 'stop' ? run('mergeCancel') : select('stop'))}
            >
              {mode === 'stop' ? '确认停止核对' : '停止核对'}
            </button>
          )}
          {done && can('internal') && !mode && (
            <button className="secondary" disabled={busy} onClick={() => select('export')}>
              <Download size={15} />
              导出核对底稿
            </button>
          )}
          {mode && (
            <button className="secondary" disabled={busy} onClick={() => select('')}>
              取消
            </button>
          )}
          {!mode && (
            <button className="secondary" disabled={busy} onClick={backSafe}>
              <ArrowLeft size={15} />
              {id ? '返回批次依据' : pending ? '返回并后台核对' : trial ? '返回差异调查' : '返回联调组'}
            </button>
          )}
          {mode === 'export' && (
            <button className="primary" disabled={busy} onClick={() => run('mergeFile')}>
              确认内部导出
            </button>
          )}
          {actions && can('batch') && plan && !pending && !done && (
            <button className="primary" disabled={busy} onClick={() => run('mergeBuild')}>
              核对主键与覆盖
            </button>
          )}
          {actions && can('batch') && job?.state === 'ready' && !doc && !mode && (
            <button className="primary" onClick={() => select('review')}>
              复核送测范围
            </button>
          )}
          {mode === 'review' && (
            <button
              className="primary"
              disabled={busy || !note.trim() || (attention && !accepted)}
              onClick={() => run('mergeUse')}
            >
              生成合并送测材料
            </button>
          )}
          {doc && trial && !mode && (
            <button className="primary" onClick={backSafe}>
              返回调查并核实产出
              <ArrowRight size={14} />
            </button>
          )}
          {doc && actions && !('investigation' in actions) && can('batch') && c && !mode && (
            <>
              <button className="secondary" onClick={() => actions.test(doc)}>
                单表测试
              </button>
              <button
                className="primary"
                onClick={() =>
                  actions.compare({
                    left: doc,
                    date: c.date,
                    name: ('合并 · ' + c.target + ' · ' + c.date).slice(0, 90),
                    extractId: '',
                  })
                }
              >
                比对历史报送
                <ArrowRight size={15} />
              </button>
            </>
          )}
        </>
      }
    >
      <section className="eg-review em-body">
        {error && (
          <div className="bw-error" role="alert">
            {error}{' '}
            <button className="link" disabled={busy} onClick={() => again((n) => n + 1)}>
              <RefreshCw size={14} />
              刷新核对
            </button>
          </div>
        )}
        {!c && !error && <Spinner />}
        {c && (
          <>
            <div className="eg-row em-title">
              <h3>{c.target}</h3>
              <span>
                {c.date}　V{c.version}　{c.demo ? '合成演练' : '项目内部'}
              </span>
              <b className="eg-end">主键　{c.keys.join(' + ')}</b>
            </div>
            {job && !done && (
              <div className={'eg-note ' + (!pending ? 'em-warning' : '')}>
                <div>
                  <b>{job.step}</b>
                  {pending && <p>当前步骤已处理 {count(job.processed)} 行，可从联调组重新进入。</p>}
                </div>
              </div>
            )}
            {s && job ? (
              <div className={'eg-note ' + (s.duplicate || unproven ? 'em-warning' : 'em-good')}>
                {s.duplicate || unproven ? <ShieldAlert size={20} /> : <CheckCircle2 size={20} />}
                <div>
                  <h3>
                    {s.duplicate
                      ? '拦截送测 · ' +
                        count(s.duplicate) +
                        ' 组重复主键，涉及 ' +
                        count(s.affected) +
                        ' 笔输出'
                      : unproven
                        ? '互斥未证明，禁止合并导出'
                      : doc
                        ? '已生成送测材料 · ' + doc.name
                        : '未发现重复主键 · ' + count(s.selected) + ' 笔待复核'}
                  </h3>
                  <p>
                    主表共 {count(s.rows)} 行，已取 {count(s.covered)} 行，其中 {count(s.reused)} 行多取。未取{' '}
                    {count(s.missing)} 行。
                  </p>
                  {doc ? (
                    <small>
                      {job.review.actor} · {formatTime(job.review.time)}　{job.review.note} · 材料{' '}
                      {doc.sha.slice(0, 12)}
                    </small>
                  ) : s.duplicate ? (
                    <small>
                      重复记录全部保留。请检查分流条件、来源和主键，修正后整组重跑。
                      {unproven && !!s.overlapKeys?.length
                        ? ' 重叠业务键：' + s.overlapKeys.map((key) => key.join(' + ')).join('、')
                        : ''}
                    </small>
                  ) : unproven ? (
                    <small>
                      {(s.overlaps || [])
                        .slice(0, 3)
                        .map(
                          (item) =>
                            item.left +
                            ' 与 ' +
                            item.right +
                            '：' +
                            item.reason +
                            (item.sample.length
                              ? '。重叠样例：' + item.sample.map((part) => part.field + '=' + part.value).join('，')
                              : ''),
                        )
                        .join('；') || '主表存在多取行，不能靠确认例外放行。'}
                      {!!s.overlapKeys?.length &&
                        ' 重叠业务键：' + s.overlapKeys.map((key) => key.join(' + ')).join('、')}
                    </small>
                  ) : null}
                </div>
              </div>
            ) : (
              !pending && (
                <p>
                  合计 {count(c.rows)}{' '}
                  笔输出。核对各场景的组合主键，并按原件、工作表和原行检查主表覆盖。不会覆盖原联调记录或自动去重。
                </p>
              )
            )}
            {!!c.omitted.length && (
              <details className="em-omit">
                <summary>同表另有 {c.omitted.length} 个场景未纳入本组</summary>
                {c.omitted.join('、')}
              </details>
            )}
            {mode === 'export' && (
              <div className="eg-note em-warning">
                底稿含业务主键、完整结果、来源行号和未取行的绑定列。仅限授权项目内部使用。
              </div>
            )}
            {mode === 'review' && (
              <section className="em-release">
                <label className="eg-field">
                  送测依据{' '}
                  <input
                    autoFocus
                    aria-label="送测依据"
                    maxLength={320}
                    value={note}
                    placeholder="填写范围、取数依据及例外说明"
                    onChange={(e) => write(e.target.value)}
                  />
                </label>
                {attention && (
                  <label className="eg-ack">
                    <input type="checkbox" checked={accepted} onChange={(e) => agree(e.target.checked)} />
                    已逐项核实未取和范围外场景，确认这些例外符合本次送测范围。
                  </label>
                )}
                <small>由 {actions?.actor} 复核。只生成项目内部测试材料，不会向监管机构发送。</small>
              </section>
            )}
            <Range config={c} job={job} />
            {s && job && (
              <>
                <Entries key={job.id} job={job} project={project} />
                <small>
                  异常按输出逐笔列示，主键重复与多取可重叠。核对人 {job.actor} · {formatTime(job.created)} ·
                  证据 {job.sha.slice(0, 14)}
                </small>
              </>
            )}
          </>
        )}
      </section>
    </Overlay>
  )
}

export function MergeEntry({
  records,
  group,
  project,
  ...actions
}: { records: RunHead[]; group: string; project: string } & Actions) {
  const [picked, pick] = useState('')
  const [opened, open] = useState('')
  const targets = Array.from(new Set(records.map((r) => r.target)))
    .map((target) => ({ target, parts: records.filter((r) => r.target === target) }))
    .filter((g) => g.parts.length >= 2)
  if (!targets.length) return null
  const groupInfo = targets.find((g) => g.target === picked) || targets[0]
  const passed = groupInfo.parts.filter((r) => r.state === 'ready').length
  const complete = passed === groupInfo.parts.length
  return (
    <div className="eg-row em-entry">
      <GitMerge size={17} />
      {targets.length > 1 ? (
        <select value={groupInfo.target} aria-label="待核对的目标表" onChange={(e) => pick(e.target.value)}>
          {targets.map((g) => (
            <option key={g.target}>{g.target}</option>
          ))}
        </select>
      ) : (
        <b>{groupInfo.target}</b>
      )}
      <span>
        同表 {passed} / {groupInfo.parts.length} 场通过{!complete && '，请先排查未通过场景'}
      </span>
      <button className="secondary eg-end" disabled={!complete} onClick={() => open(groupInfo.target)}>
        跨场景核对与合并送测
        <ArrowRight size={14} />
      </button>
      {opened && (
        <Merge project={project} group={group} actions={actions} target={opened} back={() => open('')} />
      )}
    </div>
  )
}

export function MergeTrace({ project, id }: { project: string; id: string }) {
  const [visible, show] = useState(false)
  return (
    <>
      <button className="link" onClick={() => show(true)}>
        追溯跨场景合并
        <ArrowRight size={14} />
      </button>
      {visible && <Merge project={project} id={id} back={() => show(false)} />}
    </>
  )
}
