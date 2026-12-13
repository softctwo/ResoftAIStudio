import { useState } from 'react'
import {
  ArrowRight,
  BookOpen,
  Check,
  ChevronRight,
  ClipboardCopy,
  Download,
  FileText,
  FolderSearch,
  Layers,
  Library,
  Search,
  Sparkles,
  Upload,
  Workflow,
  X,
} from 'lucide-react'
import { Overlay, Spinner } from '../common'
import { useAccess } from '../Access'
import { formatTime } from '../domain'
import {
  at,
  categories,
  identity,
  kinds,
  local,
  num,
  period,
  refLabel,
  type Article,
  type Context,
  type DocumentInfo,
  type Kind,
  type SearchResult,
  type Topics,
} from './reference'
import { copy, EvidenceList, Hints, KindMark, Loading, None, Pages, useQuery } from './Shared'

function joinNote(c: Context, x: SearchResult, q: string) {
  const lines = [
    c.filter.demo ? '合成演练资料，仅供学习' : '项目内部查证材料',
    q,
    '适用日期 ' + c.filter.asof,
    ...x.flags,
  ]
  for (const path of x.paths) {
    const d = c.catalog.docs.find((v) => v.id === path.doc)
    if (d) {
      lines.push('', '《' + d.title + '》' + d.meta.release + ' · SHA-256 ' + d.sha)
      for (const s of path.steps)
        lines.push(
          s.left + ' → ' + s.right + ' · ' + s.shape + ' · ' + s.sheet + ' 第 ' + s.source + ' 行',
          s.condition,
        )
    }
  }
  const used = new Set<string>()
  for (const item of x.items) {
    if (used.has(item.doc)) continue
    used.add(item.doc)
    lines.push('', item.ref + ' ' + item.quote, refLabel(item))
  }
  return lines.join('\n')
}

function Routes({ c, x }: { c: Context; x: SearchResult }) {
  return (
    <>
      {x.paths.map((path, i) => {
        const doc = c.catalog.docs.find((v) => v.id === path.doc)
        if (!doc) return null
        return (
          <div className="ref-block ref-join" key={i}>
            <div className="ref-line">
              <h3>{path.steps.length > 1 ? '经中间表关联' : '直接关联'}</h3>
              <small>
                {doc.title} · {doc.meta.release}
              </small>
            </div>
            {path.steps.map((s) => (
              <div key={s.line + '-' + s.n}>
                <div className="ref-line">
                  <b>{s.left}</b>
                  <ArrowRight size={14} />
                  <b>{s.right}</b>
                  <span className="ref-tag dictionary">{s.shape}</span>
                  <span className="ref-grow" />
                  <button
                    className="ref-link"
                    onClick={() => c.read({ id: path.doc, n: s.n, sha: s.sha, line: s.line })}
                  >
                    {s.sheet} 第 {s.source} 行
                  </button>
                </div>
                <code>{s.condition}</code>
              </div>
            ))}
          </div>
        )
      })}
    </>
  )
}

export function Find({
  c,
  seed,
  browse,
  demo,
  busy,
}: {
  c: Context
  seed: string
  browse: (v: Kind) => void
  demo: () => Promise<void>
  busy: boolean
}) {
  const access = useAccess()
  const [q, write] = useState(seed)
  const [mode, set] = useState<'ask' | 'search'>('ask')
  const [use, model] = useState(c.model)
  const [run, start] = useState({ query: seed, op: 'ask', model: c.model, i: 0 })
  const { filter, catalog } = c
  const docs = catalog.docs.filter(
    (d) => d.current && d.demo === filter.demo && (!filter.space || filter.space === d.space),
  )
  const recent = docs.filter(
    (d) =>
      (!filter.kind || d.kind === filter.kind) &&
      Object.entries(filter.facets).every(([k, v]) => !v || at(d, k) === v),
  )
  const { value: x, error } = useQuery<SearchResult>(
    c.request,
    run.op,
    { ...filter, q: run.query, model: run.op === 'ask' && run.model },
    !!run.query,
    [run.i, catalog.docs.map((v) => [v.id, v.version])],
  )
  const search = (s: string) => {
    if (s.trim()) {
      write(s.trim())
      start({ query: s.trim(), op: mode, model: use, i: run.i + 1 })
    }
  }
  return (
    <>
      <div className="ref-search-block">
        <div className="ref-line">
          <div className="ref-segment">
            <button aria-pressed={mode === 'ask'} onClick={() => set('ask')}>
              <Sparkles size={15} />
              智能查证
            </button>
            <button aria-pressed={mode === 'search'} onClick={() => set('search')}>
              <FileText size={15} />
              原文检索
            </button>
          </div>
          {mode === 'ask' && (
            <label className="ref-flag" title="仅向本机模型提供提问和候选实体，用于优先选库">
              <input
                type="checkbox"
                disabled={!c.model}
                checked={c.model && use}
                onChange={(e) => model(e.target.checked)}
              />
              {c.model ? '本机模型辅助选库' : '当前使用本地索引'}
            </label>
          )}
        </div>
        <form
          className="ref-ask"
          onSubmit={(e) => {
            e.preventDefault()
            search(q)
          }}
        >
          <Search size={19} />
          <input
            aria-label="知识查证内容"
            maxLength={256}
            value={q}
            onChange={(e) => write(e.target.value)}
            placeholder={
              mode === 'ask' ? '输入需要核实的字段、业务口径或产品问题' : '检索原文、物理字段或条款名称'
            }
          />
          {q && (
            <button
              type="button"
              className="ref-icon"
              title="清空"
              onClick={() => {
                write('')
                start({ ...run, query: '' })
              }}
            >
              <X size={15} />
            </button>
          )}
          <button className="ref-primary" disabled={q.trim().length < 2 || (!!run.query && !x && !error)}>
            {mode === 'ask' ? '开始查证' : '检索原文'}
            <ArrowRight size={15} />
          </button>
        </form>
        {filter.demo ? (
          <div className="ref-examples">
            {['PRIN_BAL_FEN 填报单位是什么', 'LOAN_NOTE 和 LOAN_DAY 如何关联', '缺失日终快照怎么处理'].map(
              (v) => (
                <button key={v} onClick={() => search(v)}>
                  {v}
                </button>
              ),
            )}
          </div>
        ) : (
          <small>
            {mode === 'ask'
              ? '沿字典和 Wiki 主题查阅资料，核对引用原文并提示单位、辖区与版本差异。'
              : '按词项查找已收录的原文。可先通过知识库和版本筛选范围。'}
          </small>
        )}
      </div>
      {run.query ? (
        !x ? (
          <Loading error={error} label="正在查阅目录、原件和业务关系" />
        ) : (
          <div className="ref-answer">
            <div>
              <div className="ref-line ref-summary-line">
                <h2>{x.answer ? '查证依据' : '检索命中'}</h2>
                <small>
                  {num(x.items.length)} 条 · {new Set(x.items.map((v) => v.doc)).size} 份资料
                </small>
                <span className="ref-grow" />
                <small>{x.agent.model}</small>
                {x.answer && x.items.length > 0 && access.can('internal') && (
                  <button
                    className="ref-link"
                    onClick={() => void copy(joinNote(c, x, run.query), c.toast)}
                    title="按资料各保留第一条证据及原件指纹"
                  >
                    <ClipboardCopy size={14} />
                    复制查证摘要
                  </button>
                )}
              </div>
              {x.flags.length > 0 && <Hints lines={x.flags} />}
              {x.paths.length > 0 && <Routes c={c} x={x} />}
              {x.items.length ? (
                <EvidenceList c={c} items={x.items} />
              ) : (
                <None title="暂无可引用的原文" note="缩小检索词，或检查是否选中了正确的机构、制度和版本。" />
              )}
            </div>
            <div className="ref-rail">
              <h3>
                <Workflow size={16} />
                查证过程
              </h3>
              <ol>
                {x.phases.map((v) => (
                  <li key={v.tool}>
                    <b>{v.tool}</b>
                    <p>{v.note}</p>
                  </li>
                ))}
              </ol>
              {!!x.topics.length && (
                <>
                  <h3>相关主题</h3>
                  <div className="ref-pills">
                    {x.topics.map((t) => (
                      <button key={t} onClick={() => c.term(t)}>
                        {t}
                      </button>
                    ))}
                  </div>
                </>
              )}
            </div>
          </div>
        )
      ) : (
        <>
          <div className="ref-collections">
            {kinds.map((k) => {
              const { icon: Icon, name, caption } = categories[k]
              return (
                <button key={k} onClick={() => browse(k)} className={'ref-collection ' + k}>
                  <Icon size={21} />
                  <div>
                    <strong>{name}</strong>
                    <small>{caption}</small>
                  </div>
                  <span>{docs.filter((d) => d.kind === k).length} 份</span>
                  <ChevronRight size={15} />
                </button>
              )
            })}
          </div>
          <div className="ref-block">
            <div className="ref-line">
              <h2>最近收录</h2>
              <span className="ref-grow" />
              <small>按适用日期筛选</small>
            </div>
            {!recent.length ? (
              <None
                title="当前范围尚无已收录资料"
                note={
                  access.can('analysis')
                    ? '可先上传资料并核阅索引，或载入合成样例。'
                    : '资料核阅后将出现在当前范围。'
                }
              >
                {access.can('analysis') && !filter.demo && (
                  <button className="ref-secondary" disabled={busy} onClick={demo}>
                    <BookOpen size={15} />
                    体验三库查证
                  </button>
                )}
              </None>
            ) : (
              <div className="ref-recent">
                {recent
                  .slice()
                  .sort((a, b) => b.published - a.published)
                  .slice(0, 8)
                  .map((d) => (
                    <button key={d.id} onClick={() => c.read({ id: d.id })}>
                      <KindMark kind={d.kind} />
                      <span>
                        <b>{d.title}</b>
                        <small>
                          {identity(d.meta)} · {d.meta.release}
                        </small>
                      </span>
                      <small>{local(d)}</small>
                      <ChevronRight size={16} />
                    </button>
                  ))}
              </div>
            )}
          </div>
        </>
      )}
    </>
  )
}

export function Documents({
  c,
  manage,
  docs,
  upload,
}: {
  c: Context
  manage: boolean
  docs: DocumentInfo[]
  upload: () => void
}) {
  const access = useAccess()
  const [q, search] = useState('')
  const [state, filter] = useState(manage ? '全部' : '适用')
  const [page, move] = useState(1)
  const [error, fail] = useState('')
  const { kind, facets } = c.filter
  const found = docs.filter(
    (d) =>
      (!kind || d.kind === kind) &&
      Object.entries(facets).every(([k, v]) => !v || at(d, k) === v) &&
      (state === '全部' ||
        (state === '适用'
          ? d.current
          : state === '待核阅'
            ? d.state === '草稿'
            : state === '已撤回'
              ? d.state === '已撤回'
              : !d.current && d.state === '已发布')) &&
      [d.filename, d.title, identity(d.meta), d.meta.release, d.meta.role, d.sha, ...d.meta.topics]
        .join(' ')
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  )
  const cur = Math.min(page, Math.max(1, Math.ceil(found.length / 20)))
  return (
    <>
      <div className="ref-line ref-doc-top">
        <label className="ref-input">
          <Search size={15} />
          <input
            aria-label="查找入库资料"
            placeholder="查找名称、业务主题、文号或原件指纹"
            value={q}
            onChange={(e) => {
              move(1)
              search(e.target.value)
            }}
          />
        </label>
        <div className="ref-segment">
          {['全部', '适用', '待核阅', '历史及未生效', '已撤回'].map((s) => (
            <button
              key={s}
              aria-pressed={s === state}
              onClick={() => {
                move(1)
                filter(s)
              }}
            >
              {s}
            </button>
          ))}
        </div>
        {kind === 'dictionary' && (
          <button
            className="ref-secondary"
            onClick={() => c.download('template').catch((e) => fail(e.message))}
          >
            <Download size={14} />
            字典模板
          </button>
        )}
      </div>
      {error && <div className="ref-error">{error}</div>}
      {found.length ? (
        <div className="ref-block ref-documents">
          <div className="ref-scroll">
            <table>
              <thead>
                <tr>
                  <th>资料与原件版本</th>
                  <th>
                    {kind === 'dictionary'
                      ? '厂商与系统'
                      : kind === 'regulation'
                        ? '发文机构与制度'
                        : kind === 'product'
                          ? '产品与模块'
                          : '来源与文档类型'}
                  </th>
                  <th>索引内容</th>
                  <th>状态与范围</th>
                  <th>最后处理</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {found.slice((cur - 1) * 20, cur * 20).map((d) => (
                  <tr key={d.id}>
                    <td>
                      <button className="ref-title" onClick={() => c.read({ id: d.id })}>
                        {d.title}
                      </button>
                      <small>
                        {d.meta.release} · R{d.revision}
                      </small>
                    </td>
                    <td>
                      {identity(d.meta)}
                      <small>{d.meta.role}</small>
                    </td>
                    <td>
                      {d.summary.fields
                        ? num(d.summary.tables) + ' 张表 · ' + num(d.summary.fields) + ' 个字段'
                        : num(d.summary.nodes) + ' 个节点 · ' + num(d.summary.units) + ' 个单元'}
                      <small>
                        {d.summary.relations ? d.summary.relations + ' 项表间关系' : d.summary.engine}
                      </small>
                    </td>
                    <td title={period(d.meta)}>
                      <span className={'ref-tag ' + (d.current ? 'good' : d.state === '草稿' ? 'demo' : '')}>
                        {d.state === '草稿'
                          ? '待核阅'
                          : d.state === '已撤回'
                            ? '已撤回'
                            : d.current
                              ? '已收录'
                              : d.validity}
                      </span>
                      <small>{local(d)}</small>
                    </td>
                    <td>
                      {d.reviewer || d.actor}
                      <small>{formatTime(d.published || d.created)}</small>
                    </td>
                    <td>
                      <button className="ref-link" onClick={() => c.read({ id: d.id })}>
                        {d.state === '草稿' ? '核阅' : d.summary.fields ? '查字典' : '查原文'}
                        <ChevronRight size={13} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pages total={found.length} size={20} page={cur} go={move} />
        </div>
      ) : (
        <div className="ref-block">
          <None title="没有符合条件的资料" note="核对检索条件或切换到全部版本。">
            {access.can('analysis') && (
              <button className="ref-secondary" onClick={upload}>
                <Upload size={14} />
                上传资料
              </button>
            )}
          </None>
        </div>
      )}
      {manage && (
        <div className="ref-line ref-status">
          <Check size={15} />
          {c.catalog.runtime.ready
            ? 'PageIndex Flash ' + c.catalog.runtime.version + ' 已就绪'
            : '当前运行环境可使用客户端页文提取'}
          <span>原件、版本与页文保存在当前沙箱</span>
        </div>
      )}
    </>
  )
}

export function Wiki({ c, seed }: { c: Context; seed: string }) {
  const [q, search] = useState('')
  const [only, cross] = useState(false)
  const [page, move] = useState(1)
  const [term, choose] = useState(seed)
  const [exporting, show] = useState(false)
  const [busy, lock] = useState(false)
  const [error, fail] = useState('')
  const access = useAccess()
  const revision = c.catalog.docs.map((v) => [v.id, v.version])
  const scope = JSON.stringify(c.filter)
  const topics = useQuery<Topics>(c.request, 'wiki', { ...c.filter, q, page, cross: only }, true, revision)
  const target = term || topics.value?.items[0]?.label || ''
  const article = useQuery<Article>(c.request, 'article', { ...c.filter, term: target }, !!target, revision)
  const a = article.value
  async function exportWiki() {
    fail('')
    lock(true)
    try {
      await c.download('export', { ...c.filter, confirmed: true })
      show(false)
      c.toast('已发起 Wiki 下载')
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  return (
    <>
      <div className="ref-doc-top ref-line">
        <label className="ref-input">
          <Search size={15} />
          <input
            aria-label="查找主题"
            placeholder="按业务名、字段名或制度查找"
            value={q}
            onChange={(e) => {
              move(1)
              search(e.target.value)
              choose('')
            }}
          />
        </label>
        <label className="ref-flag">
          <input
            type="checkbox"
            checked={only}
            onChange={(e) => {
              move(1)
              cross(e.target.checked)
              choose('')
            }}
          />
          只看跨库主题
        </label>
        <span className="ref-grow" />
        {access.can('internal') && (
          <button
            className="ref-secondary"
            disabled={!topics.value?.examined}
            onClick={() => {
              fail('')
              show(true)
            }}
          >
            <Download size={15} />
            导出 Wiki
          </button>
        )}
      </div>
      <div key={scope} className="ref-split ref-wiki">
        <div className="ref-block ref-topic-menu">
          <div className="ref-cap">
            <Library size={15} />
            主题目录
            <span className="ref-grow" />
            {num(topics.value?.total || 0)}
          </div>
          {!topics.value ? (
            <Loading error={topics.error} />
          ) : (
            <>
              <div className="ref-list">
                {topics.value.items.map((t) => (
                  <button key={t.key} aria-pressed={t.label === target} onClick={() => choose(t.label)}>
                    <span>
                      <b>{t.label}</b>
                      <small>{t.subjects.join(' · ')}</small>
                    </span>
                    <em>{t.kinds.length} 库</em>
                  </button>
                ))}
              </div>
              <Pages page={page} total={topics.value.total} size={40} go={move} />
            </>
          )}
        </div>
        <div className="ref-topic">
          {!target ? (
            <None title="暂无主题" note="核阅资料后，将按业务标签、章节、表名与字段形成目录。" />
          ) : !a ? (
            <Loading error={article.error} />
          ) : (
            <>
              <div className="ref-line">
                <h2>{a.label}</h2>
                <small>
                  {num(a.docs)} 份资料 · {num(a.total)} 处标注
                </small>
                <span className="ref-grow" />
                <button className="ref-secondary" onClick={() => c.ask(a.label)}>
                  <FolderSearch size={15} />
                  查证主题
                </button>
              </div>
              <Hints lines={a.alerts} />
              <div className="ref-block ref-topic-links">
                <h3>
                  <Layers size={15} />
                  关联资料
                </h3>
                {a.references
                  .filter((r, i, arr) => arr.findIndex((x) => x.doc === r.doc) === i)
                  .map((r) => (
                    <button key={r.doc} onClick={() => c.read({ id: r.doc, n: r.n || undefined })}>
                      <KindMark kind={r.kind} />
                      <span>{r.title}</span>
                      <small>
                        {r.release} · {r.n ? r.subject : '文档标签'}
                      </small>
                      <ChevronRight size={14} />
                    </button>
                  ))}
              </div>
              {a.related.length > 0 && (
                <div>
                  <h3>同册主题</h3>
                  <div className="ref-pills">
                    {a.related.slice(0, 12).map((r) => (
                      <button key={r.key} onClick={() => choose(r.label)}>
                        {r.label}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {a.items.length > 0 && (
                <>
                  <h3>原文摘录</h3>
                  <EvidenceList c={c} items={a.items} />
                </>
              )}
            </>
          )}
        </div>
      </div>
      {exporting && (
        <Overlay
          title="导出主题 Wiki"
          onClose={() => {
            if (!busy) show(false)
          }}
          footer={
            <>
              <button className="secondary" disabled={busy} onClick={() => show(false)}>
                取消
              </button>
              <button className="primary" disabled={busy} onClick={exportWiki}>
                {busy ? <Spinner /> : <Download size={15} />}确认导出
              </button>
            </>
          }
        >
          <div className="ref-copy">
            将导出此范围内 {topics.value?.examined} 份适用资料的 Markdown
            页文、引文定位、主题链接和校验清单。主题关键词与跨库开关仅影响浏览。请确认已获授权并保管好项目内部原文。
          </div>
          {error && (
            <div className="ref-error" role="alert">
              {error}
            </div>
          )}
        </Overlay>
      )}
    </>
  )
}
