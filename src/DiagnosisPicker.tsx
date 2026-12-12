import { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, Plus } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { api, type Ticket } from './domain'
import { dx, reference, type Ref, type Proposed } from './diagnosis'

export function DiagnosisPicker({
  project,
  picked,
  model,
  close,
  done,
}: {
  project: string
  picked: Ref[]
  model: boolean
  close: () => void
  done: (plan: Proposed) => void
}) {
  const [q, search] = useState('')
  const [page, goto] = useState(1)
  const [items, list] = useState<Ticket[]>([])
  const [total, count] = useState(0)
  const [busy, wait] = useState(false)
  const [pending, load] = useState(false)
  const [error, fail] = useState('')
  const [added, select] = useState<Ref[]>([])
  useEffect(() => {
    let live = true
    load(true)
    fail('')
    const timer = window.setTimeout(
      () => {
        api<{ items: Ticket[]; total: number }>('case-list', { project, q, page })
          .then((r) => {
            if (live) {
              list(r.items)
              count(r.total)
            }
          })
          .catch((e) => {
            if (live) fail(e.message)
          })
          .finally(() => {
            if (live) load(false)
          })
      },
      q ? 180 : 0,
    )
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [project, q, page])
  async function apply() {
    if (busy || !added.length) return
    fail('')
    wait(true)
    try {
      done(await dx<Proposed>(project, 'analyze', { items: [...picked, ...added].map(reference), model }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title="追加关联问题"
      size="wide"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <span className="form-error" role="alert">
              {error}
            </span>
          )}
          <button className="secondary" onClick={close} disabled={busy}>
            取消
          </button>
          <button className="primary" onClick={apply} disabled={busy || !added.length}>
            {busy ? <Spinner /> : <Plus size={14} />}追加 {added.length} 条并重新研判
          </button>
        </>
      }
    >
      <div className="dx">
        <input
          type="search"
          placeholder="按标题、编号或模块查找同类问题"
          maxLength={100}
          value={q}
          onChange={(e) => {
            search(e.target.value)
            goto(1)
          }}
        />
        <p>原勾选 {picked.length} 条。重新研判后保留填写的归因内容，未勾选的问题从本次范围移除。</p>
        <div className="dx-list">
          {items.map((r) => {
            const kept = picked.some((v) => v.id === r.id)
            const active = added.some((v) => v.id === r.id)
            return (
              <label className="dx-check dx-candidate" key={r.id}>
                <input
                  type="checkbox"
                  disabled={busy || pending || kept || (!active && picked.length + added.length >= 50)}
                  checked={kept || active}
                  onChange={(e) =>
                    select(e.target.checked ? [...added, reference(r)] : added.filter((v) => v.id !== r.id))
                  }
                />
                <div>
                  <b>{r.title}</b>
                  <p>
                    {[r.externalRef?.external, r.category, r.owner, r.status, kept ? '已关联' : '']
                      .filter(Boolean)
                      .join(' · ')}
                  </p>
                </div>
              </label>
            )
          })}
          {!pending && !items.length && <p>暂无匹配的问题</p>}
        </div>
        <div className="dx-paging">
          {pending && <Spinner />}
          <button
            className="icon-btn"
            aria-label="关联上一页"
            onClick={() => goto(page - 1)}
            disabled={page === 1 || pending || busy}
          >
            <ChevronLeft size={15} />
          </button>
          {page} / {Math.max(1, Math.ceil(total / 25))}
          <button
            className="icon-btn"
            aria-label="关联下一页"
            onClick={() => goto(page + 1)}
            disabled={page * 25 >= total || pending || busy}
          >
            <ChevronRight size={15} />
          </button>
        </div>
      </div>
    </Overlay>
  )
}
