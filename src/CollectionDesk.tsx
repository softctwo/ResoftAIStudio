import { useEffect, useState } from 'react'
import {
  ArrowRight,
  Check,
  ChevronLeft,
  CircleCheck,
  ClipboardList,
  DatabaseZap,
  Download,
  FileSearch,
  FileUp,
  Plus,
  Search,
  ShieldCheck,
  TableProperties,
  TicketPlus,
} from 'lucide-react'
import { customer, exportMetadata, type Coverage, type Snapshot, type Catalog } from './customer'
import { CustomerImport } from './CustomerImport'
import { Overlay, Spinner } from './common'
import { formatTime } from './domain'
import { useAccess } from './Access'
import './collection.css'

const engines = {
  postgres: 'PostgreSQL',
  oracle: 'Oracle',
  mysql: 'MySQL',
  sqlite: 'SQLite',
  db2: 'DB2',
  gauss: 'GaussDB',
  dameng: '达梦',
  hive: 'Hive',
}
const schemas = {
  postgres: 'public',
  oracle: 'ODS',
  mysql: 'ods',
  sqlite: 'main',
  db2: 'ODS',
  gauss: 'public',
  dameng: 'ODS',
  hive: 'ods',
}
type Key = keyof typeof engines
type Props = {
  project: string
  actor: string
  initial?: string
  focus?: string
  close: () => void
  accepted: () => void
  refresh: () => Promise<void>
  inspect: (id: string) => void
}
type Task = {
  id: string
  actor: string
  system: string
  state: '待回收' | '已回收' | '已验收' | '已取消'
  created: number
  schema: string
  dialect: Key
}
type Index = {
  items: (Task & { count: number; batch: string; part: number; parts: number })[]
  books: Catalog['books']
  systems: string[]
}
type Answer = Coverage & {
  at: number
  actor: string
  asset: string
  name: string
  sha: string
  version: number
  note: string
  duplicate: boolean
  summary: Snapshot
}
type Detail = Task & {
  tables: string[]
  version: number
  book: number
  query: string
  sha: string
  comments: boolean
  expected: number
  uncertain: number
  outside: number
  excluded: string[]
  reply: (Answer & { staged?: boolean }) | null
  issue?: { id: string; status: string }
  token?: string
  batch?: string
  part?: number
  parts?: number
  scope?: string[]
  tickets?: { id: string; part: number; tables: string[]; query: string; sha: string }[]
}
type Draft = {
  system: string
  dialect: Key
  schema: string
  book: number
  actor: string
  comments: boolean
  names: string
}
type Suggest = { tables: string[]; version: number; baseline: string[]; fields: number; uncertain: number }
const split = (s: string) =>
  s
    .trim()
    .split(/[\s，,；;]+/)
    .filter(Boolean)
const build = (initial: string, actor: string, book: number): Draft => ({
  system: initial,
  dialect: 'postgres',
  schema: 'public',
  names: '',
  actor,
  book,
  comments: false,
})

function SnapshotHead({ data: d }: { data: Detail }) {
  return (
    <>
      <div className="gc-title">
        <div>
          <h3>
            {d.system}
            <span>/</span>
            <code>{d.schema}</code>
          </h3>
          <small>
            {engines[d.dialect]}　·　{d.actor}　·　{formatTime(d.created)}
          </small>
        </div>
        <span className={'gc-tag gc-' + d.state}>{d.token ? '预览中' : d.state}</span>
      </div>
      <div className="gc-stats">
        {[
          [
            '采集对象',
            (d.scope?.length || d.tables.length) +
              ' 张表' +
              ((d.parts || 1) > 1 ? ' · 第 ' + (d.part || 1) + '/' + d.parts + ' 单' : ''),
          ],
          ['字典基线', d.version ? 'V' + d.version : '首次建档'],
          ['取数依据', d.book ? '工作簿 V' + d.book : '手工指定'],
          ['范围内引用', d.expected + ' 个字段'],
        ].map(([t, v]) => (
          <div key={t}>
            <small>{t}</small>
            <b>{v}</b>
          </div>
        ))}
      </div>
      <div className="gc-objects">
        {d.tables.slice(0, 24).map((t) => (
          <code key={t}>{t}</code>
        ))}
        {d.tables.length > 24 && <small>等 {d.tables.length} 张</small>}
      </div>
      {!!(d.outside || d.uncertain) && (
        <div className="gc-alert">
          工作簿另有 {d.outside} 个字段不在本单范围
          {d.excluded.length ? '（' + d.excluded.join('、') + '）' : ''}，{d.uncertain}{' '}
          项引用来源待确认。以上均未计入本次验收。
        </div>
      )}
    </>
  )
}

function Proof({ data: d }: { data: Detail }) {
  const a = d.reply!
  if (d.state === '已取消')
    return (
      <div className="gc-coverage">
        <b>已取消采集</b>
        {a.note}
        <small>
          {a.actor}　{formatTime(a.at)}
        </small>
      </div>
    )
  if (d.state === '已回收')
    return (
      <div className="gc-coverage">
        <b>已回收，等待同批其余采集单</b>
        {a.note}
        <small>
          {a.actor}　{formatTime(a.at)}　回传 SHA-256　{a.sha}
        </small>
      </div>
    )
  return (
    <div className="gc-proof">
      <div className="gc-row">
        <b>
          <CircleCheck size={16} /> 已验收 · {a.duplicate ? '沿用' : '归档'} V{a.version}
        </b>
        <small>
          {a.actor}　{formatTime(a.at)}
        </small>
      </div>
      <span>
        {a.name} · 共 {a.summary.fields} 个字段，新增 {a.summary.added}，变更 {a.summary.modified}，移除{' '}
        {a.summary.removed}
      </span>
      <small>回传 SHA-256　{a.sha}</small>
      {a.note && <p>{a.note}</p>}
      <b>
        取数核对　命中 {a.matched} 个 · 缺少 {a.missing} 个
      </b>
      {!!a.missing && (
        <div className="gc-alert">待核实（前 18 项）　{a.examples.map((v) => v.join('.')).join('、')}</div>
      )}
      {!!a.inherited && (
        <small>
          已沿用 {a.inherited} 项业务定义，{a.preserved} 项与回传注释不同。请在授权项目内查阅原件。
        </small>
      )}
      {d.issue && (
        <b>
          问题 {d.issue.id.slice(0, 8)} · {d.issue.status}
        </b>
      )}
    </div>
  )
}

export default function CollectionDesk({
  project,
  actor,
  initial,
  focus,
  close,
  accepted,
  refresh,
  inspect,
}: Props) {
  const rights = useAccess()
  const mapping = rights.can('mapping')
  const [index, list] = useState<Index>()
  const [key, select] = useState(focus || '')
  const [draft, edit] = useState<Draft>()
  const [plan, display] = useState<Detail>()
  const [catalog, suggest] = useState<Suggest>()
  const [version, reload] = useState(0)
  const [status, filter] = useState('')
  const [term, search] = useState('')
  const [mark, authorize] = useState(false)
  const [reason, note] = useState('')
  const [owner, assign] = useState('')
  const [action, act] = useState('')
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [notice, toast] = useState('')
  const reset = () => {
    fail('')
    toast('')
    authorize(false)
    note('')
    assign('')
    act('')
    display(undefined)
    suggest(undefined)
  }
  const open = (id: string) => {
    if (busy) return
    reset()
    edit(undefined)
    select(id)
    reload((x) => x + 1)
  }
  function start(i: Index = index!) {
    reset()
    select('')
    edit(build(initial || i.systems[0] || '', actor, i.books[0]?.version || 0))
  }
  useEffect(() => {
    let live = true
    wait(true)
    customer<Index>(project, 'collectList')
      .then(async (i) => {
        if (!live) return
        list(i)
        const id = key || i.items[0]?.id
        if (id) {
          const d = await customer<Detail>(project, 'collectDetail', { id })
          if (live) {
            select(id)
            display(d)
          }
        } else if (mapping) start(i)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
      .finally(() => {
        if (live) wait(false)
      })
    return () => {
      live = false
    }
  }, [project, version])
  async function run(task: () => Promise<void>) {
    wait(true)
    fail('')
    toast('')
    try {
      await task()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const patch = (change: Partial<Draft>) => {
    edit({ ...draft!, ...change })
    display(undefined)
    authorize(false)
    fail('')
    if ('book' in change || 'system' in change) suggest(undefined)
  }
  const setEngine = (dialect: Key) => patch({ dialect, schema: schemas[dialect], comments: false })
  const tables = split(draft?.names || '')
  const params = draft
    ? {
        system: draft.system,
        actor: draft.actor,
        schema: draft.schema,
        comments: draft.comments,
        book: draft.book,
        dialect: draft.dialect,
        tables,
      }
    : { tables }
  async function apply() {
    if (!plan) {
      const d = await customer<Detail>(project, 'collectPlan', params)
      display(d)
      authorize(false)
    } else if (draft) {
      const result = await customer<Detail>(project, 'collectCreate', {
        ...params,
        book: plan.book,
        id: plan.id,
        token: plan.token,
        confirmed: mark,
      })
      select(result.id)
      reset()
      filter('')
      search('')
      edit(undefined)
      reload((x) => x + 1)
    } else if (action === 'cancel') {
      const updated = await customer<Detail>(project, 'collectCancel', { id: key, actor, reason })
      reset()
      display(updated)
      reload((x) => x + 1)
    } else if (action === 'issue') {
      await customer(project, 'collectIssue', { id: key, actor, owner })
      reset()
      reload((x) => x + 1)
      await refresh()
    } else if (action === 'export') {
      await exportMetadata(project, key, 0, finished ? 'collectReport' : 'collectPackage')
      toast(finished ? '已生成内部验收底稿' : '已生成采集包，请按项目批准的渠道交接')
      act('')
      authorize(false)
    }
  }
  const pending = plan?.state === '待回收'
  const staged = plan?.state === '已回收'
  const canPrepare =
    !!draft?.system.trim() &&
    !!draft.actor.trim() &&
    !!draft.schema.trim() &&
    tables.length > 0 &&
    tables.length <= 5000
  const items = index?.items.filter(
    (t) =>
      (!status || status === t.state) &&
      [t.id, t.actor, t.system, t.schema].join(' ').toLowerCase().includes(term.toLowerCase()),
  )
  const finished = plan?.state === '已验收'
  const receiving = plan && action === 'collect'
  if (receiving)
    return (
      <CustomerImport
        project={project}
        actor={actor}
        systems={[]}
        initial={plan.system}
        collect={plan}
        close={() => act('')}
        saved={() => {
          accepted()
          open(plan.id)
        }}
      />
    )
  return (
    <Overlay
      size="results gc-window"
      title={
        <>
          <DatabaseZap size={18} />
          元数据采集任务
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <small role={error ? 'alert' : 'status'} className={error ? 'gc-fail' : ''}>
            {busy ? <Spinner /> : error || notice || '本地生成查询 · 无需数据库账号或连接'}
          </small>
          {draft ? (
            <>
              {plan && (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => {
                    display(undefined)
                    authorize(false)
                    fail('')
                  }}
                >
                  <ChevronLeft size={14} />
                  调整范围
                </button>
              )}
              <button
                className="primary"
                disabled={busy || !canPrepare || (!!plan && !mark)}
                onClick={() => run(apply)}
              >
                {plan ? <Check size={15} /> : <FileSearch size={15} />}
                {plan
                  ? plan.tickets && plan.tickets.length > 1
                    ? '登记 ' + plan.tickets.length + ' 张采集单'
                    : '登记采集单'
                  : '预览采集 SQL'}
              </button>
            </>
          ) : action ? (
            <>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => {
                  act('')
                  authorize(false)
                  fail('')
                }}
              >
                返回
              </button>
              <button
                className="primary"
                disabled={
                  busy || (action === 'export' ? !mark : action === 'issue' ? !owner.trim() : !reason.trim())
                }
                onClick={() => run(apply)}
              >
                {action === 'cancel'
                  ? '确认取消任务'
                  : action === 'export'
                    ? finished
                      ? '下载验收底稿'
                      : '下载采集包'
                    : '确认登记问题'}
              </button>
            </>
          ) : (
            plan && (
              <>
                {(pending || staged) && mapping && (
                  <button disabled={busy} className="link" onClick={() => act('cancel')}>
                    取消任务
                  </button>
                )}
                {pending && rights.can('internal') && (
                  <button disabled={busy} className="secondary" onClick={() => act('export')}>
                    <Download size={14} />
                    导出采集包
                  </button>
                )}
                {pending && mapping && (
                  <button disabled={busy} className="primary" onClick={() => act('collect')}>
                    <FileUp size={14} />
                    回收验收
                  </button>
                )}
                {finished && rights.can('internal') && (
                  <button disabled={busy} className="secondary" onClick={() => act('export')}>
                    <Download size={14} />
                    验收底稿
                  </button>
                )}
                {finished && !!plan.reply?.missing && !plan.issue && rights.can('issue') && (
                  <button disabled={busy} className="secondary" onClick={() => act('issue')}>
                    <TicketPlus size={15} />
                    登记缺口
                  </button>
                )}
                {finished && (
                  <button className="primary" disabled={busy} onClick={() => inspect(plan.reply!.asset)}>
                    查看字典 V{plan.reply!.version}
                    <ArrowRight size={14} />
                  </button>
                )}
              </>
            )
          )}
        </>
      }
    >
      <div className="gc-columns">
        <section className="gc-index">
          <div className="gc-row">
            <b>
              <ClipboardList size={15} />
              任务记录 {index?.items.length || 0}
            </b>
            {mapping && (
              <button className="link" onClick={() => start()} disabled={!index || busy || !!draft}>
                <Plus size={14} />
                新建采集
              </button>
            )}
          </div>
          <div className="gc-search">
            <Search size={14} />
            <input
              aria-label="搜索采集单"
              placeholder="系统、模式或任务号"
              value={term}
              onChange={(e) => search(e.target.value)}
            />
          </div>
          <select aria-label="任务状态" value={status} onChange={(e) => filter(e.target.value)}>
            <option value="">全部状态</option>
            {['待回收', '已回收', '已验收', '已取消'].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
          <div className="gc-list">
            {draft && (
              <div className="gc-draft">
                <Plus size={14} />
                新建采集单
              </div>
            )}
            {items?.map((t) => (
              <button
                key={t.id}
                disabled={busy}
                className={t.id === key ? 'active' : ''}
                onClick={() => open(t.id)}
              >
                <span>
                  <b>{t.system}</b>
                  <span className={'gc-tag gc-' + t.state}>{t.state}</span>
                </span>
                <span>
                  {engines[t.dialect]} · {t.schema} · {t.count} 表
                  {t.parts > 1 ? ' · 第 ' + t.part + '/' + t.parts + ' 单' : ''}
                </span>
                <small>
                  {t.id.slice(0, 10)} · {formatTime(t.created)}
                </small>
              </button>
            ))}
            {!busy && !items?.length && (
              <small>
                {index?.items.length ? '没有匹配的采集单' : '尚未登记任务。采集单和验收记录仅保存在本项目。'}
              </small>
            )}
          </div>
        </section>
        <section className="gc-body" key={action || plan?.id || 'draft'}>
          {plan ? (
            <>
              <SnapshotHead data={plan} />
              {plan.reply && <Proof data={plan} />}
              {action === 'issue' && (
                <label>
                  核查责任人
                  <input
                    value={owner}
                    maxLength={40}
                    onChange={(e) => assign(e.target.value)}
                    placeholder="核实字段、别名或可见性"
                  />
                </label>
              )}
              {action === 'cancel' && (
                <label>
                  取消原因
                  <input
                    value={reason}
                    maxLength={240}
                    onChange={(e) => note(e.target.value)}
                    placeholder="说明原因并通知接收人停用原采集单"
                  />
                </label>
              )}
              {(draft || action === 'export') && (
                <label className="gc-check">
                  <input type="checkbox" checked={mark} onChange={(e) => authorize(e.target.checked)} />
                  {draft
                    ? '已复核范围和脚本，并获得采集这些定义的授权'
                    : finished
                      ? '已核实项目内导出权限，底稿含取数来源、Mapping 定位和问题归属'
                      : '已获授权交付包含物理表名、已引用字段、查询和回传说明的采集包'}
                </label>
              )}
              {plan.tickets && plan.tickets.length > 1 ? (
                plan.tickets.map((ticket) => (
                  <details className="gc-sql" key={ticket.id} open={!action}>
                    <summary>
                      第 {ticket.part}/{plan.tickets!.length} 单　{ticket.tables.length} 张表　·　
                      {plan.comments ? '包含列注释' : '不含列注释'}
                    </summary>
                    <pre>{ticket.query}</pre>
                    <small>任务号　{ticket.id}</small>
                    <small>SQL SHA-256　{ticket.sha}</small>
                  </details>
                ))
              ) : (
                <details className="gc-sql" open={pending && !action}>
                  <summary>只读 SQL　·　{plan.comments ? '包含列注释' : '不含列注释'}</summary>
                  <pre>{plan.query}</pre>
                </details>
              )}
              <div className="gc-digest">
                <small>任务号　{plan.id}</small>
                <small>SQL SHA-256　{plan.sha}</small>
              </div>
            </>
          ) : draft ? (
            <fieldset disabled={busy}>
              <div className="gc-title">
                <div>
                  <h3>确定采集范围</h3>
                  <small>由 DBA 在授权环境执行只读查询，再回传结构清单。</small>
                </div>
                <ShieldCheck size={26} />
              </div>
              <div className="gc-inputs">
                <label>
                  源系统
                  <input
                    list="gc-systems"
                    placeholder="与 Mapping 中的名称一致"
                    value={draft.system}
                    maxLength={64}
                    onChange={(e) => patch({ system: e.target.value })}
                  />
                  <datalist id="gc-systems">
                    {index?.systems.map((s) => (
                      <option key={s} value={s} />
                    ))}
                  </datalist>
                </label>
                <label>
                  取数工作簿
                  <select value={draft.book} onChange={(e) => patch({ book: +e.target.value })}>
                    <option value="0">不引用工作簿</option>
                    {index?.books.map((b) => (
                      <option key={b.version} value={b.version}>
                        V{b.version} · {b.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  数据库
                  <select value={draft.dialect} onChange={(e) => setEngine(e.target.value as Key)}>
                    {(Object.keys(engines) as Key[]).map((k) => (
                      <option key={k} value={k}>
                        {engines[k]}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  库或模式
                  <input
                    value={draft.schema}
                    maxLength={128}
                    disabled={draft.dialect === 'sqlite'}
                    onChange={(e) => patch({ schema: e.target.value })}
                  />
                </label>
              </div>
              <div className="gc-row">
                <b>
                  <TableProperties size={15} />
                  物理表清单　{tables.length} / 5000
                </b>
                <button
                  className="secondary"
                  disabled={!draft.system.trim()}
                  onClick={() =>
                    run(async () => {
                      const result = await customer<Suggest>(project, 'collectSuggest', {
                        system: draft.system,
                        book: draft.book,
                      })
                      const names = new Map([...result.tables, ...tables].map((t) => [t.toLowerCase(), t]))
                      patch({ names: Array.from(names.values()).join('\n') })
                      suggest(result)
                    })
                  }
                >
                  从字典和映射补齐
                </button>
              </div>
              {catalog && (
                <div className="gc-alert info">
                  {catalog.version
                    ? '字典 V' + catalog.version + ' 包含 ' + catalog.baseline.length + ' 张基线表'
                    : '暂无字典基线'}
                  ，工作簿有 {catalog.fields} 个明确引用列，{catalog.uncertain}{' '}
                  个待确认。请按实际目录调整大小写。
                </div>
              )}
              <textarea
                aria-label="物理表清单"
                rows={5}
                spellCheck={false}
                placeholder={'每行一张表，使用数据库目录中的实际名称\n例如 t_ledger 或 ods.t_ledger'}
                value={draft.names}
                onChange={(e) => patch({ names: e.target.value })}
              />
              <div className="gc-row">
                <small>
                  每单一个模式。超过 500 张表时按每单最多 500 张拆单，全部回传后合并验收。更新字典须覆盖上版全量表。
                </small>
                <span>
                  <button className="link" onClick={() => patch({ names: draft.names.toLowerCase() })}>
                    转小写
                  </button>
                  　
                  <button className="link" onClick={() => patch({ names: draft.names.toUpperCase() })}>
                    转大写
                  </button>
                </span>
              </div>
              <div className="gc-inputs">
                <label>
                  经办人
                  <input
                    maxLength={40}
                    disabled={rights.team}
                    value={draft.actor}
                    onChange={(e) => patch({ actor: e.target.value })}
                  />
                </label>
                {draft.dialect !== 'sqlite' && (
                  <label className="gc-check">
                    <input
                      type="checkbox"
                      checked={draft.comments}
                      onChange={(e) => patch({ comments: e.target.checked })}
                    />
                    获准带回列注释
                  </label>
                )}
              </div>
            </fieldset>
          ) : (
            <small>{busy ? '正在读取采集任务' : '尚无采集记录'}</small>
          )}
        </section>
      </div>
    </Overlay>
  )
}
