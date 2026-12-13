import { useState } from 'react'
import { BookOpen, Files, LockKeyhole, Users } from 'lucide-react'
import type { Book, Compiled } from './folio'
import './folio.css'

export function Paper({ book, stamp }: { book: Book; stamp?: string }) {
  return (
    <article className={'fo-paper fo-' + book.style}>
      <header>
        <span>{book.header}</span>
        <span>{'交接记录　' + book.no}</span>
      </header>
      <h2>{book.title}</h2>
      <div className="fo-meta">{book.subtitle}</div>
      {book.sections.map((s, i) => (
        <section key={i}>
          <h3>
            <span>{String(i + 1).padStart(2, '0')}</span>
            {s.heading}
          </h3>
          {s.note && <p>{s.note}</p>}
          {s.rows && (
            <div className="fo-grid">
              <table>
                <colgroup>
                  {s.widths?.map((v, j) => (
                    <col key={j} style={{ width: v + '%' }} />
                  ))}
                </colgroup>
                <thead>
                  <tr>
                    {s.labels?.map((v, j) => (
                      <th key={j}>{v}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {s.rows.map((r, j) => (
                    <tr key={j}>
                      {r.map((v, k) => (
                        <td key={k}>{v}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ))}
      <footer>
        <b>交接确认</b>
        <p>请核对本册的适用范围与例外。签收记录由双方另行确认。</p>
        <div>交接人　________　　接收人　________　　日期　________</div>
        {stamp && <small>交接记录　{stamp.slice(0, 20)}</small>}
      </footer>
    </article>
  )
}

export function FolioReader({ data, stamp }: { data: Compiled; stamp?: string }) {
  const [open, expand] = useState(!!data.client.length)
  const [share, show] = useState(!!data.client.length)
  const [index, choose] = useState(0)
  const items = share ? data.client : data.internal
  return (
    <div className="fo-reader">
      <div className="fo-bar">
        <b>
          <Files size={16} /> 成套文档
        </b>
        <button
          className="link"
          aria-pressed={open && !share}
          onClick={() => {
            show(false)
            expand(true)
            choose(0)
          }}
        >
          <LockKeyhole size={14} />
          内部 {data.internal.length} 份
        </button>
        {!!data.client.length && (
          <button
            className="link"
            aria-pressed={open && share}
            onClick={() => {
              show(true)
              expand(true)
              choose(0)
            }}
          >
            <Users size={14} />
            客户 {data.client.length} 份
          </button>
        )}
        <button className="link fo-more" onClick={() => expand(!open)}>
          <BookOpen size={14} />
          {open ? '收起正文' : '核对正文'}
        </button>
      </div>
      {open && (
        <>
          <div className="fo-bar fo-choose">
            <select aria-label="核对分册" value={index} onChange={(e) => choose(Number(e.target.value))}>
              {items.map((v, i) => (
                <option key={v.code} value={i}>
                  {v.no}　{v.title}
                </option>
              ))}
            </select>
            <small>
              {share ? '这部分文字会出现在客户包中，请逐册核对。' : '内部使用，含工作项和原系统口径。'}
            </small>
          </div>
          <div key={Number(share) + '-' + index} className="fo-preview">
            <Paper book={items[index]} stamp={share ? undefined : stamp} />
          </div>
        </>
      )}
    </div>
  )
}
