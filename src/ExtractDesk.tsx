import { useEffect, useState } from 'react'
import {
  Archive,
  ArrowRight,
  ChartNoAxesColumnIncreasing,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  CodeXml,
  Database,
  Download,
  FileSpreadsheet,
  FolderCheck,
  GitBranch,
  History,
  KeyRound,
  ListChecks,
  Layers,
  ReceiptText,
  Search,
  ShieldCheck,
  TriangleAlert,
} from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { today } from './domain'
import { count } from './batch'
import { pairsLabel } from './MappingJoin'
import { extract, exportFile, type Design, type Plan, type DeskProps, type RunDetail } from './extract'
import ExtractGroups, { LoanPractice } from './ExtractGroups'
import PgReceipts from './PgReceipts'
import PostgresDesk from './PostgresDesk'
import JobDesk from './JobDesk'
import { Condition, ExtractSource } from './ExtractSource'
import { ExtractResult, RunHistory } from './ExtractResult'
import './extract.css'

function Review({
  book,
  selected,
  choose,
}: {
  book: Design
  selected: string
  choose: (id: string) => void
}) {
  const [q, search] = useState('')
  const [filter, limit] = useState('')
  const rows = book.scenes.filter(
    (v) =>
      (filter === '' || v.ready === (filter === 'ready')) &&
      [v.id, v.name, v.target, v.label, v.owner, v.reason]
        .join(' ')
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  )
  useEffect(() => {
    if (!rows.some((v) => v.id === selected)) choose(rows[0]?.id || '-')
  }, [filter, q, book, selected])
  return (
    <div className="ex-scope">
      <div className="ex-tools">
        <label>
          <Search size={15} />
          <input
            value={q}
            onChange={(e) => search(e.target.value)}
            placeholder="查找目标表、场景或检查项"
            maxLength={120}
          />
        </label>
        <select value={filter} onChange={(e) => limit(e.target.value)} aria-label="按联调状态筛选">
          <option value="">全部场景</option>
          <option value="ready">可联调</option>
          <option value="blocked">待完善</option>
        </select>
      </div>
      <div className="ex-grid ex-scenes">
        <table>
          <thead>
            <tr>
              <th>目标表 / 场景</th>
              <th>通过字段</th>
              <th>联调状态</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((v) => (
              <tr key={v.id} className={selected === v.id ? 'selected' : ''} onClick={() => choose(v.id)}>
                <td>
                  <button title={v.label} onClick={() => choose(v.id)}>
                    {v.target || v.label || v.id}
                  </button>
                  <small title={v.name}>
                    {v.id} · {v.name || '未命名'}
                  </small>
                </td>
                <td>
                  {v.eligible} / {v.total}
                  <div className="ex-track">
                    <i style={{ width: Math.min(100, (100 * v.eligible) / (v.total || 1)) + '%' }} />
                  </div>
                </td>
                <td>
                  <span title={v.reason} className={'ex-pill ' + (v.ready ? 'ready' : 'blocked')}>
                    {v.ready ? '可联调' : '待完善'}
                  </span>
                </td>
                <td>
                  <ChevronRight size={14} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <div className="ex-empty">未找到匹配场景</div>}
      </div>
      <small className="ex-note">
        共 {rows.length} 个场景　·　按归档工作簿检查，未识别的业务说明须人工核实。
      </small>
    </div>
  )
}
function Checklist({
  book,
  detail,
  locate,
  current,
}: {
  book: Design
  detail: (id: string) => void
  locate: DeskProps['locate']
  current: boolean
}) {
  const [q, search] = useState('')
  const [role, assign] = useState('')
  const [level, severity] = useState('')
  const matches = new Map(book.scenes.map((s) => [s.id, s]))
  const list = book.fixes
    .filter((item) => {
      const scene = matches.get(item.scene)
      return (
        (!level || item.severity === level) &&
        (!role || role === item.role) &&
        [
          item.scene,
          item.sheet,
          item.message,
          item.suggestion,
          scene?.name,
          scene?.label,
          scene?.owner,
          scene?.target,
        ]
          .join(' ')
          .toLowerCase()
          .includes(q.trim().toLowerCase())
      )
    })
    .sort(
      (a, b) =>
        Number(a.severity !== 'error') - Number(b.severity !== 'error') ||
        b.affected - a.affected ||
        b.count - a.count,
    )
  const [page, choose] = useState(1)
  const pages = Math.ceil(list.length / 60)
  return (
    <div className="ex-history ex-fixes">
      <div className="ex-tools">
        <label>
          <Search size={15} />
          <input
            value={q}
            maxLength={120}
            onChange={(e) => {
              search(e.target.value)
              choose(1)
            }}
            placeholder="查找目标表、检查项或场景负责人"
          />
        </label>
        <select
          aria-label="按建议分工筛选"
          value={role}
          onChange={(e) => {
            assign(e.target.value)
            choose(1)
          }}
        >
          <option value="">全部分工</option>
          {[...new Set(book.fixes.map((r) => r.role))].map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
        <select
          aria-label="按阻断程度筛选"
          value={level}
          onChange={(e) => {
            severity(e.target.value)
            choose(1)
          }}
        >
          <option value="">全部级别</option>
          <option value="error">阻断</option>
          <option value="warning">提示</option>
        </select>
        {pages > 0 && (
          <div className="ex-pager">
            <small>共 {count(list.length)} 项</small>
            <button title="上一页" disabled={page === 1} onClick={() => choose(page - 1)}>
              <ChevronLeft size={14} />
            </button>
            {page} / {pages}
            <button title="下一页" disabled={page === pages} onClick={() => choose(page + 1)}>
              <ChevronRight size={14} />
            </button>
          </div>
        )}
      </div>
      <div className="ex-grid" key={page}>
        <table>
          <thead>
            <tr>
              <th>目标表 / 场景</th>
              <th>建议分工</th>
              <th>事项 / 处理建议</th>
              <th>优先级</th>
              <th>诊断数</th>
              <th>工作簿定位</th>
            </tr>
          </thead>
          <tbody>
            {list.slice((page - 1) * 60, page * 60).map((item, i) => {
              const s = matches.get(item.scene)
              return (
                <tr key={i} onClick={() => detail(item.scene)}>
                  <td>
                    <button className="link">{s?.target || s?.label || item.scene}</button>
                    <small>
                      {item.scene} · {s?.name}
                    </small>
                  </td>
                  <td>
                    {item.role}
                    <small>{s?.owner || '未指定负责人'}</small>
                  </td>
                  <td title={item.suggestion}>
                    <b>{item.message}</b>
                    <small>{item.suggestion}</small>
                  </td>
                  <td>
                    <span className={'ex-pill ' + (item.severity === 'error' ? 'blocked' : '')}>
                      {item.severity === 'error' ? '阻断' : '提示'}
                    </span>
                  </td>
                  <td>{count(item.count)}</td>
                  <td>
                    <button
                      className="link"
                      disabled={!current}
                      onClick={(e) => {
                        e.stopPropagation()
                        locate(item)
                      }}
                    >
                      {item.sheet}
                      <ChevronRight size={13} />
                    </button>
                    <small>
                      第 {item.rowNo} 行{item.locations > 1 && ' 等 ' + count(item.locations) + ' 行'}
                    </small>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {!list.length && (
          <div className="ex-empty">
            <ShieldCheck size={24} />
            {book.fixes.length ? '没有匹配的待办' : '没有编译待办'}
          </div>
        )}
      </div>
      <small className="ex-note">
        {book.fixCount > book.fixes.length ? '此处仅列前 ' + count(book.fixes.length) + ' 项，' : ''}
        每个场景按原因和工作表合并。建议分工下方为场景负责人。导出工程可获取 Excel 分工清单和原始记录。
      </small>
    </div>
  )
}
type InspectorProps = Pick<DeskProps, 'design' | 'locate'> & {
  plan: Plan
  current: boolean
  review: boolean
  bind: () => void
  postgres: () => void
  jobs: () => void
  filter: () => void
}
function Inspector({ plan: p, current, review, bind, postgres, jobs, filter, locate, design }: InspectorProps) {
  const access = useAccess()
  const [view, show] = useState(p.ready && !review ? 'source' : 'issues')
  const issues = p.actions
  return (
    <section className="ex-inspect">
      <div className="ex-scene-head">
        <div>
          <h3>{p.label || p.target || p.id}</h3>
          <small>
            {p.name}　·　{p.owner || '未指定负责人'}
          </small>
        </div>
        {p.ready ? (
          <button className="primary" disabled={!access.can('batch')} onClick={bind}>
            <Database size={15} />
            绑定源表
          </button>
        ) : (
          current && (
            <button className="secondary" onClick={() => design(p.id)}>
              查看设计
              <ArrowRight size={14} />
            </button>
          )
        )}
      </div>
      <div className="ex-view">
        {[
          ['source', '取数关系'],
          ['issues', '检查项 · ' + issues.length],
          ['sql', 'SQL'],
        ].map(([key, name]) => (
          <button key={key} aria-pressed={view === key} onClick={() => show(key)}>
            {name}
          </button>
        ))}
        {p.ready && (
          <button className="pg-open" onClick={postgres}>
            <CodeXml size={14} />
            PostgreSQL 工程
          </button>
        )}
        {p.ready && (
          <button className="pg-open" onClick={jobs}>
            <CodeXml size={14} />
            目标库作业
          </button>
        )}
      </div>
      <div className="ex-pane">
        {view === 'source' ? (
          <>
            <div className="ex-flow">
              {p.sources.length ? (
                p.sources.map((s) => (
                  <div key={s.key}>
                    <Database size={15} />
                    <div>
                      <b>{s.system ? s.system + ' / ' + s.physical : s.table}</b>
                      {s.system && (
                        <small>
                          {s.table} · {s.condition || '全量'}
                          {s.missing && ' · 未命中' + s.missing}
                        </small>
                      )}
                      <small>
                        {s.role} · {s.fields.length} 列 {s.join.length > 0 && ' · ' + pairsLabel(s.join)}
                      </small>
                    </div>
                  </div>
                ))
              ) : (
                <p>{p.reason || '请先核实映射字段'}</p>
              )}
              <GitBranch size={16} />
              <div className="ex-target">
                <FileSpreadsheet size={16} />
                <div>
                  <b>{p.target || '未指定目标表'}</b>
                  <small>目标表 · {p.total} 列</small>
                </div>
              </div>
            </div>
            <div className="ex-block">
              <h4>
                主表过滤条件
                {access.can('mapping') && current && (
                  <button onClick={filter} className="link">
                    编辑条件
                  </button>
                )}
              </h4>
              <p>{p.where || p.filter || '全部主表记录'}</p>
            </div>
            <div className="ex-block">
              <h4>
                字段来源
                {current && (
                  <button className="link" onClick={() => design(p.id)}>
                    打开设计
                  </button>
                )}
              </h4>
              {p.mappings.map((m) => (
                <div className="ex-field" key={m.rowNo}>
                  <span title={m.targetName}>
                    {['Y', '1', '主键'].includes(m.key) && <KeyRound size={12} />}
                    {m.targetField || '待确认'}
                  </span>
                  <span title={m.sourceTable}>
                    {p.terms && m.rule === '组合取值'
                      ? p.terms
                          .filter((t) => t.mapping === m.rowNo)
                          .map(
                            (t) =>
                              (t.sign < 0 ? '− ' : '+ ') +
                              p.sources[t.lane].table +
                              ' ' +
                              (t.column || t.op) +
                              '（' +
                              t.unit +
                              '）',
                          )
                          .join(' ')
                      : m.sourceField || '—'}
                  </span>
                  <span>{m.rule || '未配置'}</span>
                </div>
              ))}
            </div>
          </>
        ) : view === 'sql' ? (
          <pre>{p.sql || '修正阻断项后即可生成联调 SQL。'}</pre>
        ) : (
          <>
            <div className="ex-block">
              <h4>
                编译检查{' '}
                <small>
                  {p.errors} 个阻断 · {p.warnings} 个提示
                </small>
              </h4>
              {!issues.length && (
                <p className="ex-ok">
                  <ShieldCheck size={15} />
                  未发现结构性问题。请确认业务口径与源端数据。
                </p>
              )}
              {p.filter && current && access.can('mapping') && (
                <button className="link" onClick={filter}>
                  核实场景过滤条件
                  <ChevronRight size={13} />
                </button>
              )}
              {issues.map((item, i) => (
                <div className={'ex-correction ' + item.severity} key={i}>
                  <b>{item.message}</b>
                  <span>
                    {item.role} · {item.count} 条诊断
                  </span>
                  <small>{item.suggestion}</small>
                  <div>
                    <button className="link" disabled={!current} onClick={() => locate(item)}>
                      {item.sheet} · 第 {item.rowNo} 行<ChevronRight size={13} />
                    </button>
                    {item.rows.length > 1 && (
                      <select
                        aria-label={'定位' + item.message}
                        disabled={!current}
                        value=""
                        onChange={(e) => locate({ ...item, rowNo: +e.target.value })}
                      >
                        <option value="" disabled>
                          共 {count(item.rows.length)} 行
                        </option>
                        {item.rows.map((n) => (
                          <option key={n} value={n}>
                            第 {n} 行
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                </div>
              ))}
              {!!p.issues.length && (
                <details className="ex-raw">
                  <summary>原始检查明细 · {count(p.errors + p.warnings)}</summary>
                  {p.issues.map((issue, i) => (
                    <button
                      className={'ex-issue ' + issue.severity}
                      disabled={!current}
                      key={i}
                      onClick={() => locate(issue)}
                    >
                      <b>{issue.message}</b>
                      <small>
                        {issue.sheet} · 第 {issue.rowNo} 行　{issue.suggestion}
                      </small>
                    </button>
                  ))}
                  {p.errors + p.warnings > p.issues.length && (
                    <small>显示前 {p.issues.length} 项，完整诊断可在工程包查看。</small>
                  )}
                </details>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  )
}

export function ExtractDesk(props: DeskProps) {
  const { state, versions, dirty, request, complete, compare, edit, refresh, message, actor } = props
  const { project } = state
  const access = useAccess()
  const latest = versions[0]?.version
  const [version, setVersion] = useState(latest || 0)
  const [date, chooseDate] = useState(props.initial?.date || today())
  const [book, load] = useState<Design>()
  const [key, pick] = useState(props.initial?.scene || '')
  const [inspect, inspectIssues] = useState('')
  const [plan, set] = useState<Plan>()
  const [error, fail] = useState('')
  const [modal, show] = useState('')
  const [busy, wait] = useState(false)
  const [view, mode] = useState(request?.startsWith('pg:') ? 'receipts' : request ? 'result' : 'review')
  const [id, select] = useState(request || '')
  const [receipt, pickReceipt] = useState(request?.startsWith('pg:') ? request.slice(3) : '')
  const [reuse, prior] = useState<RunDetail>()
  const [ok, ack] = useState(false)
  const reviewing = ['review', 'fixes'].includes(view)
  const current = version === latest && !dirty
  const selected = key === '-' ? undefined : book?.scenes.find((r) => r.id === key) || book?.scenes[0]
  useEffect(() => {
    if (latest) setVersion(latest)
  }, [latest])
  useEffect(() => {
    if (request) {
      if (request.startsWith('pg:')) {
        pickReceipt(request.slice(3))
        mode('receipts')
      } else {
        select(request)
        mode('result')
      }
      complete()
    }
  }, [request])
  useEffect(() => {
    if (!version || !reviewing) return
    let live = true
    fail('')
    load(undefined)
    set(undefined)
    extract<Design>(project, 'review', { version, date })
      .then((r) => {
        if (live) load(r)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [version, project, date, reviewing])
  useEffect(() => {
    if (view !== 'review' || !selected || !book || version !== book.version) return
    let live = true
    set(undefined)
    fail('')
    extract<Plan>(project, 'plan', { version, date, scene: selected.id })
      .then((r) => {
        if (live) set(r)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, book, selected, version, date, view])
  async function download() {
    wait(true)
    try {
      await exportFile(project, 'package', { version, date, confirmed: ok })
      show('')
      ack(false)
    } catch (e) {
      fail((e as Error).message)
      show('')
    } finally {
      wait(false)
    }
  }
  async function retry(run: RunDetail) {
    wait(true)
    try {
      const args = { version: run.version, date: run.date, scene: run.scene }
      const [b, p] = await Promise.all([
        extract<Design>(project, 'review', args),
        extract<Plan>(project, 'plan', args),
      ])
      if (!p.ready || b.digest !== run.config.digest) throw Error('旧版工作簿校验未通过，请先检查历史版本')
      prior(run)
      load(b)
      set(p)
      setVersion(run.version)
      chooseDate(run.date)
      pick(run.scene)
      show('bind')
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const result = (id: string) => {
    show('')
    prior(undefined)
    select(id)
    mode('result')
    void refresh().catch(() => message('请刷新任务列表'))
  }
  return (
    <div className="ex-root">
      {view !== 'result' && (
        <div className="ex-header">
          <div className="ex-switch">
            <button aria-pressed={view === 'review'} onClick={() => mode('review')}>
              <ListChecks size={15} />
              全簿检查
            </button>
            <button aria-pressed={view === 'fixes'} onClick={() => mode('fixes')}>
              <ClipboardCheck size={15} />
              整改分工
            </button>
            <button aria-pressed={view === 'history'} onClick={() => mode('history')}>
              <History size={15} />
              联调记录
            </button>
            <button
              aria-pressed={view === 'receipts'}
              onClick={() => {
                fail('')
                mode('receipts')
              }}
            >
              <ReceiptText size={15} />
              工程回执
            </button>
          </div>
          {reviewing && !!latest && (
            <div className="ex-filters">
              <label>
                归档版本
                <select
                  aria-label="归档版本"
                  value={version}
                  onChange={(e) => {
                    setVersion(+e.target.value)
                    pick('')
                  }}
                >
                  {versions.map((v) => (
                    <option key={v.version} value={v.version}>
                      V{v.version}
                      {v.version === latest ? ' · 最新' : ''}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                报送日
                <input
                  aria-label="联调报送日"
                  type="date"
                  value={date}
                  onChange={(e) => chooseDate(e.target.value)}
                />
              </label>
              <button className="secondary" disabled={!book || busy} onClick={() => show('groups')}>
                <Layers size={14} />
                批量联调
              </button>
              {access.can('internal') && (
                <button
                  className="secondary"
                  disabled={!book || busy}
                  onClick={() => {
                    ack(false)
                    show('package')
                  }}
                >
                  <Download size={14} />
                  导出工程
                </button>
              )}
            </div>
          )}
        </div>
      )}
      {error && (
        <div className="bw-error" role="alert">
          {error}
        </div>
      )}
      {view === 'receipts' ? (
        <PgReceipts {...props} selected={receipt} choose={pickReceipt} result={result} />
      ) : view === 'history' ? (
        <RunHistory project={project} pick={result} />
      ) : view === 'result' ? (
        <ExtractResult
          project={project}
          key={id}
          id={id}
          actor={actor}
          pick={result}
          caseRefresh={props.caseRefresh}
          back={() => {
            mode('history')
            fail('')
          }}
          rerun={retry}
          compare={compare}
          test={props.test}
          edit={edit}
          refresh={refresh}
          message={message}
        />
      ) : !latest ? (
        <div className="ex-empty">
          <FolderCheck size={32} />
          <h3>先保存一版可追溯的工作簿</h3>
          <p>按版本检查全部场景，绑定授权导出的源表，联调通过后直接核对历史报送。</p>
          {access.can('mapping') ? (
            <button className="primary" onClick={props.archive}>
              <Archive size={15} />
              保存首个版本
            </button>
          ) : (
            <small>请联系项目实施人员归档工作簿。</small>
          )}
          <LoanPractice {...{ project, fail }} />
        </div>
      ) : (
        <>
          {!current && (
            <div className="ex-warn">
              <TriangleAlert size={15} />
              当前检查以已归档 V{version} 为准，未保存编辑不参与联调。
              {dirty && access.can('mapping') && (
                <button className="link" onClick={props.archive}>
                  保存新版本
                </button>
              )}
            </div>
          )}
          {!book && !error && (
            <div className="ex-empty">
              <Spinner />
              正在逐场景核对映射与条件
            </div>
          )}
          {book && (
            <>
              <div className="ex-stats">
                <div>
                  <Database size={16} />
                  <span>目标表</span>
                  <b>{count(book.tables)}</b>
                </div>
                <div>
                  <ClipboardCheck size={16} />
                  <span>可联调场景</span>
                  <b>
                    {book.ready}
                    <small> / {book.scenes.length}</small>
                  </b>
                </div>
                <div>
                  <ChartNoAxesColumnIncreasing size={16} />
                  <span>编译通过字段</span>
                  <b>
                    {count(book.eligible)}
                    <small> / {count(book.fields)}</small>
                  </b>
                </div>
                <div>
                  <CodeXml size={16} />
                  <span>待确认访谈</span>
                  <b>{book.pending}</b>
                </div>
              </div>
              {!!book.issueCount && (
                <div className="ex-warn">
                  <TriangleAlert size={15} />
                  {book.issueCount} 处工作簿结构问题 · {book.issues[0].message}　
                  {current && (
                    <button className="link" onClick={() => props.locate(book.issues[0])}>
                      定位首处
                    </button>
                  )}
                </div>
              )}
              {view === 'fixes' ? (
                <Checklist
                  book={book}
                  detail={(id) => {
                    pick(id)
                    inspectIssues(id)
                    mode('review')
                  }}
                  locate={props.locate}
                  current={current}
                />
              ) : (
                <div className="ex-layout">
                  <Review
                    book={book}
                    selected={selected?.id || ''}
                    choose={(v) => {
                      pick(v)
                      inspectIssues('')
                    }}
                  />
                  {plan && selected?.id === plan.id ? (
                    <Inspector
                      key={plan.id}
                      plan={plan}
                      review={inspect === plan.id}
                      current={current}
                      bind={() => {
                        prior(undefined)
                        show('bind')
                      }}
                      postgres={() => show('postgres')}
                      jobs={() => show('jobs')}
                      filter={() => show('filter')}
                      locate={props.locate}
                      design={props.design}
                    />
                  ) : (
                    !error &&
                    selected && (
                      <div className="ex-empty">
                        <Spinner />
                      </div>
                    )
                  )}
                </div>
              )}
            </>
          )}
        </>
      )}
      {modal === 'groups' && book && (
        <ExtractGroups
          {...{
            test: (doc) => {
              show('')
              props.test(doc)
            },
            compare: (preset) => {
              show('')
              compare(preset)
            },
            project,
            actor,
            book,
            date,
            current,
            result,
            close: () => show(''),
            refresh: () => {
              void refresh().catch(() => message('请刷新任务列表'))
            },
          }}
        />
      )}
      {modal === 'jobs' && book && plan && (
        <JobDesk
          actor={actor}
          locate={
            current
              ? (rowNo) => {
                  show('')
                  props.locate({ sheet: '字段映射', rowNo, severity: '', message: '', suggestion: '' })
                }
              : undefined
          }
          project={project}
          book={book}
          date={date}
          plan={plan}
          close={() => show('')}
        />
      )}
      {modal === 'postgres' && book && plan && (
        <PostgresDesk
          actor={actor}
          locate={
            current
              ? (rowNo) => {
                  show('')
                  props.locate({ sheet: '字段映射', rowNo, severity: '', message: '', suggestion: '' })
                }
              : undefined
          }
          project={project}
          book={book}
          date={date}
          plan={plan}
          close={() => show('')}
        />
      )}
      {modal === 'bind' && book && plan && (
        <ExtractSource
          project={project}
          actor={actor}
          book={book}
          scene={plan}
          date={date}
          close={() => {
            show('')
            prior(undefined)
          }}
          started={result}
          reuse={reuse}
        />
      )}
      {modal === 'filter' && plan && (
        <Condition
          scene={plan}
          close={() => show('')}
          apply={(s, v) => {
            show('')
            props.setFilter(s, v)
          }}
        />
      )}
      {modal === 'package' && book && (
        <Overlay
          title="导出离线联调工程"
          size="wide"
          onClose={() => {
            if (!busy) show('')
          }}
          footer={
            <>
              <button className="secondary" disabled={busy} onClick={() => show('')}>
                取消
              </button>
              <button className="primary" disabled={busy || !ok || !!book.reviewNote} onClick={download}>
                {busy ? <Spinner /> : <Download size={14} />}下载 ZIP
              </button>
            </>
          }
        >
          <div className="bw bc-form">
            <b>
              {book.name}　V{book.version}　·　{date}
            </b>
            <div className="bw-note">
              工程内包含 {book.ready} 个就绪场景的 SQL、字段契约、Python 执行程序及全部 {book.scenes.length}{' '}
              个场景的检查清单。未通过场景不生成程序。
            </div>
            <small>Python 3.10+ 可离线运行。包内含客户元数据、规则和码值，不带原始交易行。</small>
            {book.reviewNote && (
              <div className="bw-error">{book.reviewNote}。未复核版本可以联调，不能导出工程。</div>
            )}
            <label className="bw-check">
              <input type="checkbox" checked={ok} onChange={(e) => ack(e.target.checked)} />
              已确认离线工程仅在本项目授权范围内使用
            </label>
          </div>
        </Overlay>
      )}
    </div>
  )
}
