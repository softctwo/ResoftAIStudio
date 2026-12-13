import { useEffect, useState } from 'react'
import { batchApi, count, type Material } from './batch'
import type { XmlSpec } from './wire'

type Candidate = { scope: string; groups: number; occurrences: number }
type Choices = { id: string; sha: string; record: string; options: Record<string, Candidate> }

export function XmlParents({
  project,
  doc,
  subject,
  columns,
  value,
  change,
}: {
  project: string
  doc: Material
  subject: string
  columns: number
  value: XmlSpec
  change: (next: XmlSpec) => void
}) {
  const { record, day, count: control, inherit = [] } = value
  const [data, show] = useState<Choices>()
  const [error, fail] = useState('')
  const [attempt, retry] = useState(0)
  const [query, search] = useState('')
  useEffect(() => {
    let active = true
    fail('')
    show(undefined)
    batchApi<Choices>(project, 'wireSchema', { id: doc.id, record })
      .then((d) => {
        if (!active) return
        if (d.sha !== doc.sha || d.id !== doc.id || d.record !== record)
          throw Error('文件或明细路径已变化，请重新核对。')
        show(d)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [doc.id, doc.sha, record, project, attempt])
  if (error)
    return (
      <small className="wm-warn">
        {error}　
        <button type="button" className="link" onClick={() => retry(attempt + 1)}>
          重读上级字段
        </button>
      </small>
    )
  if (!data) return <small>识别可取的上级字段…</small>
  const options = Object.entries(data.options).filter(([p]) => p !== day && p !== control)
  const selected = new Set(inherit)
  const remaining = Math.min(512 - columns, 16) - selected.size
  const list = options.filter(([p]) => p.toLowerCase().includes(query.trim().toLowerCase()))
  if (!inherit.length && !options.length) return null
  const update = (name: string) => {
    const fields = selected.has(name) ? inherit.filter((v) => v !== name) : [...inherit, name]
    change({ record, day, count: control, inherit: fields })
  }
  return (
    <details className="wx-parents">
      <summary>
        {subject}上级字段 · 已选 {inherit.length} 列
      </summary>
      <small>
        只选择同一上级内先于明细出现的单值。最多再选 {Math.max(0, remaining)} 列。切换上级后重新取值。
      </small>
      {inherit.length > 0 && (
        <div className="wx-selected">
          {inherit.map((p) => (
            <button type="button" key={p} onClick={() => update(p)} aria-label={'移除 ' + p} title={p}>
              {p} ×
            </button>
          ))}
        </div>
      )}
      {options.length > 6 && (
        <input placeholder="筛选上级字段路径" value={query} onChange={(e) => search(e.target.value)} />
      )}
      <div className="wx-options">
        {!list.length && <small>没有匹配项</small>}
        {list.map(([path, c]) => (
          <label key={path}>
            <input
              type="checkbox"
              aria-label={subject + '上级 ' + path}
              checked={selected.has(path)}
              disabled={!selected.has(path) && remaining <= 0}
              onChange={() => update(path)}
            />
            <span>
              <code>{path}</code>
              <small>
                作用范围 {c.scope}　·　{count(c.groups)} 组
              </small>
              {c.occurrences < c.groups && (
                <small className="wm-warn">
                  只有 {count(c.occurrences)} 组有值。含明细的上级缺少此字段会停止核对。
                </small>
              )}
            </span>
          </label>
        ))}
      </div>
    </details>
  )
}
