import {
  Check,
  ChevronLeft,
  ChevronRight,
  FileClock,
  FileSpreadsheet,
  GitPullRequest,
  Search,
} from 'lucide-react'
import { useState } from 'react'
import { formatTime } from './domain'
import { type Entry, type Answer, type Collection, type Batch, type Handoff } from './briefing'

export function BriefIndex({
  data,
  query,
  offset,
  find,
  open,
}: {
  data: Collection
  query: string
  offset: number
  find: (value: string, start: number) => void
  open: (r: Entry) => void
}) {
  const [draft, write] = useState(query)
  return (
    <div className="bf-index">
      <div className="bf-top">
        <strong>项目提纲</strong>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            find(draft, 0)
          }}
        >
          <label>
            <input
              aria-label="检索访谈提纲"
              value={draft}
              maxLength={100}
              placeholder="按主题、目标接口或经办人查找"
              onChange={(e) => write(e.target.value)}
            />
          </label>
          <button type="submit" className="secondary">
            <Search size={15} />
            查询
          </button>
        </form>
      </div>
      {!data.items.length ? (
        <div className="bf-empty">
          <FileClock size={30} />
          <b>{query ? '没有匹配的提纲' : '尚未保存访谈提纲'}</b>
          <p>在「准备访谈」填好主题、确认人和目标接口。可先留空纪要，根据目标字段和已选来源生成问题。</p>
        </div>
      ) : (
        <>
          <div className="bf-register">
            {data.items.map((r) => (
              <button key={r.id} onClick={() => open(r)}>
                <span>
                  <b>{r.title}</b>
                  <small>
                    {r.tab}　·　{r.day}
                  </small>
                </span>
                <span>
                  <b>
                    {r.resolved} / {r.total} 项已答复
                  </b>
                  <small>
                    {r.meeting
                      ? '已转草稿'
                      : r.kind.startsWith('核名') || r.kind === '衔接新版'
                        ? r.kind
                        : r.answered - r.resolved + ' 项需补证'}
                  </small>
                </span>
                <span>
                  R{r.revision} · {r.actor}
                  <small>{formatTime(r.created)}</small>
                </span>
                <ChevronRight size={16} />
              </button>
            ))}
          </div>
          <div className="bf-top">
            <small>
              第 {offset + 1} – {offset + data.items.length} 份
            </small>
            <div className="bf-gap" />
            <button className="secondary" disabled={!offset} onClick={() => find(query, offset - 40)}>
              <ChevronLeft size={15} />
              上一页
            </button>
            <button className="secondary" disabled={!data.more} onClick={() => find(query, offset + 40)}>
              下一页
              <ChevronRight size={15} />
            </button>
          </div>
        </>
      )}
    </div>
  )
}
function Statement({ item: a }: { item: Answer }) {
  return (
    <div className="bf-statement">
      <p>{a.answer}</p>
      <small>
        {a.status} · {a.author} · {a.day} · {a.basis}
      </small>
    </div>
  )
}

export function CheckBrief({ batch: b, set }: { batch: Batch; set: (x: Batch) => void }) {
  const { preview: x, keys } = b
  const [filter, select] = useState('')
  const choose = (key: string, on: boolean) =>
    set({ ...b, keys: on ? [...keys, key] : keys.filter((k) => k !== key) })
  return (
    <div className="bf-exchange">
      <div className="bf-top">
        <FileSpreadsheet size={18} />
        <b>回收核对 · {x.role}</b>
        <span>
          发出 R{x.fromRevision}　{b.file.name}
        </span>
        <div className="bf-gap" />
        <button
          className="link"
          onClick={() => set({ ...b, keys: x.items.filter((i) => i.status === '新增').map((i) => i.key) })}
        >
          仅选新增
        </button>
        <button className="link" onClick={() => set({ ...b, keys: [] })}>
          清空选择
        </button>
      </div>
      <p>
        同一问题已有不同答复时，先核实两边的原话和依据。勾选后按本次回收内容另存新版，旧版继续保留。空白和相同答复会跳过。
      </p>
      <div className="bf-tabs">
        {['', '新增', '需核实', '相同'].map((t) => (
          <button key={t} aria-pressed={filter === t} onClick={() => select(t)}>
            {t || '全部回复'} {x.items.filter((i) => !t || i.status === t).length}
          </button>
        ))}
      </div>
      <div className="bf-replies">
        {x.items
          .filter((i) => !filter || i.status === filter)
          .map((item) => (
            <div className={'bf-reply ' + (item.status === '需核实' ? 'conflict' : '')} key={item.key}>
              <label className="mt-check">
                <input
                  type="checkbox"
                  aria-label={'采纳 ' + item.key}
                  checked={keys.includes(item.key)}
                  onChange={(e) => choose(item.key, e.target.checked)}
                  disabled={item.status === '相同'}
                />
                <span>
                  <b>
                    {item.key}　{item.status}
                  </b>
                  <small>Excel 第 {item.line} 行</small>
                  {item.subject}
                </span>
              </label>
              <div>
                {item.prior ? (
                  <>
                    <b>当前记录</b>
                    <Statement item={item.prior} />
                  </>
                ) : (
                  <small>还没有答复</small>
                )}
              </div>
              <div>
                <b>本次回收</b>
                <Statement item={item.incoming} />
              </div>
            </div>
          ))}
      </div>
      <small>文件 SHA-256　{x.sha}</small>
    </div>
  )
}

export function PreviewBrief({ data: x }: { data: Handoff }) {
  const v = x.counts
  return (
    <div className="bf-preview">
      <div className="bf-top">
        <GitPullRequest size={18} />
        <b>核对带入访谈的内容</b>
      </div>
      <div className="bf-stat">
        <div>
          <span>新增答复</span>
          <b>{v.statements}</b>
        </div>
        <div>
          <span>已识别场景</span>
          <b>{v.topics} / 5</b>
        </div>
        <div>
          <span>有取数候选</span>
          <b>
            {v.candidates} / {v.fields}
          </b>
        </div>
        <div>
          <span>仍需核实</span>
          <b>{v.pending}</b>
        </div>
      </div>
      <p>
        保留已有纪要，按题号追加答复人、日期、依据和业务原话。「需补证」只留记录。系统将新建访谈草稿，所有字段均须再核实。当前提纲随后封存，可从访谈继续追问。
      </p>
      {x.refs.map((r) => (
        <div className="bf-ref" key={r.key}>
          <Check size={14} />
          <b>
            {r.key} · {r.subject}
          </b>
          <p>
            <span>P{r.line}</span> {r.text}
          </p>
        </div>
      ))}
    </div>
  )
}
