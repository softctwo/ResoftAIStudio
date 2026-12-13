import { useEffect, useState } from 'react'
import { ChevronRight, ChevronLeft, ClipboardCopy, FileSearch2, Info, SearchX } from 'lucide-react'
import { Spinner } from '../common'
import {
  categories,
  link,
  num,
  refLabel,
  type Context,
  type Evidence,
  type Kind,
  type Request,
} from './reference'

export function useQuery<T>(call: Request, op: string, body: object, active = true, rev?: unknown) {
  const id = JSON.stringify([op, body, rev])
  const [state, set] = useState<{ id: string; value?: T; error?: string }>()
  useEffect(() => {
    if (!active) return
    let live = true
    call<T>(op, body)
      .then((value) => {
        if (live) set({ id, value })
      })
      .catch((e) => {
        if (live) set({ id, error: e.message })
      })
    return () => {
      live = false
    }
  }, [id, active, call])
  return active && state?.id === id ? state : { id, value: undefined, error: undefined }
}
export function Loading({ error, label = '读取中' }: { error?: string; label?: string }) {
  return error ? (
    <div className="ref-error" role="alert">
      {error}
    </div>
  ) : (
    <div className="ref-center" role="status">
      <Spinner />
      {label}
    </div>
  )
}
export function None({
  title,
  note,
  children,
}: {
  title: string
  note?: string
  children?: React.ReactNode
}) {
  return (
    <div className="ref-center ref-empty">
      <SearchX size={27} />
      <b>{title}</b>
      {note && <p>{note}</p>}
      {children}
    </div>
  )
}
export function Pages({
  page,
  size,
  total,
  go,
}: {
  page: number
  size: number
  total: number
  go: (v: number) => void
}) {
  const end = Math.max(1, Math.ceil(total / size))
  return (
    <div className="ref-pages">
      <span>共 {num(total)} 项</span>
      {end > 1 && (
        <>
          <button className="ref-icon" title="上一页" disabled={page <= 1} onClick={() => go(page - 1)}>
            <ChevronLeft size={15} />
          </button>
          {page} / {end}
          <button className="ref-icon" title="下一页" disabled={page >= end} onClick={() => go(page + 1)}>
            <ChevronRight size={15} />
          </button>
        </>
      )}
    </div>
  )
}
export function KindMark({ kind }: { kind: Kind }) {
  const { short, icon: Icon } = categories[kind]
  return (
    <span className={'ref-tag ' + kind}>
      <Icon size={13} />
      {short}
    </span>
  )
}
export function Hints({ lines }: { lines: string[] }) {
  return !lines.length ? null : (
    <div className="ref-notes">
      <Info size={15} />
      <div>
        {lines.map((x, i) => (
          <p key={i}>{x}</p>
        ))}
      </div>
    </div>
  )
}
export async function copy(s: string, toast: Context['toast']) {
  try {
    await navigator.clipboard.writeText(s)
    toast('已复制到剪贴板')
  } catch {
    toast('无法访问剪贴板，请直接选择文本复制')
  }
}
export function EvidenceList({ items, c }: { items: Evidence[]; c: Context }) {
  return (
    <div className="ref-evidence">
      {items.map((v) => (
        <article key={v.ref}>
          <div className="ref-line">
            <span className="ref-number">{v.ref}</span>
            <KindMark kind={v.kind} />
            <button onClick={() => c.read(link(v))} className="ref-title">
              {v.title}
            </button>
            <small>{v.release}</small>
            <span className="ref-grow" />
            <small>{v.method}</small>
          </div>
          <blockquote>{v.quote}</blockquote>
          <div className="ref-line">
            <small>
              {v.via || v.chapter}　·　{v.label}　·　单元内第 {v.line} 行
            </small>
            <span className="ref-grow" />
            <button className="ref-link" onClick={() => void copy(v.quote + '\n' + refLabel(v), c.toast)}>
              <ClipboardCopy size={14} />
              复制引文
            </button>
            <button className="ref-link" onClick={() => c.read(link(v))}>
              <FileSearch2 size={14} />
              定位原文
            </button>
          </div>
        </article>
      ))}
    </div>
  )
}
