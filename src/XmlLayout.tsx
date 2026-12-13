import { useEffect, useState } from 'react'
import { XmlParents } from './XmlParents'
import { ListTree } from 'lucide-react'
import { batchApi, count, label, type Material, type Side } from './batch'
import { Spinner } from './common'
import type { XmlSpec, WireSource } from './wire'
import './wire-xml.css'

type Group = { path: string; rows: number; columns: number; absent: number }
type Info = {
  id: string
  sha: string
  groups: Group[]
  controls: string[]
  namespaces: Record<string, string>
}

export function XmlLayout({
  doc,
  side,
  project,
  value,
  change,
}: {
  doc: Material
  side: Side
  project: string
  value?: XmlSpec
  change: (xml: XmlSpec) => void
}) {
  const [info, set] = useState<Info>()
  const [error, fail] = useState('')
  const [attempt, retry] = useState(0)
  useEffect(() => {
    let active = true
    fail('')
    set(undefined)
    batchApi<Info>(project, 'wireSchema', { id: doc.id })
      .then((data) => {
        if (active) {
          if (data.id !== doc.id || data.sha !== doc.sha) throw Error('文件摘要变化，请重新选择报文')
          set(data)
        }
      })
      .catch((e) => {
        if (active) fail((e as Error).message)
      })
    return () => {
      active = false
    }
  }, [project, doc.id, doc.sha, attempt])
  if (error)
    return (
      <div className="bw-error">
        {error}　
        <button type="button" className="link" onClick={() => retry(attempt + 1)}>
          重读结构
        </button>
      </div>
    )
  if (!info) return <Spinner />
  const group = info.groups.find((g) => g.path === value?.record)
  const choices = info.controls.filter((c) => !group || (c !== group.path && !c.startsWith(group.path + '/')))
  const role = label(side)
  return (
    <div className="wx-structure">
      <label>
        XML 明细路径
        <select
          aria-label={role + ' XML 记录路径'}
          value={group?.path || ''}
          onChange={(e) => change({ record: e.target.value, day: '', count: '' })}
        >
          <option value="">请选择一笔业务对应的元素</option>
          {info.groups.map((g) => (
            <option key={g.path} value={g.path} disabled={g.absent > 0}>
              {count(g.rows)} 笔 · {g.path}
              {g.absent ? ' · 缺少标签' : ''}
            </option>
          ))}
        </select>
      </label>
      {group && value ? (
        <>
          <div className="wx-facts">
            <ListTree size={15} />
            <b>{count(group.rows)} 笔</b> · {group.columns} 列
            {!!value.inherit?.length && <span>另取上级 {value.inherit.length} 列</span>}
            {group.absent > 0 && <b className="wm-warn">缺 {count(group.absent)} 项，请核对标签</b>}
          </div>
          <div className="wx-pair">
            {(['count', 'day'] as const).map((key) => {
              const name = key === 'count' ? '声明笔数' : '报告日'
              const other = value[key === 'count' ? 'day' : 'count']
              return (
                <label key={key}>
                  {name}
                  <select
                    aria-label={role + ' XML ' + name}
                    title={value[key]}
                    value={value[key] || ''}
                    onChange={(e) => change({ ...value, [key]: e.target.value })}
                  >
                    <option value="">未设置</option>
                    {choices.map((c) => (
                      <option key={c} value={c} disabled={c === other || !!value.inherit?.includes(c)}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
              )
            })}
          </div>
          <XmlParents
            key={group.path}
            project={project}
            subject={role}
            doc={doc}
            value={value}
            change={change}
            columns={group.columns}
          />
          <small>读取选定路径下的明细。可指定文件头尾的单值控制项，整份读取后核对。</small>
        </>
      ) : (
        <small>共 {info.groups.length} 个候选层级。重复子组请按更细的业务键分别检查。</small>
      )}
      {info.groups.some((g) => !!g.absent) && (
        <small className="wm-warn">有记录缺少标签或属性。请按相同结构提供明细，空元素可保留。</small>
      )}
      {Object.keys(info.namespaces).length > 0 && (
        <details>
          <summary>命名空间 · {Object.keys(info.namespaces).length}</summary>
          {Object.entries(info.namespaces).map(([a, u]) => (
            <code key={a}>
              {a}　{u}
            </code>
          ))}
        </details>
      )}
    </div>
  )
}

export function XmlPaths({ source }: { source: WireSource }) {
  if (!source.xml?.paths) return null
  return (
    <details className="wx-paths">
      <summary>核对 XML 路径 · {source.names.length} 列</summary>
      {source.xml.day && (
        <div>
          <b>报告日</b>
          <code>{source.xml.day}</code>
        </div>
      )}
      {source.xml.count && (
        <div>
          <b>声明笔数</b>
          <code>{source.xml.count}</code>
        </div>
      )}
      {source.xml.paths.map((p, i) => (
        <div key={p}>
          <b>
            {source.xml?.owners?.[p] ? '上级 · ' : ''}
            {source.names[i]}
          </b>
          <code>{p}</code>
        </div>
      ))}
    </details>
  )
}
