import { useEffect, useState } from 'react'
import { FileSearch2, ListTree, ArrowLeft, ArrowRight, Search } from 'lucide-react'
import { batchApi, label, sides, count, type Batch } from './batch'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import type { Locate } from './FixedEvidence'
import type { WireSource } from './wire'
import { XmlPaths } from './XmlLayout'
import './wire-xml.css'

type Entry = {
  number: number
  start: number
  col: number
  end: number
  sha: string
  record: string
  encoding: string
  namespaces: Record<string, string>
  fields: { name: string; path: string; line: number; col: number; value: string }[]
}

type Selection = { run: Batch; select: (v: Locate) => void }

export function XmlSummary({ run, select }: Selection) {
  const { can } = useAccess()
  const info = run.summary.wire?.xml
  if (!info) return null
  return (
    <div className="wf-summary">
      {sides.map((side) => {
        const t = info[side]
        if (!t) return null
        const { count: total, day } = t.controls
        return (
          <section key={side} className="wx-summary">
            <div className="wf-heading">
              <ListTree size={15} />
              <b>{label(side)} · XML</b>
              <small>
                实读 {count(t.rows)} 笔 · {t.columns} 列
                {t.inherited ? ' · 含上级 ' + t.inherited + ' 列' : ''}
              </small>
              {total ? <span>声明 {count(Number(total.value))} 笔吻合</span> : <small>未设笔数控制</small>}
              {day ? <span>报告日 {day.value} 吻合</span> : <small>未设文件报告日</small>}
              <span className="wf-gap" />
              {can('batch') && (
                <button className="link" onClick={() => select({ side, line: 1 })}>
                  <FileSearch2 size={14} />
                  查看{label(side)}记录
                </button>
              )}
            </div>
            <XmlPaths source={run.config[side] as WireSource} />
          </section>
        )
      })}
    </div>
  )
}

export function XmlEvidence({
  run,
  project,
  current,
  select,
  close,
}: Selection & { project: string; current: Locate; close: () => void }) {
  const { side, line, name } = current
  const [data, show] = useState<Entry>()
  const [error, fail] = useState('')
  const [word, search] = useState('')
  const [input, set] = useState(String(line))
  const [attempt, retry] = useState(0)
  const max = run.summary.wire!.xml![side]!.rows
  useEffect(() => {
    let active = true
    fail('')
    show(undefined)
    set(String(line))
    batchApi<Entry>(project, 'wireRecord', { id: run.id, side, line })
      .then((v) => {
        if (active) show(v)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [run.id, project, side, line, attempt])
  const to = (n: number) => {
    if (Number.isInteger(n) && n >= 1 && n <= max) select({ side, line: n, name })
  }
  const filtered = data?.fields.filter((f) =>
    (f.name + ' ' + f.path).toLowerCase().includes(word.toLowerCase().trim()),
  )
  const parents = (run.config[side] as WireSource).xml?.owners
  const selected = data?.fields.find((f) => f.name === name)
  return (
    <Overlay title={label(side) + ' XML 原件定位'} onClose={close} size="wide">
      <section className="wx-evidence">
        <div className="wx-top">
          <b>{run.docs[side].name}</b>
          <small>
            记录 {count(line)} / {count(max)}
          </small>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              to(Number(input))
            }}
          >
            <button
              type="button"
              className="secondary"
              aria-label="上一笔"
              disabled={line <= 1}
              onClick={() => to(line - 1)}
            >
              <ArrowLeft size={14} />
            </button>
            <input
              type="number"
              min={1}
              max={max}
              aria-label="XML 记录序号"
              value={input}
              onChange={(e) => set(e.target.value)}
            />
            <button type="submit" className="secondary" disabled={!input}>
              定位
            </button>
            <button
              type="button"
              className="secondary"
              aria-label="下一笔"
              disabled={line >= max}
              onClick={() => to(line + 1)}
            >
              <ArrowRight size={14} />
            </button>
          </form>
        </div>
        {error ? (
          <div className="bw-error">
            {error}{' '}
            <button className="link" onClick={() => retry(attempt + 1)}>
              重试
            </button>
          </div>
        ) : !data ? (
          <Spinner />
        ) : (
          <>
            <div className="wx-origin">
              <small>
                原件第 {data.start} 行第 {data.col} 列起 · 至第 {data.end} 行 · {data.encoding.toUpperCase()}
              </small>
              <code>{data.record}</code>
              {selected && (
                <div>
                  <b>{selected.name}</b>
                  <code>{JSON.stringify(selected.value)}</code>
                  <small>
                    第 {selected.line} 行第 {selected.col} 列
                  </small>
                </div>
              )}
            </div>
            <div className="wx-top">
              <label>
                <Search size={15} />
                <input placeholder="筛选字段或路径" value={word} onChange={(e) => search(e.target.value)} />
              </label>
              <small>已核对文件摘要。属性定位到所属开始标签，列号按字符计。</small>
            </div>
            {!filtered?.length ? (
              <small>没有匹配字段</small>
            ) : (
              <div className="wx-table">
                <table>
                  <thead>
                    <tr>
                      <th>字段与路径</th>
                      <th>解析值</th>
                      <th>原件位置</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((f) => (
                      <tr key={f.path} className={name === f.name ? 'wx-active' : ''}>
                        <td>
                          <b>{f.name}</b>
                          <code>{f.path}</code>
                          {parents?.[f.path] && (
                            <small className="wx-parent-note">取自上级 {parents[f.path]}</small>
                          )}
                        </td>
                        <td>
                          <code>{JSON.stringify(f.value)}</code>
                        </td>
                        <td>
                          第 {f.line} 行第 {f.col} 列
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <details>
              <summary>原件摘要与命名空间</summary>
              <code>SHA-256　{data.sha}</code>
              {Object.entries(data.namespaces).map(([tag, uri]) => (
                <code key={tag}>
                  {tag}　{uri}
                </code>
              ))}
            </details>
          </>
        )}
      </section>
    </Overlay>
  )
}
