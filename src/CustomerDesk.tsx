import { useEffect, useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Database,
  Download,
  FileSpreadsheet,
  FileUp,
  FolderOpen,
  GitBranch,
  History,
  KeyRound,
  LockKeyhole,
  Search,
  Table2,
  X,
} from 'lucide-react'
import { useAccess } from './Access'
import { Spinner } from './common'
import { formatTime } from './domain'
import { count } from './batch'
import {
  customer,
  template,
  yn,
  type CustomerProps,
  type Details,
  type Catalog,
  type Field,
  type Impact,
  type Page,
  type Edition,
} from './customer'
import CustomerBatch from './CustomerBatch'
import CollectionDesk from './CollectionDesk'
import { CustomerImport } from './CustomerImport'
import { AdoptionDialog, ExportDialog, FieldDialog } from './CustomerActions'
import './customer.css'

const tag = (v: string) => {
  const cls = ['高', '移除', '未匹配', '类型不一致'].includes(v)
    ? 'hot'
    : ['待认领', '待补定义', '关注', '变更', '定义变化'].includes(v)
      ? 'warm'
      : v === '新增' || v === '一致'
        ? 'ok'
        : 'base'
  return <span className={'md-tag ' + cls}>{v}</span>
}

function Trace({
  collect,
  details,
  visit,
  dirty,
}: {
  collect: (id: string) => void
  details: Details
  visit: CustomerProps['visit']
  dirty: boolean
}) {
  const { asset: a, history } = details
  return (
    <article className="md-trace">
      <h3>
        <LockKeyhole size={16} />
        归档来源
      </h3>
      <b>{a.config.name}</b>
      {a.config.collect && (
        <button className="link" onClick={() => collect(a.config.collect!)}>
          查看采集单 · {a.config.collect.slice(0, 10)}
          <ArrowUpRight size={13} />
        </button>
      )}
      <p>
        {a.config.source.sheet || '文本表格'} · 表头第 {a.config.source.header} 行 · 经办人 {a.actor} ·{' '}
        {formatTime(a.created)}
      </p>
      <p>{a.note || '无补充说明'}</p>
      <small>原件 SHA-256　{a.config.sha}</small>
      <small>定义 SHA-256　{a.digest}</small>
      <h3>
        <History size={16} />
        引用到工作簿 · {history.length}
      </h3>
      {!history.length ? (
        <small>该版本尚未写入工作簿。</small>
      ) : (
        history.map((r) => (
          <div key={r.book} className="md-usage">
            <button className="link" disabled={dirty} onClick={() => visit(r.book, '源字段目录')}>
              工作簿 V{r.book}
              <ArrowUpRight size={14} />
            </button>
            <span>
              {r.summary.table ||
                ({ linked: '已引用的来源', all: '全部字段' } as Record<string, string>)[r.summary.mode]}
              　{r.summary.overwrite ? '同步非空定义' : '仅补空白'}
            </span>
            <span>
              追加 {count(r.summary.added)} · 更新 {count(r.summary.updated)}
            </span>
            <small>
              {r.actor}　{formatTime(r.created)}
            </small>
          </div>
        ))
      )}
    </article>
  )
}

function Stats({
  edition,
  filter,
  change,
}: {
  edition: Edition
  filter: string
  change: (view: string) => void
}) {
  const s = edition.summary
  const metrics: [string, string, number, string][] = [
    ['current', '当前字段', s.fields, count(s.tables) + ' 张源表'],
    ['新增', '新增', s.added, ''],
    ['变更', '定义变更', s.modified, ''],
    ['移除', '本版移除', s.removed, ''],
    ['risk', '高风险变化', s.high, ''],
  ]
  return (
    <div className="md-stats md-stats-nav">
      {metrics.map(([id, title, n, label]) => (
        <button className={filter === id ? 'on' : ''} key={id} onClick={() => change(id)}>
          <span>{title}</span>
          <b>{count(n)}</b>
          {label && <small>{label}</small>}
        </button>
      ))}
    </div>
  )
}

function Fields({
  result,
  diff,
  inspect,
}: {
  result: Page<Field>
  diff: boolean
  inspect: (field: Field) => void
}) {
  return (
    <table>
      <thead>
        <tr>
          <th>物理字段 / 中文名</th>
          <th>源表</th>
          {diff && <th>上一版类型</th>}
          <th>本版类型</th>
          {!diff && <th>可空</th>}
          <th>版本变化</th>
          <th>{diff ? '变化依据' : '源行 / 问题'}</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {result.items.map((r) => (
          <tr key={r.address} onClick={() => inspect(r)}>
            <td>
              <button title={r.field}>
                {r.key === 'Y' && <KeyRound size={12} />}
                {r.field}
              </button>
              <small>{r.name || '未提供中文名'}</small>
            </td>
            <td title={r.table}>
              {r.table}
              <small>{r.tableName}</small>
            </td>
            {diff && <td>{r.previous?.type || '—'}</td>}
            <td>{r.status === '移除' ? '—' : r.type || '待确认'}</td>
            {!diff && <td>{yn(r.nullable)}</td>}
            <td>
              {tag(r.status)}{' '}
              {r.level === '高' && (
                <span title="类型可能不兼容、主键或约束变化、字段移除等">
                  <CircleAlert size={13} />
                </span>
              )}
            </td>
            <td title={r.reason}>
              {diff ? r.reason || '与上版一致' : r.line}
              {r.ticket && <small>{r.ticketStatus}</small>}
            </td>
            <td>
              <ChevronRight size={14} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
function Relations({
  result,
  visit,
  dirty,
}: {
  result: Impact
  visit: CustomerProps['visit']
  dirty: boolean
}) {
  return (
    <>
      <div className="md-numbers">
        <GitBranch size={14} />
        工作簿 V{result.book}　·　{count(result.targets)} 张目标表　·　{count(result.scenes)} 个场景　·　
        {count(result.high)} 处高风险引用
        <small>
          {result.unresolved ? '另有 ' + result.unresolved + ' 个场景的过滤条件需核实。' : ''}
          仅追踪可解析的物理字段关系。
        </small>
      </div>
      <table>
        <thead>
          <tr>
            <th>源表 / 字段</th>
            <th>字典 / 映射源类型</th>
            <th>取数关系</th>
            <th>目标字段 / 场景</th>
            <th>检查结论</th>
            <th>定位</th>
          </tr>
        </thead>
        <tbody>
          {result.items.map((r, i) => (
            <tr key={i}>
              <td title={r.table + '.' + r.field}>
                <b>{r.field}</b>
                <small>{r.table}</small>
              </td>
              <td>
                {r.customerType || '—'}
                <small>{r.sourceType || '—'}</small>
              </td>
              <td title={r.rule}>
                {r.role}
                <small>{r.rule}</small>
              </td>
              <td title={r.target + '.' + r.targetField}>
                <b>{r.targetField || r.target}</b>
                <small>
                  {r.label}　{r.scene} · {r.sceneName}
                </small>
              </td>
              <td title={r.hint}>
                {tag(r.status)}
                <small>{r.hint}</small>
              </td>
              <td>
                <button
                  className="link"
                  disabled={dirty}
                  onClick={() => visit(result.book, r.sheet, r.rowNo)}
                >
                  {r.sheet} · {r.rowNo}
                  <ArrowUpRight size={13} />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

type Props = CustomerProps & {
  request: '' | 'new' | 'collect' | 'batch'
  consumed: () => void
  revision: number
}
export default function CustomerDesk(props: Props) {
  const { actor, project, message, edit, visit, caseRefresh, focus, request, consumed, revision, dirty } =
    props
  const rights = useAccess()
  const [catalog, load] = useState<Catalog>()
  const [id, select] = useState(focus?.id || '')
  const [details, set] = useState<Details>()
  const [modal, open] = useState<string>(request || (focus?.collection ? 'collect' : ''))
  const [collection, track] = useState(focus?.collection || '')
  const [changed, bump] = useState(0)
  const [query, search] = useState(focus?.term || '')
  const [filter, scope] = useState(focus?.removed ? '移除' : 'current')
  const [view, show] = useState(focus?.removed ? '对比上版' : '字段明细')
  const [table, restrict] = useState('')
  const [field, inspect] = useState<Field>()
  const [locked, lock] = useState('')
  const [status, only] = useState('')
  const [page, choose] = useState(1)
  const [book, compare] = useState(0)
  const [stamp, confirm] = useState('')
  const [results, display] = useState<Page<Field> | Impact>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const entries = catalog?.items || []
  const systems = [...new Set(entries.map((r) => r.system))]
  const edition = entries.find((v) => v.id === id) || entries[0]
  const versions = entries.filter((v) => v.system === edition?.system)
  const books = catalog?.books || []
  const latest = books[0]?.version || 0
  const target = book || latest
  const selected = edition?.id
  const active = details && details.asset.id === selected ? details : undefined
  const isImpact = view === '映射影响'
  const showing = view !== '归档依据'
  const diff = view === '对比上版'
  const params = JSON.stringify(
    isImpact
      ? { id: selected, book: target, address: locked, q: query, status, page }
      : { id: selected, q: query, view: filter, table, page },
  )
  const reload = () => bump((v) => v + 1)
  const close = () => {
    open('')
    inspect(undefined)
  }
  function reset(view = '字段明细', key = 'current') {
    search('')
    scope(key)
    restrict('')
    choose(1)
    only('')
    lock('')
    show(view)
  }
  const switchVersion = (key: string) => {
    select(key)
    reset()
  }
  useEffect(() => {
    if (request) {
      track('')
      open(request)
      consumed()
    }
  }, [request])
  useEffect(() => {
    let live = true
    fail('')
    customer<Catalog>(project, 'versions')
      .then((r) => {
        if (live) load(r)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, changed, revision])
  useEffect(() => {
    if (!selected) return
    let live = true
    customer<Details>(project, 'detail', { id: selected })
      .then((d) => {
        if (live) set(d)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, selected, changed, revision])
  useEffect(() => {
    if (!showing || !selected || (isImpact && !target)) return
    let live = true
    wait(true)
    display(undefined)
    fail('')
    const timer = window.setTimeout(
      () => {
        customer<Page<Field> | Impact>(project, isImpact ? 'impact' : 'fields', JSON.parse(params))
          .then((r) => {
            if (live) {
              display(r)
              confirm(params)
            }
          })
          .catch((e) => {
            if (live) fail(e.message)
          })
          .finally(() => {
            if (live) wait(false)
          })
      },
      query ? 210 : 0,
    )
    return () => {
      live = false
      window.clearTimeout(timer)
    }
  }, [project, params, caseRefresh, changed, revision, showing, isImpact])
  const pages = results ? Math.ceil(results.total / results.size) : 0
  const resultsReady = stamp === params && results && 'counts' in results === isImpact ? results : undefined
  const actions = active
    ? {
        ...props,
        close,
        changed: () => {
          reload()
          void props.refresh().catch(() => message('请刷新问题台账'))
        },
        details: active,
      }
    : undefined
  return (
    <div className="md-root">
      {error && (
        <div className="bw-error" role="alert">
          {error}
        </div>
      )}
      {!catalog && !error ? (
        <div className="md-empty">
          <Spinner />
          读取项目字典
        </div>
      ) : !edition ? (
        <div className="md-empty">
          <Database size={32} />
          <h2>按源系统建立客户数据字典</h2>
          <p>
            保留每版定义、物理表结构和业务含义。
            <br />
            版本变更后，可查看对目标字段、取数场景和关联键的影响。
          </p>
          <div className="md-actions">
            {rights.can('mapping') && (
              <button className="primary" onClick={() => open('new')}>
                <FileUp size={15} />
                导入首份字典
              </button>
            )}

            <button className="secondary" onClick={template}>
              <Download size={15} />
              下载模板
            </button>
          </div>
          <small>
            <LockKeyhole size={13} />
            原始数据字典仅保存在本项目
          </small>
        </div>
      ) : (
        <>
          <div className="md-head">
            <div className="md-actions">
              <Database size={16} />
              <select
                aria-label="选择源系统"
                value={edition.system}
                onChange={(e) => switchVersion(entries.find((v) => v.system === e.target.value)!.id)}
              >
                {systems.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
              <select
                aria-label="选择字典版本"
                value={edition.id}
                onChange={(e) => switchVersion(e.target.value)}
              >
                {versions.map((v, i) => (
                  <option value={v.id} key={v.id}>
                    V{v.version}
                    {i === 0 ? ' · 最新' : ''}
                  </option>
                ))}
              </select>
              <small>
                {edition.actor} · {formatTime(edition.created)}
              </small>
            </div>
            <div className="md-actions">
              {rights.can('internal') && (
                <button className="secondary" disabled={!active} onClick={() => open('export')}>
                  <Download size={14} />
                  内部导出
                </button>
              )}
              {rights.can('mapping') && (
                <button
                  className="secondary"
                  disabled={!active?.latest || dirty}
                  onClick={() => open('adopt')}
                >
                  <FileSpreadsheet size={15} />
                  引用到工作簿
                </button>
              )}
            </div>
          </div>
          {dirty && <div className="md-alert">ETL 工作簿有未保存的修改，请先保存后再引用或定位。</div>}
          {active && !active.latest && (
            <div className="md-alert">正在查阅历史字典，仅最新版本可更新工作簿来源定义。</div>
          )}
          <Stats
            edition={edition}
            filter={isImpact || !showing ? '' : filter}
            change={(key) => reset(key === 'current' ? '字段明细' : '对比上版', key)}
          />
          <div className="md-nav">
            {['字段明细', '对比上版', '映射影响', '归档依据'].map((v, i) => {
              const Glyph = [Table2, History, GitBranch, FolderOpen][i]
              return (
                <button
                  key={v}
                  aria-pressed={v === view}
                  onClick={() => reset(v, i === 1 ? 'changed' : 'current')}
                >
                  <Glyph size={15} />
                  {v}
                </button>
              )
            })}
            <small>{edition.parent ? '相对上一版 V' + (edition.version - 1) : '本版为首个快照'}</small>
          </div>
          {active && !showing ? (
            <Trace
              collect={(id) => {
                track(id)
                open('collect')
              }}
              details={active}
              visit={visit}
              dirty={dirty}
            />
          ) : isImpact && !target ? (
            <div className="md-empty">
              <GitBranch size={25} />
              <h3>还没有归档工作簿</h3>
              <small>可从客户字典引用字段，再在 ETL 开发中补齐目标与映射。</small>
            </div>
          ) : (
            showing && (
              <>
                <div className="pa-controls">
                  <label className="pa-search">
                    <Search size={15} />
                    <input
                      maxLength={128}
                      value={query}
                      placeholder={isImpact ? '源表、目标字段或场景' : '物理表、字段、类型或业务含义'}
                      onChange={(e) => {
                        search(e.target.value)
                        choose(1)
                      }}
                    />
                    {!!query && (
                      <button
                        aria-label="清空元数据搜索"
                        onClick={() => {
                          search('')
                          choose(1)
                        }}
                      >
                        <X size={14} />
                      </button>
                    )}
                  </label>
                  {isImpact ? (
                    <>
                      <select
                        aria-label="选择影响分析工作簿"
                        value={target}
                        onChange={(e) => {
                          compare(+e.target.value)
                          choose(1)
                        }}
                      >
                        {books.map((b) => (
                          <option value={b.version} key={b.version}>
                            工作簿 V{b.version}
                            {b.version === latest ? ' · 最新' : ''}
                          </option>
                        ))}
                      </select>
                      <select
                        aria-label="检查结论"
                        value={status}
                        onChange={(e) => {
                          only(e.target.value)
                          choose(1)
                        }}
                      >
                        <option value="">全部结论</option>
                        {['未匹配', '类型不一致', '定义变化', '待补定义', '待认领', '一致'].map((s) => (
                          <option key={s}>{s}</option>
                        ))}
                      </select>
                      {locked && (
                        <button
                          className="md-chip"
                          onClick={() => {
                            lock('')
                            choose(1)
                          }}
                        >
                          {locked}
                          <X size={13} />
                        </button>
                      )}
                    </>
                  ) : (
                    <>
                      <select
                        value={table}
                        aria-label="筛选物理表"
                        onChange={(e) => {
                          restrict(e.target.value)
                          choose(1)
                        }}
                      >
                        <option value="">全部源表</option>
                        {active?.tables
                          .filter((t) => diff || t.fields !== t.removed)
                          .map((t) => (
                            <option key={t.table} value={t.table}>
                              {t.table}　{t.name}
                            </option>
                          ))}
                      </select>
                      {diff && (
                        <select
                          aria-label="筛选变化"
                          value={filter}
                          onChange={(e) => {
                            scope(e.target.value)
                            choose(1)
                          }}
                        >
                          <option value="changed">全部变化</option>
                          <option value="risk">高风险变化</option>
                          {['新增', '变更', '移除', '未变'].map((k) => (
                            <option key={k}>{k}</option>
                          ))}
                        </select>
                      )}
                    </>
                  )}
                  {busy && <Spinner />}
                  {resultsReady && (
                    <div className="md-pager">
                      <small>共 {count(resultsReady.total)} 项</small>
                      {pages > 1 && (
                        <>
                          <button
                            disabled={page === 1 || busy}
                            title="上一页"
                            onClick={() => choose(page - 1)}
                          >
                            <ChevronLeft size={15} />
                          </button>
                          {page} / {count(pages)}
                          <button
                            disabled={page === pages || busy}
                            title="下一页"
                            onClick={() => choose(page + 1)}
                          >
                            <ChevronRight size={15} />
                          </button>
                        </>
                      )}
                    </div>
                  )}
                </div>
                <div
                  className={'md-grid ' + (isImpact ? 'md-lineage' : 'md-defs')}
                  key={params}
                  aria-busy={busy}
                >
                  {resultsReady &&
                    ('counts' in resultsReady ? (
                      <Relations result={resultsReady} visit={visit} dirty={dirty} />
                    ) : (
                      <Fields
                        diff={diff}
                        result={resultsReady}
                        inspect={(v) => {
                          inspect(v)
                          open('field')
                        }}
                      />
                    ))}
                  {resultsReady && !resultsReady.total && (
                    <div className="md-empty">
                      {isImpact
                        ? '未找到符合条件的字段引用，请核实源系统、库表名和别名。'
                        : '未找到匹配的字段定义'}
                      {(query || locked || table || status) && (
                        <button className="link" onClick={() => reset(view, diff ? 'changed' : 'current')}>
                          清除筛选
                          <ArrowRight size={13} />
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </>
            )
          )}
        </>
      )}
      {modal === 'collect' && (
        <CollectionDesk
          project={project}
          actor={actor}
          initial={edition?.system}
          focus={collection}
          close={close}
          accepted={reload}
          refresh={props.refresh}
          inspect={(key) => {
            close()
            switchVersion(key)
            reload()
          }}
        />
      )}
      {modal === 'batch' && (
        <CustomerBatch
          project={project}
          actor={actor}
          systems={systems}
          close={close}
          saved={(key, n) => {
            close()
            switchVersion(key)
            reload()
            message('已完成 ' + n + ' 个系统的字典归档，可前往业务分析生成初稿')
          }}
        />
      )}
      {modal === 'new' && (
        <CustomerImport
          project={project}
          actor={actor}
          systems={systems}
          initial={edition?.system}
          close={close}
          saved={(key) => {
            close()
            switchVersion(key)
            reload()
            message('客户字典已归档，可核对版本变化和映射影响')
          }}
        />
      )}
      {modal === 'adopt' && actions && (
        <AdoptionDialog
          {...actions}
          initialTable={table}
          book={latest}
          done={(v) => {
            close()
            reload()
            message('来源定义已保存至工作簿 V' + v)
            visit(v, '源字段目录')
          }}
        />
      )}
      {modal === 'export' && actions && <ExportDialog {...actions} book={target} />}
      {modal === 'field' && field && actions && (
        <FieldDialog
          {...actions}
          field={field}
          edit={edit}
          inspect={() => {
            close()
            reset('映射影响')
            lock(field.address)
          }}
        />
      )}
    </div>
  )
}
