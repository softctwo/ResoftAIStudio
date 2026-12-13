import { useEffect, useState, useRef } from 'react'
import {
  ClipboardCheck,
  Download,
  RefreshCw,
  ChevronRight,
  ChevronLeft,
  Sparkles,
  ExternalLink,
} from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { workbook } from './trial'
import { fmt } from './survey'
import type { Answer } from './briefing'
import type { Call } from './meeting'
import type { Recorded } from './brief-dispatch'
import BriefTargeted from './BriefTargeted'
import './brief-replies.css'

export type Topic = {
  id: string
  field: string
  name: string
  count: number
  replies: number
  resolved: number
  flags: string[]
  entries: number
  scenes: string[]
  actions: string[]
}
type Entry = {
  scene: string
  title: string
  table: string
  fieldId: string
  line: number
  mapping: number
  source: string[]
  rule: string
  defaulted: boolean
  packet?: {
    id: string
    name: string
    revision: number
    version: number
    digest: string
    day: string
    meeting: string
    hold: string
  }
  key: string
  question?: string
  role?: string
  sample?: string
  answer?: Answer | null
  state: string
  action: string
  flags: string[]
  mentions: string[]
}
type List = {
  token: string
  stamp: string
  version: number
  topics: Topic[]
  maxRows: number
  stats: {
    fields: number
    replies: number
    resolved: number
    topics: number
    entries: number
    shared: number
  }
  counts: Record<string, number>
  hints: Record<string, string>
  lead?: { flag: string; mode: string; count: number }
}
type Details = { token: string; topic: Topic; entries: Entry[]; offset: number; total: number }
type Jump = (id: string, question: string) => void
const STEP = 32

function EntryRow({
  v,
  open,
  pick,
  tick,
  capped,
}: {
  v: Entry
  open: Jump
  pick: (id: string) => void
  tick: boolean
  capped: boolean
}) {
  const r = v.packet,
    ans = v.answer
  return (
    <div className="bq-entry">
      <section>
        <div className="bq-label">取数场景</div>
        <b>{v.title || v.table}</b>
        <code>
          {v.scene} · {v.fieldId}
        </code>
        <small>
          {v.table} · 目标第 {v.line} 行
        </small>
        {r ? (
          <button className="link" onClick={() => open(r.id, v.key)}>
            {v.key ? '定位 ' + v.key : '查看原提纲'}
            <ExternalLink size={13} />
          </button>
        ) : (
          <small>未关联当前提纲</small>
        )}
        {r &&
          v.key &&
          (r.hold ? (
            <small>{r.hold} · 暂不可发放</small>
          ) : (
            <label className="bt-select mt-check">
              <input type="checkbox" checked={tick} disabled={capped && !tick} onChange={() => pick(r.id)} />
              选入补访 <small>{v.role}</small>
            </label>
          ))}
      </section>
      <section>
        <div className="bq-label">原 Mapping</div>
        <b>{v.source[0] || '未注明系统'}</b>
        <code>{v.source.slice(1).filter(Boolean).join('.') || '无来源列'}</code>
        <div>{v.rule || '未明确加工'}</div>
        <small>
          {v.mapping ? '映射第 ' + v.mapping + ' 行' : '没有映射行'}
          {v.defaulted ? ' · 有默认值' : ''}
        </small>
      </section>
      <section>
        <div className="bq-label">答复与依据</div>
        <div className="bq-line">
          <span className={ans?.resolved ? 'bq-good' : 'bq-wait'}>{v.state}</span>
          {r && (
            <small>
              提纲 R{r.revision} · 工作簿 V{r.version}
            </small>
          )}
          {r?.meeting && <small>已转访谈</small>}
        </div>
        {ans && (
          <>
            <p className="bq-quote">{ans.answer}</p>
            <small>
              {ans.author} · {ans.day} · {ans.basis}
            </small>
          </>
        )}
        {v.action && <small className="bq-match">识别的加工　{v.action}</small>}
        {!!v.mentions.length && <small>原话提及　{v.mentions.join('、')}</small>}
        {v.flags.length > 0 && <div className="bq-warning">{v.flags.join(' · ')}</div>}
        {r && (
          <details>
            <summary>核对{v.key || '原提纲'}出处</summary>
            <small>
              {r.name}　{r.day}
            </small>
            {v.question && (
              <p>
                {v.role} · {v.question}
              </p>
            )}
            {v.sample && <small>取样建议　{v.sample}</small>}
            <small>提纲版本　{r.id}</small>
            <small>SHA-256　{r.digest}</small>
          </details>
        )}
      </section>
    </div>
  )
}

export default function BriefReplies({
  project,
  call,
  model,
  suspended,
  day,
  issued,
  close,
  open,
}: {
  project: string
  call: Call
  model: boolean
  suspended: boolean
  day: string
  issued: (record: Recorded) => void
  close: () => void
  open: Jump
}) {
  const { can } = useAccess()
  const [index, load] = useState<List>()
  const [selected, select] = useState('')
  const [ids, setIds] = useState<string[]>([])
  const [draft, drafting] = useState(false)
  function pick(id: string) {
    setIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : prev.length < 200 ? [...prev, id] : prev,
    )
  }
  const [filter, choose] = useState('')
  const [query, search] = useState('')
  const [scope, group] = useState('全部字段')
  const [size, more] = useState(STEP)
  const [offset, paginate] = useState(0)
  const [detail, show] = useState<Details>()
  const [epoch, refresh] = useState(0)
  const [exporting, work] = useState(false)
  const [error, warn] = useState('')
  const root = useRef<HTMLDivElement>(null)
  const retry = () => {
    warn('')
    refresh((x) => x + 1)
  }
  useEffect(() => {
    let live = true
    warn('')
    show(undefined)
    load(undefined)
    paginate(0)
    if (suspended) return
    void call<List>('briefReplyBoard', { model })
      .then((x) => {
        if (live) load(x)
      })
      .catch((e) => {
        if (live) warn(e.message)
      })
    return () => {
      live = false
    }
  }, [suspended, call, epoch, model])
  const term = query.trim().toLowerCase()
  const items =
    index?.topics.filter(
      (t) =>
        (!filter || t.flags.includes(filter)) &&
        (scope !== '跨场景' || t.count > 1) &&
        (scope !== '已有答复' || t.replies > 0) &&
        (!term || [t.name, t.field, ...t.scenes, ...t.actions].join(' ').toLowerCase().includes(term)),
    ) || []
  const topic = items.find((t) => t.id === selected) || items[0]
  const topicId = topic?.id
  useEffect(() => {
    setIds([])
    drafting(false)
  }, [index, topicId, query, filter, scope])
  useEffect(() => {
    if (suspended || !index || !topicId) return
    let live = true
    show(undefined)
    warn('')
    void call<Details>('briefReplyRows', { stamp: index.stamp, token: index.token, topic: topicId, offset })
      .then((d) => {
        if (live) {
          show(d)
          root.current?.scrollTo(0, 0)
        }
      })
      .catch((e) => {
        if (live) warn(e.message)
      })
    return () => {
      live = false
    }
  }, [topicId, offset, index, call, suspended])
  function clear() {
    select('')
    paginate(0)
    more(STEP)
  }
  function narrow(f: string) {
    choose(f)
    clear()
  }
  async function file(rows: Topic[]) {
    if (!index || !rows.length || exporting) return
    work(true)
    warn('')
    try {
      await workbook(
        project,
        'briefReplySheet',
        { stamp: index.stamp, token: index.token, topics: rows.map((r) => r.id) },
        'RegPilot-Interview-Check-V' + index.version + '-' + index.token.slice(0, 8),
      )
    } catch (e) {
      warn((e as Error).message)
    } finally {
      work(false)
    }
  }
  if (suspended) return null
  const active =
    detail?.topic.id === topicId && detail?.token === index?.token && detail?.offset === offset
      ? detail
      : undefined
  const count = items.reduce((a, v) => a + v.entries, 0)
  const lead = index?.lead
  const pending = !error && (!index || (!!topic && !active))
  const leave = () => {
    if (!exporting) close()
  }
  return (
    <Overlay
      size="bq-dialog"
      onClose={leave}
      title={
        <>
          <ClipboardCheck size={19} />
          答复核查{index && <small>IT-Mapping · V{index.version}</small>}
          {(pending || exporting) && <Spinner />}
        </>
      }
      footer={
        <>
          {error && (
            <div className="bq-error" role="alert">
              {error}
            </div>
          )}
          <small>内部资料 · 核查提示不改动答复和 Mapping</small>
          <button className="link" onClick={retry} disabled={exporting || pending}>
            <RefreshCw size={14} />
            重新核查
          </button>
          {can('internal') && index && (
            <button
              onClick={() => file(items)}
              disabled={exporting || pending || !items.length || count > index.maxRows}
              className="secondary"
            >
              <Download size={15} />
              {count > index.maxRows
                ? '请筛选至 ' + fmt(index.maxRows) + ' 行以内'
                : '导出筛选结果 · ' + fmt(count) + ' 行'}
            </button>
          )}
          <button onClick={leave} disabled={exporting} className="primary">
            返回访谈
          </button>
        </>
      }
    >
      {index && (
        <>
          <div className="bq-summary">
            <span>
              已有答复　
              <strong>
                {fmt(index.stats.replies)} / {fmt(index.stats.fields)}
              </strong>{' '}
              个字段位置
            </span>
            <span>
              均已答复　<b>{fmt(index.stats.resolved)}</b> 个位置
            </span>
            <span>
              跨场景　<b>{fmt(index.stats.shared)}</b> 个议题
            </span>
            {lead && (
              <button
                className="link"
                title={lead.mode}
                onClick={() => {
                  group('全部字段')
                  search('')
                  narrow(lead.flag)
                }}
              >
                <Sparkles size={14} />
                优先核查　{lead.flag} · {fmt(lead.count)}
              </button>
            )}
          </div>
          <div className="bq-grid">
            <div className="bq-nav">
              <input
                type="search"
                aria-label="搜索答复核查"
                placeholder="查字段、场景编号或加工"
                value={query}
                onChange={(e) => {
                  search(e.target.value)
                  clear()
                }}
              />
              <select value={filter} aria-label="核查分类" onChange={(e) => narrow(e.target.value)}>
                <option value="">全部核查分类</option>
                {Object.keys(index.hints)
                  .filter((k) => index.counts[k] || k === filter)
                  .map((k) => (
                    <option value={k} key={k}>
                      {k} · {index.counts[k] || 0}
                    </option>
                  ))}
              </select>
              <div className="bq-scopes">
                {['全部字段', '跨场景', '已有答复'].map((s) => (
                  <button
                    key={s}
                    aria-pressed={s === scope}
                    onClick={() => {
                      group(s)
                      clear()
                    }}
                  >
                    {s}
                  </button>
                ))}
              </div>
              <small>共 {fmt(items.length)} 个议题　有答复位置 / 总位置</small>
              <div className="bq-list">
                {items.slice(0, size).map((t) => (
                  <button
                    key={t.id}
                    aria-pressed={t.id === topicId}
                    onClick={() => {
                      select(t.id)
                      paginate(0)
                    }}
                  >
                    <span>
                      <b>{t.name}</b>
                      <small>
                        {t.replies} / {t.count}
                      </small>
                    </span>
                    <code>{t.field || '未核名'}</code>
                    <small>
                      {t.flags.slice(0, 2).join(' · ')}
                      {t.flags.length > 2 ? ' 等' : ''}
                    </small>
                  </button>
                ))}
                {size < items.length && (
                  <button className="link" onClick={() => more(size + STEP)}>
                    再显示 {Math.min(STEP, items.length - size)} 个议题
                  </button>
                )}
              </div>
            </div>
            <div className="bq-content" ref={root}>
              {!topic ? (
                <p>
                  当前筛选下没有议题。
                  <button
                    className="link"
                    onClick={() => {
                      search('')
                      group('全部字段')
                      narrow('')
                    }}
                  >
                    清空筛选
                  </button>
                </p>
              ) : (
                <>
                  <div className="bq-head">
                    <h3>{topic.name}</h3>
                    <code>{topic.field}</code>
                    {can('internal') && topic.entries <= index.maxRows && (
                      <button className="link" disabled={exporting || pending} onClick={() => file([topic])}>
                        导出该议题
                      </button>
                    )}
                  </div>
                  <div className="bq-hint">
                    <div className="bq-tags">
                      {topic.flags.map((f) => (
                        <b key={f}>{f}</b>
                      ))}
                    </div>
                    <p>{index.hints[filter || topic.flags[0]]}</p>
                    {topic.flags.length > 1 && (
                      <details>
                        <summary>查看其余核实建议</summary>
                        {topic.flags
                          .filter((f) => f !== (filter || topic.flags[0]))
                          .map((f) => (
                            <p key={f}>
                              <strong>{f}</strong>　{index.hints[f]}
                            </p>
                          ))}
                      </details>
                    )}
                  </div>
                  <div className="bq-sub">
                    <span>按场景核对 · {fmt(topic.entries)} 项</span>
                    <small>相同物理名与业务名归组，不能据此认定口径一致</small>
                  </div>
                  {active && (
                    <>
                      {active.entries.some((v) => v.packet && !v.packet.hold && v.key) || ids.length > 0 ? (
                        <div className="bt-bar">
                          <button
                            className="link"
                            disabled={ids.length >= 200}
                            onClick={() =>
                              setIds(
                                Array.from(
                                  new Set([
                                    ...ids,
                                    ...active.entries.flatMap((v) =>
                                      v.packet && !v.packet.hold && v.key ? [v.packet.id] : [],
                                    ),
                                  ]),
                                ).slice(0, 200),
                              )
                            }
                          >
                            选本页可访题
                          </button>
                          {ids.length > 0 && (
                            <button className="link" onClick={() => setIds([])}>
                              清空
                            </button>
                          )}
                          <small>
                            {ids.length === 200 ? '本批已选满 200 题' : '可选已答原题，每批至多 200 题'}
                          </small>
                          <button
                            className="secondary"
                            disabled={!ids.length || exporting}
                            onClick={() => drafting(true)}
                          >
                            补访所选 {ids.length} 题
                          </button>
                        </div>
                      ) : null}
                      <div className="bq-headrow">
                        <b>取数场景</b>
                        <b>原 Mapping</b>
                        <b>答复与依据</b>
                      </div>
                      {active.entries.map((v) => (
                        <EntryRow
                          key={v.scene + '-' + v.fieldId + '-' + (v.packet?.id || '')}
                          v={v}
                          pick={pick}
                          tick={!!v.packet && ids.includes(v.packet.id)}
                          capped={ids.length >= 200}
                          open={open}
                        />
                      ))}
                      {(active.offset > 0 || active.total > active.entries.length) && (
                        <div className="bq-sub">
                          <button
                            className="link"
                            disabled={!offset}
                            onClick={() => paginate(Math.max(0, offset - 40))}
                          >
                            <ChevronLeft size={15} />
                            上一页
                          </button>
                          {offset + 1} – {offset + active.entries.length} / {active.total}
                          <button
                            className="link"
                            disabled={offset + active.entries.length >= active.total}
                            onClick={() => paginate(offset + active.entries.length)}
                          >
                            下一页
                            <ChevronRight size={15} />
                          </button>
                        </div>
                      )}
                    </>
                  )}
                  <p className="bq-explain">
                    每份提纲只列最新修订。「均已答复」要求同一位置每份可用提纲均标为已答复。旧版需先衔接。核查范围不含独立访谈纪要。
                    {lead && '排序依据 · ' + lead.mode}
                  </p>
                </>
              )}
            </div>
          </div>
        </>
      )}
      {topic && index && draft && ids.length > 0 && (
        <BriefTargeted
          {...{ call, topic, ids, issued, day }}
          token={index.token}
          stamp={index.stamp}
          close={() => drafting(false)}
        />
      )}
    </Overlay>
  )
}
