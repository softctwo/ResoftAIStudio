import { ArrowUpRight, ClipboardList, FileSearch, Link2 } from 'lucide-react'
import { formatTime, recordCode } from './domain'
import { CheckOriginal } from './NoticeLink'
import { label, type Group, type Clause, type Comparison, type Change, type Chunks } from './policyChanges'
import type { TraceProps } from './trace'

type Location = {
  openClause: (id: string, asset: string) => void
  follow: (kind: string, id: string) => void
  visit: TraceProps['visit']
}
export function CompareLabel({ r, board }: { r: Group; board: Comparison }) {
  return (
    <>
      {label(r.before, board.rows)} → {label(r.after, board.rows)}
    </>
  )
}

function Original({ row, spans, open }: { row: Clause; spans?: Chunks; open: () => void }) {
  return (
    <section className="dc-source">
      <button onClick={open}>
        {row.number}　{row.article || '原文'}　·　L{row.line}
        <ArrowUpRight size={14} />
      </button>
      <p>{spans ? spans.map(([part, diff], i) => (diff ? <mark key={i}>{part}</mark> : part)) : row.text}</p>
      {row.pdf && <CheckOriginal mark={row.pdf} text={row.text} />}
      <small>
        {row.state}　·　{row.owner || '未分派'}
      </small>
    </section>
  )
}
export default function PolicyPanel({
  board,
  r,
  openClause,
  follow,
  visit,
  point,
}: { board: Comparison; r: Change; point: (id: string) => void } & Location) {
  const { rows } = board
  const ticket = r.decision?.ticket
  const references = (['before', 'after'] as const).flatMap((side) =>
    r[side].map((id) => ({
      v: side === 'before' ? board.baseline.version : board.current.version,
      row: rows[id],
    })),
  )
  return (
    <>
      <div className="dc-panel-title">
        <strong>{r.kind}</strong>
        <span>
          {r.method}
          {r.score && r.score < 100 ? ' · 相似度 ' + r.score + '%' : ''}
        </span>
        <b className={r.stale ? 'dc-red' : r.status === '待研判' ? 'dc-amber' : 'dc-green'}>{r.status}</b>
      </div>
      <div className="dc-pair">
        {(['before', 'after'] as const).map((side, i) => {
          const doc = i === 0 ? board.baseline : board.current
          return (
            <article key={side} className={'dc-' + side}>
              <h4>
                {i === 0 ? '对照版' : '当前版'} · V{doc.version}
                <small>{r[side].length} 个片段</small>
              </h4>
              {r[side].length ? (
                r[side].map((id) => (
                  <Original
                    key={id}
                    row={rows[id]}
                    spans={r.spans?.[i]}
                    open={() => openClause(id, doc.id)}
                  />
                ))
              ) : (
                <small className="dc-unmatched">未找到可靠配对。请核实两版的选页、附录与条款顺序。</small>
              )}
            </article>
          )
        })}
      </div>
      {!!r.options.length && (
        <div className="dc-options">
          <strong>可能对应的片段</strong>
          {r.options.map((o) => (
            <button key={o.id} title={rows[o.id].text} onClick={() => point(o.id)}>
              {rows[o.id].number} · {rows[o.id].text.slice(0, 32)}　{o.score}%<ArrowUpRight size={13} />
            </button>
          ))}
          <small>同文重复或近似度接近时，请勾选对应分组后手工配对。</small>
        </div>
      )}
      {r.decision && (
        <div className={'dc-verdict' + (r.stale ? ' stale' : '')}>
          <strong>
            {ticket ? '已登记问题' : '无需调整'} · {r.decision.actor}　{formatTime(r.decision.created)}
          </strong>
          <p>{r.decision.note}</p>
          {ticket && (
            <button onClick={() => follow('case', ticket.id)}>
              <ClipboardList size={15} />
              {recordCode(ticket.id)} · {ticket.owner} · {ticket.status}
              <ArrowUpRight size={14} />
            </button>
          )}
          {r.stale && <small>关联方案或证据已变化，需核实影响并重新确认。原判断与关联工单已保留。</small>}
        </div>
      )}
      {!!r.signals.length && (
        <section className="dc-signals">
          <h3>
            <FileSearch size={15} />
            复核线索 <small>仅提取部分变化词，仍需核实上下文</small>
          </h3>
          {r.signals.map((s) => (
            <div key={s.label}>
              <strong>{s.label}</strong>
              <div>
                <div className="dc-terms">
                  <span>{s.before.join('、').slice(0, 170) || '—'}</span> →{' '}
                  <span>{s.after.join('、').slice(0, 170) || '—'}</span>
                </div>
                <small>{s.hint}</small>
              </div>
            </div>
          ))}
        </section>
      )}
      <section className="dc-references">
        <h3>
          <Link2 size={15} />
          已关联的取数与验证{' '}
          <small>
            {r.fields} 个字段　·　{r.evidence} 项依据
          </small>
        </h3>
        {references.map(({ v, row }) => (
          <div key={row.id}>
            {row.fields.map((f) => (
              <button key={f.scene + '-' + f.row} onClick={() => visit(f.version, f.row)}>
                <small>
                  V{v} · {row.number}
                </small>
                <div>
                  {f.target}　{f.label}
                  <small>
                    工作簿 V{f.version} · {f.scene} · 第 {f.row} 行 · {f.source || '无直接源字段'} · {f.rule}
                  </small>
                </div>
                {f.stale && <span className="dc-red">定义有变</span>}
                <ArrowUpRight size={15} />
              </button>
            ))}
            {row.evidence.map((e) => (
              <button key={e.kind + e.id} onClick={() => follow(e.kind, e.id)}>
                <small>
                  V{v} · {row.number}
                </small>
                <div>
                  {e.title}
                  <small>
                    {e.detail} {e.issues?.join('、')}
                  </small>
                </div>
                <ArrowUpRight size={15} />
              </button>
            ))}
          </div>
        ))}
        {!r.fields && !r.evidence && (
          <small>两版片段尚未登记取数字段或验证依据。可点上方片段编号，进入要求详情补充关联。</small>
        )}
      </section>
      {!!r.suggested && (
        <section className="dc-references dc-suggest">
          <h3>
            <FileSearch size={15} />
            可能受影响的映射{' '}
            <small>
              名称匹配 · 共 {r.suggested} 项{r.suggested > 8 ? '，列出前 8 项' : ''}
            </small>
          </h3>
          {r.candidates.map((c) => (
            <button key={c.row} onClick={() => visit(c.version, c.row)}>
              <small>
                {c.scene} · 第 {c.row} 行
              </small>
              <div>
                {c.target}　{c.label}
                <small>
                  {c.why}「{c.term}」　{c.source} · {c.rule}
                </small>
              </div>
              <ArrowUpRight size={15} />
            </button>
          ))}
          <small>建议仅供查阅，须在要求详情核实并手工关联。</small>
        </section>
      )}
      {r.kind === '未改文' && (
        <small>文字一致仍需检查适用范围。如需沿用实施计划，请返回要求追踪，选择「沿用方案」单独确认。</small>
      )}
    </>
  )
}
export function PolicyHistory({ board }: { board: Comparison }) {
  return (
    <div className="dc-history">
      <small>最近 120 条记录，完整历史可导出内部底稿查阅。</small>
      {board.history.length ? (
        board.history.map((e, i) => (
          <div key={i}>
            <strong>
              第 {e.version} 次 · {e.action}
            </strong>
            <span>
              {formatTime(e.created)}　{e.actor}
            </span>
            <div>
              <CompareLabel r={e.refs} board={board} />　{e.refs.kind}　{e.ticket && recordCode(e.ticket.id)}
            </div>
            <p>{e.note}</p>
          </div>
        ))
      ) : (
        <p>暂无人工研判记录</p>
      )}
    </div>
  )
}
