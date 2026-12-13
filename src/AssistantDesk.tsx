import { useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CalendarClock,
  Check,
  ChevronRight,
  CircleAlert,
  Download,
  FileCheck2,
  History,
  RefreshCw,
  Search,
  Send,
  Sparkles,
} from 'lucide-react'
import { useAccess } from './Access'
import { formatTime, recordCode } from './domain'
import { Overlay, Spinner } from './common'
import {
  modes,
  filters,
  assistant,
  queryAssistant,
  exportBrief,
  type Answer,
  type Ask,
  type Destination,
  type Past,
  type Mode,
} from './assistant'
import './assistant.css'

type Visit = (item: Destination) => void
function Evidence({ data, visit }: { data: Answer; visit: Visit }) {
  const [idx, select] = useState(0)
  const current = data.sections[idx] || data.sections[0]
  if (!current)
    return (
      <div className="as-empty">
        <FileCheck2 size={25} />
        此范围还没有相应记录。可从右侧建议进入项目工作台。
      </div>
    )
  return (
    <section className="as-evidence">
      <div className="as-tabs">
        {data.sections.map((g, i) => (
          <button
            aria-pressed={i === idx}
            className={i === idx ? 'active' : ''}
            key={g.label}
            onClick={() => select(i)}
          >
            {g.label} <em>{g.total.toLocaleString()}</em>
          </button>
        ))}
      </div>
      {current.items.length ? (
        <div className="as-table">
          {current.items.map((r, i) => (
            <button key={i} onClick={() => visit(r)} title={r.id ? '打开当前记录 · ' + r.id : '打开工作台'}>
              <div className="as-row">
                <span className={'as-dot ' + r.level} />
                <div>
                  <small>
                    {r.category}
                    {r.id ? ' · ' + recordCode(r.kind === 'register' ? r.id.split(':')[1] || '' : r.id) : ''}
                  </small>
                  <strong>{r.title}</strong>
                </div>
                <div className="as-row-text">
                  {r.summary}
                  <small className={r.level}>{r.note}</small>
                </div>
                <ChevronRight size={14} />
              </div>
            </button>
          ))}
        </div>
      ) : (
        <div className="as-empty">
          <BookOpen size={22} />
          当前范围没有匹配记录
        </div>
      )}
      {current.total > current.items.length && (
        <small className="as-limit">
          按优先顺序展示前 {current.items.length} 项，相关工作台可查看完整记录。
        </small>
      )}
    </section>
  )
}

function Suggestions({ data, visit }: { data: Answer; visit: Visit }) {
  const tools = data.scope === 'tools'
  return (
    <section className={'as-actions' + (tools ? ' grid' : '')}>
      {!tools && (
        <div className="as-label">
          <Sparkles size={16} />
          建议安排
        </div>
      )}
      {data.actions.map((a, i) => (
        <button className="as-action" key={i} onClick={() => visit(a)}>
          <span className="as-num">{String(i + 1).padStart(2, '0')}</span>
          <div>
            <strong>{a.title}</strong>
            <small>{a.fact}</small>
            {!tools && <p>{a.action}</p>}
          </div>
          <ArrowUpRight size={14} />
        </button>
      ))}
    </section>
  )
}

type Props = {
  initial: Answer
  request: Ask
  project: string
  actor: string
  model: boolean
  open: (item: Destination) => Promise<void>
  close: () => void
}

export default function AssistantDesk({ project, actor, model, initial, request, open, close }: Props) {
  const access = useAccess()
  const [data, set] = useState(initial)
  const [choice, last] = useState<Ask>(request)
  const [query, change] = useState(initial.scope === 'knowledge' ? initial.term || '' : '')
  const [history, show] = useState<Past[]>()
  const [error, fail] = useState('')
  const [pending, wait] = useState('')
  const [stamp, bump] = useState(0)
  const busy = !!pending
  const archived = !!data.id
  const view = data.scope
  async function run(type: string, work: () => Promise<void>) {
    if (busy) return
    wait(type)
    fail('')
    try {
      await work()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  function display(value: Answer) {
    set(value)
    show(undefined)
    change(value.scope === 'knowledge' ? value.term || '' : '')
    bump((i) => i + 1)
  }
  const load = (req: Ask) =>
    run('正在核实项目数据', async () => {
      const value = await queryAssistant(project, actor, model, req)
      if (!value)
        throw Error('这里可以询问项目风险、逾期问题、测试、整改、交付和经验。执行其他任务请回到首页输入框。')
      display(value)
      last(req)
    })
  const visit = (item: Destination) => run('正在打开记录', () => open(item))
  const browse = () =>
    run('正在读取简报', async () => show(await assistant<Past[]>(project, actor, 'history')))
  const detail = (id: string) =>
    run('正在核对简报', async () => {
      const value = await assistant<Answer>(project, actor, 'detail', { id })
      display(value)
    })
  const save = () =>
    run('正在复核并保存', async () => {
      const { scope, filters, choice, digest, seal } = data
      const value = await assistant<Answer>(project, actor, 'save', { scope, filters, choice, digest, seal })
      display(value)
    })
  const ask = () => {
    const q = query.trim()
    if (!q && view !== 'knowledge') return
    void load(view === 'knowledge' ? { scope: 'knowledge', term: q } : { prompt: q })
  }
  return (
    <Overlay
      size="results as-window"
      onClose={close}
      title={
        <>
          <Sparkles size={19} />
          项目研判
        </>
      }
      footer={
        <>
          {error && (
            <div role="alert" className="bw-error">
              {error}
            </div>
          )}
          {pending && (
            <div className="as-wait">
              <Spinner />
              {pending}
            </div>
          )}
          {history ? (
            <button
              className="secondary"
              disabled={busy}
              onClick={() => {
                show(undefined)
                fail('')
              }}
            >
              <ArrowLeft size={15} />
              返回
            </button>
          ) : (
            <>
              <button className="secondary" disabled={busy} onClick={browse}>
                <History size={15} />
                已存简报
              </button>
              <div className="as-space" />
              {archived ? (
                <button className="secondary" disabled={busy} onClick={() => load({ scope: view })}>
                  <RefreshCw size={14} />
                  查看当前{modes[view]}
                </button>
              ) : (
                <button className="secondary" disabled={busy} onClick={() => load(choice)}>
                  <RefreshCw size={14} />
                  刷新研判
                </button>
              )}
              {archived && access.can('internal') && (
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => run('正在生成 Word', () => exportBrief(project, data.id!))}
                >
                  <Download size={15} />
                  内部简报 Word
                </button>
              )}
              {data.seal && access.can('analysis') && (
                <button className="primary" disabled={busy} onClick={save}>
                  <FileCheck2 size={15} />
                  归档简报
                </button>
              )}
            </>
          )}
        </>
      }
    >
      <div className="as">
        {history ? (
          <div className="as-archive">
            <div className="as-label">
              <History size={16} />
              已存简报 · {history.length}
            </div>
            {history.map((h) => (
              <button key={h.id} disabled={busy} onClick={() => detail(h.id)}>
                <CalendarClock size={17} />
                <div>
                  <strong>{h.title}</strong>
                  <small>
                    {formatTime(h.created)}　{h.actor}
                  </small>
                </div>
                <ArrowUpRight size={15} />
              </button>
            ))}
            {!history.length && <div className="as-empty">尚无已保存的项目简报</div>}
          </div>
        ) : (
          <>
            <div className="as-query">
              <div className="as-ask">
                <Search size={16} />
                <input
                  value={query}
                  disabled={busy}
                  aria-label="研判问题"
                  maxLength={view === 'knowledge' ? 80 : 1000}
                  placeholder={
                    view === 'knowledge'
                      ? '输入关键词检索公司已发布的经验'
                      : '继续提问，例如我负责的逾期产品问题有哪些'
                  }
                  onChange={(e) => change(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.nativeEvent.isComposing) ask()
                  }}
                />
                <button
                  className="primary"
                  disabled={busy || (!query.trim() && view !== 'knowledge')}
                  onClick={ask}
                >
                  {busy ? <Spinner /> : <Send size={14} />}
                  {view === 'knowledge' ? '检索' : '研判'}
                </button>
              </div>
              <div className="as-modes">
                {(Object.keys(modes) as Mode[]).map((key) => (
                  <button
                    disabled={busy}
                    key={key}
                    className={view === key && !archived ? 'selected' : ''}
                    onClick={() => load({ scope: key })}
                  >
                    {modes[key]}
                  </button>
                ))}
              </div>
            </div>
            {archived && (
              <div className={'as-saved' + (data.changed ? ' changed' : '')}>
                {data.changed ? <CircleAlert size={17} /> : <Check size={17} />}
                <span>
                  {data.changed
                    ? '项目所列信息已有变化，以下保留归档内容。'
                    : data.repeated
                      ? '已有相同内容的归档。'
                      : '已归档。'}
                  {formatTime(data.saved || 0)} · {data.actor} · 记录链接打开当前版本。
                </span>
              </div>
            )}
            <div className="as-head">
              <div>
                <small>
                  {data.projectName}　{formatTime(data.created)}　{data.mode}
                </small>
                <h3>{data.title}</h3>
                <p>{data.summary}</p>
              </div>
              {data.metrics.length > 0 && (
                <div className="as-metrics">
                  {data.metrics.map((m) => (
                    <span key={m.label}>
                      <b>{m.value.toLocaleString()}</b>
                      {m.label}
                    </span>
                  ))}
                </div>
              )}
            </div>
            {view === 'issues' && !archived && (
              <div className="as-modes as-filters">
                {(Object.keys(filters) as (keyof typeof filters)[]).map((k) => (
                  <button
                    disabled={busy}
                    className={
                      (data.filters.length ? data.filters.includes(k) : k === 'all') ? 'selected' : ''
                    }
                    key={k}
                    onClick={() => load({ scope: 'issues', filter: k })}
                  >
                    {filters[k]}
                  </button>
                ))}
              </div>
            )}
            {view === 'tools' ? (
              <Suggestions data={data} visit={visit} />
            ) : (
              <div className="as-work">
                <div className="as-left">
                  {data.distribution.length > 0 && (
                    <div className="as-owners">
                      <b>责任分布</b>
                      {data.distribution.map((r) => (
                        <span key={r.label}>
                          {r.label} <b>{r.value}</b>
                        </span>
                      ))}
                    </div>
                  )}
                  <Evidence data={data} visit={visit} key={stamp} />
                </div>
                <Suggestions data={data} visit={visit} />
              </div>
            )}
            <div className="as-info">
              <CircleAlert size={14} />
              <div>
                {data.note} {data.mode.includes('本地排序') && '模型仅接收预设类别、优先级和数量。'}
                {data.checksum && (
                  <small title={data.checksum}>简报 SHA-256　{data.checksum.slice(0, 18)}</small>
                )}
              </div>
            </div>
            {view === 'knowledge' && (
              <button className="link as-compare" onClick={() => visit({ kind: 'knowledge', id: '' })}>
                打开交付经验库
                <ArrowRight size={14} />
              </button>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
