import { ReusePlans } from './TraceReuse'
import { lazy, Suspense, useEffect, useState } from 'react'
import {
  ArrowUpRight,
  BookOpenCheck,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Download,
  FileSearch,
  ListChecks,
  LockKeyhole,
  RefreshCw,
  Search,
  UserRoundPlus,
} from 'lucide-react'
import { Empty, Overlay, Spinner } from './common'
import { formatTime } from './domain'
import { useAccess } from './Access'
import {
  trace,
  editable,
  color,
  categories,
  downloadTrace,
  type TraceProps,
  type Docs,
  type Matrix,
  type Doc,
  type Row,
} from './trace'
import { TraceForm } from './TraceForm'
import './trace.css'

const PolicyDesk = lazy(() => import('./PolicyDesk'))

const tabs = [
  ['total', '全部要求'],
  ['pending', '待研判'],
  ['active', '实施中'],
  ['review', '待验收'],
  ['accepted', '已验收'],
  ['excluded', '不适用'],
  ['stale', '待重验'],
]
const size = 20

function Action({
  doc,
  entries,
  actor,
  project,
  close,
  done,
  download,
}: {
  doc: Doc
  entries: Row[]
  actor: string
  project: string
  download: boolean
  close: () => void
  done: (text: string) => void
}) {
  const access = useAccess()
  const [owner, assign] = useState('')
  const [deadline, due] = useState('')
  const [busy, work] = useState(false)
  const [ok, agree] = useState(false)
  const [error, fail] = useState('')
  const [person, name] = useState(actor)
  async function submit() {
    work(true)
    fail('')
    try {
      if (download) {
        await downloadTrace(project, doc.id)
        close()
      } else {
        const r = await trace<{ count: number }>(project, 'assign', {
          actor: person,
          owner,
          due: deadline,
          asset: doc.id,
          items: entries.map(({ id, version }) => ({ id, version })),
        })
        done('已将 ' + r.count + ' 项要求分派给 ' + owner)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      work(false)
    }
  }
  return (
    <Overlay
      title={download ? '导出要求追踪矩阵' : '批量分派'}
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" onClick={close} disabled={busy}>
            取消
          </button>
          <button
            className="primary"
            onClick={submit}
            disabled={busy || (download ? !ok : !owner.trim() || !person.trim())}
          >
            {busy ? <Spinner /> : download ? <Download size={15} /> : <UserRoundPlus size={15} />}
            {download ? '下载 Excel' : '确认分派'}
          </button>
        </>
      }
    >
      <div className="tr tr-action">
        <strong>
          V{doc.version}　{doc.title}
        </strong>
        {download ? (
          <>
            <div className="tr-note">
              <LockKeyhole size={16} />
              <span>
                导出本份发文的全部 {doc.total}{' '}
                项要求，包含原文、取数影响、证据索引和评审记录，仅限项目内部。页面筛选不影响范围。
              </span>
            </div>
            <label className="tr-warn">
              <input type="checkbox" checked={ok} onChange={(e) => agree(e.target.checked)} />
              已核对授权及保管范围
            </label>
          </>
        ) : (
          <>
            <p>已选 {entries.length} 项。将覆盖责任人，计划日期留空可保留原日期。分派后仍需逐条研判。</p>
            <label>
              经办人
              <input
                maxLength={40}
                value={person}
                onChange={(e) => name(e.target.value)}
                disabled={access.team}
              />
            </label>
            <label>
              责任人
              <input
                autoFocus
                maxLength={40}
                placeholder="填写人员或责任组"
                value={owner}
                onChange={(e) => assign(e.target.value)}
              />
            </label>
            <label>
              计划日期
              <input type="date" value={deadline} onChange={(e) => due(e.target.value)} />
            </label>
          </>
        )}
        {error && (
          <div className="tr-error" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}

export default function TraceDesk(props: TraceProps) {
  const { project, actor, tasks, focus, open } = props
  const access = useAccess()
  const [docs, load] = useState<Docs>()
  const [chosen, select] = useState(focus?.term || '')
  const [data, set] = useState<{ id: string; matrix: Matrix }>()
  const [version, bump] = useState(0)
  const [tab, filter] = useState('total')
  const [q, search] = useState('')
  const [type, scope] = useState('')
  const [checked, mark] = useState<string[]>([])
  const [page, move] = useState(1)
  const [dialog, show] = useState(focus?.baseline ? 'delta' : '')
  const [key, visit] = useState(focus?.id || '')
  const [error, fail] = useState('')
  const [note, info] = useState('')
  const [busy, work] = useState(false)
  const current = chosen || docs?.selected
  const doc = docs?.items.find((r) => r.id === current) || docs?.items[0]
  const earlier = docs?.items.filter((d) => doc && d.version < doc.version) || []
  const id = doc?.id
  const matrix = data && data.id === id ? data.matrix : undefined
  const stamp = tasks
    .filter((t) => ['metadata', 'policy'].includes(t.kind) && t.filename)
    .map((t) => t.id)
    .join()
  function reset() {
    mark([])
    move(1)
  }
  function change(k: string) {
    reset()
    filter(k)
  }
  function reload(message = '') {
    reset()
    info(message)
    bump((n) => n + 1)
  }
  function changed(message: string) {
    show('')
    visit('')
    reload(message)
    props.changed()
  }
  useEffect(() => {
    let active = true
    fail('')
    trace<Docs>(project, 'index', { task: focus?.task || '' })
      .then((r) => {
        if (active) load(r)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project, version, stamp, focus?.task])
  useEffect(() => {
    if (!id) return
    let active = true
    work(true)
    fail('')
    trace<Matrix>(project, 'matrix', { asset: id })
      .then((r) => {
        if (active) set({ id, matrix: r })
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
      .finally(() => {
        if (active) work(false)
      })
    return () => {
      active = false
    }
  }, [project, version, id, stamp])
  useEffect(() => {
    if (!note) return
    const timer = window.setTimeout(() => info(''), 4200)
    return () => window.clearTimeout(timer)
  }, [note])
  const rows = (matrix?.items || []).filter((r) => {
    if (type && type !== r.category) return false
    if (
      q.trim() &&
      ![r.title, r.text, r.owner, r.category, r.number, r.article, ...r.topics]
        .join(' ')
        .toLowerCase()
        .includes(q.trim().toLowerCase())
    )
      return false
    switch (tab) {
      case 'total':
        return true
      case 'late':
        return r.late
      case 'unassigned':
        return !r.owner && !r.closed
      case 'active':
        return ['实施中', '已退回'].includes(r.state)
      default:
        return r.state === tabs.find((t) => t[0] === tab)?.[1]
    }
  })
  const pages = Math.max(1, Math.ceil(rows.length / size))
  const at = Math.min(page, pages)
  const items = rows.slice((at - 1) * size, at * size)
  const eligible = rows.filter((r) => editable(r.state))
  const selected = rows.filter((r) => checked.includes(r.id))
  const assign = access.can('analysis')
  return (
    <div className="tr tr-main">
      {error && (
        <div className="tr-error" role="alert">
          {error}
          <button className="link" onClick={() => reload()}>
            重试
          </button>
        </div>
      )}
      {!docs && !error ? (
        <div className="tr-loading">
          <Spinner />
          读取发文
        </div>
      ) : !doc && !error ? (
        <div className="tr-empty">
          <BookOpenCheck size={30} />
          <strong>从第一份发文建立追踪清单</strong>
          <p>发起解读后，原文片段会按行号登记。可按责任组分派，关联映射和测试结果，再提交逐条验收。</p>
        </div>
      ) : (
        doc && (
          <>
            <header className="tr-top">
              <FileSearch size={18} />
              <select
                aria-label="追踪发文"
                value={doc.id}
                onChange={(e) => {
                  select(e.target.value)
                  change('total')
                  scope('')
                  search('')
                  info('')
                }}
              >
                {docs!.items.map((v) => (
                  <option value={v.id} key={v.id}>
                    V{v.version} · {v.title}
                  </option>
                ))}
              </select>
              <button className="link" onClick={() => open(doc.task)}>
                原文与解读
                <ArrowUpRight size={14} />
              </button>
              {props.designRules && access.can('analysis') && (
                <button className="secondary" onClick={() => props.designRules!(doc.id)}>
                  生成质量规则
                </button>
              )}
              <div className="tr-spacer" />
              <button
                className="secondary"
                disabled={busy}
                aria-label="刷新追踪矩阵"
                onClick={() => reload()}
              >
                <RefreshCw size={14} />
              </button>
              {!!earlier.length && (
                <button className="secondary" disabled={busy} onClick={() => show('delta')}>
                  修订比对
                </button>
              )}
              {!!earlier.length && assign && (
                <button className="secondary" disabled={busy} onClick={() => show('reuse')}>
                  沿用方案
                </button>
              )}
              {access.can('internal') && (
                <button className="secondary" disabled={busy} onClick={() => show('export')}>
                  <Download size={14} />
                  导出矩阵
                </button>
              )}
              {assign && (
                <button
                  className="primary"
                  disabled={!selected.length || busy}
                  onClick={() => show('assign')}
                >
                  <UserRoundPlus size={15} />
                  批量分派{selected.length ? ' · ' + selected.length : ''}
                </button>
              )}
            </header>
            {note && (
              <div className="tr-ok" role="status">
                <ListChecks size={16} />
                {note}
              </div>
            )}
            {matrix ? (
              <>
                <div className="tr-metrics">
                  {tabs.map(([k, label]) => (
                    <button
                      key={k}
                      className={k === tab ? 'on' : ''}
                      onClick={() => change(k)}
                      aria-pressed={k === tab}
                    >
                      <small>{label}</small>
                      <strong>{matrix.summary[k]}</strong>
                    </button>
                  ))}
                </div>
                <div className="tr-row tr-filters">
                  <label className="tr-search">
                    <Search size={15} />
                    <input
                      aria-label="搜索监管要求"
                      value={q}
                      onChange={(e) => {
                        search(e.target.value)
                        reset()
                      }}
                      placeholder="条号、原文、责任人"
                    />
                  </label>
                  <select
                    aria-label="要求类型筛选"
                    value={type}
                    onChange={(e) => {
                      scope(e.target.value)
                      reset()
                    }}
                  >
                    <option value="">全部类型</option>
                    {categories.map((c) => (
                      <option key={c}>{c}</option>
                    ))}
                  </select>
                  <button
                    className={'tr-short ' + (tab === 'unassigned' ? 'active' : '')}
                    onClick={() => change(tab === 'unassigned' ? 'total' : 'unassigned')}
                  >
                    待分派 {matrix.summary.unassigned}
                  </button>
                  <button
                    className={'tr-short ' + (tab === 'late' ? 'active' : '')}
                    onClick={() => change(tab === 'late' ? 'total' : 'late')}
                  >
                    <CircleAlert size={13} />
                    已逾期 {matrix.summary.late}
                  </button>
                  <div className="tr-spacer" />
                  <small>共 {rows.length} 项</small>
                  {pages > 1 && (
                    <>
                      <button aria-label="上一页" disabled={at === 1} onClick={() => move(at - 1)}>
                        <ChevronLeft size={16} />
                      </button>
                      <small>
                        {at} / {pages}
                      </small>
                      <button aria-label="下一页" disabled={at === pages} onClick={() => move(at + 1)}>
                        <ChevronRight size={16} />
                      </button>
                    </>
                  )}
                </div>
                <div className="tr-scroll">
                  <table className="tr-grid">
                    <thead>
                      <tr>
                        {assign && (
                          <th>
                            <input
                              aria-label="选择筛选内全部可分派要求"
                              title="包括其他页中可分派的要求"
                              type="checkbox"
                              checked={!!eligible.length && selected.length === eligible.length}
                              disabled={!eligible.length || busy}
                              onChange={(e) => mark(e.target.checked ? eligible.map((r) => r.id) : [])}
                            />
                          </th>
                        )}
                        <th>原文定位</th>
                        <th>要求与实施范围</th>
                        <th>状态</th>
                        <th>责任人</th>
                        <th>计划日期</th>
                        <th>字段 / 证据</th>
                        <th aria-label="详情" />
                      </tr>
                    </thead>
                    <tbody>
                      {items.map((r) => (
                        <tr key={r.id} className={checked.includes(r.id) ? 'tr-checked' : ''}>
                          {assign && (
                            <td>
                              <input
                                type="checkbox"
                                aria-label={'选择 ' + r.number}
                                checked={checked.includes(r.id)}
                                disabled={busy || !editable(r.state)}
                                onChange={(e) =>
                                  mark(
                                    e.target.checked ? [...checked, r.id] : checked.filter((k) => k !== r.id),
                                  )
                                }
                              />
                            </td>
                          )}
                          <td>
                            <button className="tr-cell" onClick={() => visit(r.id)}>
                              <strong>{r.number}</strong>
                              <small>
                                {r.article || '原文'} ·{' '}
                                {r.pdf ? '第 ' + r.pdf.number + ' 页 · L' + r.pdf.line : 'L' + r.line}
                              </small>
                            </button>
                          </td>
                          <td>
                            <button className="tr-cell" onClick={() => visit(r.id)}>
                              <b title={r.title}>{r.title}</b>
                              <small>
                                {r.category}
                                {r.priority === '高' ? '　·　高优先级' : ''}　{r.topics.join(' · ')}
                              </small>
                            </button>
                          </td>
                          <td>
                            <span className={'tr-state ' + color(r.state)}>{r.state}</span>
                          </td>
                          <td>{r.owner || <small>待分派</small>}</td>
                          <td className={r.late ? 'tr-red' : ''}>{r.due || '—'}</td>
                          <td>
                            {r.fieldCount}　/　{r.evidenceCount}
                          </td>
                          <td>
                            <button className="link" onClick={() => visit(r.id)}>
                              {assign && editable(r.state) ? '处理' : '查看'}
                              <ChevronRight size={13} />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {!items.length && <Empty>没有符合当前筛选条件的要求</Empty>}
                <footer>
                  <span>
                    发文归档于 {formatTime(doc.created)}　·　{doc.analyses} 次解读与分析
                  </span>
                  <span>同一原文共享进度，标题和说明需人工确认是否适用。</span>
                </footer>
              </>
            ) : (
              !error && (
                <div className="tr-loading">
                  <Spinner />
                  核对要求和验证依据
                </div>
              )
            )}
            {dialog === 'reuse' && !!earlier.length && (
              <ReusePlans
                project={project}
                doc={doc}
                actor={actor}
                options={earlier}
                close={() => show('')}
                done={changed}
              />
            )}
            {dialog === 'delta' && !!earlier.length && (
              <Suspense fallback={<Spinner />}>
                <PolicyDesk
                  {...props}
                  doc={doc}
                  options={earlier}
                  close={() => show('')}
                  openClause={(item, asset) => {
                    show('')
                    select(asset)
                    reset()
                    filter('total')
                    scope('')
                    search('')
                    visit(item)
                  }}
                />
              </Suspense>
            )}
            {dialog && dialog !== 'delta' && dialog !== 'reuse' && (
              <Action
                doc={doc}
                download={dialog === 'export'}
                actor={actor}
                entries={selected}
                project={project}
                close={() => show('')}
                done={changed}
              />
            )}
            {key && (
              <TraceForm
                key={key}
                {...props}
                book={matrix?.book || 0}
                id={key}
                close={() => visit('')}
                done={changed}
              />
            )}
          </>
        )
      )}
    </div>
  )
}
