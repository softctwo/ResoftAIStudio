import { XmlEvidence, XmlSummary } from './XmlEvidence'
import { FixedEvidence, FixedSummary, type Locate } from './FixedEvidence'
import { useAccess } from './Access'
import { useEffect, useState } from 'react'
import { ArrowRight, FileSearch, Search, Layers3 } from 'lucide-react'
import { batchApi, count, keyLabel, type Batch, type BatchesProps } from './batch'
import { Pager, type Focus } from './BatchRecords'
import { Spinner } from './common'
import { categories, kinds, totalMarks, type Cell, type Category } from './wire'
import './wire.css'

type Props = Pick<BatchesProps, 'project' | 'investigate'> & {
  run: Batch
  filter?: string
  move: (focus: Focus) => void
  only?: string
}
const limit = 25
function Value({ v, n, line, xml = false }: { v: string; n: string | null; line: number; xml?: boolean }) {
  return (
    <div className="wm-value">
      <small>
        {xml ? '记录' : '行'} {count(line)}
      </small>
      <code>{v ? JSON.stringify(v).slice(1, -1) : '∅'}</code>
      {n !== v && (
        <span>
          <ArrowRight size={12} />
          {n === null ? '无效' : n || '∅'}
        </span>
      )}
    </div>
  )
}

export default function WirePanel({ run, project, filter, move, investigate, only }: Props) {
  const [focus, locate] = useState<Locate>()
  const { can } = useAccess()
  const wire = run.config.wire!
  const s = run.summary.wire!
  const [category, scope] = useState<Category | ''>(filter === 'format' ? 'format' : '')
  const [index, field] = useState<number>()
  const [q, search] = useState('')
  const [page, go] = useState(1)
  const [data, load] = useState<{ items: Cell[]; total: number }>()
  const [error, fail] = useState('')
  const [attempt, retry] = useState(0)
  useEffect(() => {
    let active = true
    fail('')
    load(undefined)
    batchApi<{ items: Cell[]; total: number }>(project, 'wireCells', {
      id: run.id,
      index,
      category,
      page,
      size: limit,
      k: only,
    })
      .then((d) => {
        if (active) load(d)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [run.id, project, index, page, category, attempt, only])
  const stats = (v: (typeof s.columns)[number] | typeof s) => (category ? v[category] : totalMarks(v))
  const filtered = s.columns
    .filter((x) => {
      const c = wire.columns[x.index]
      return (c.left + ' ' + c.right).toLowerCase().includes(q.toLowerCase().trim())
    })
    .sort((a, b) => stats(b) - stats(a) || a.index - b.index)
  function pick(v?: number) {
    go(1)
    field(v)
  }
  return (
    <section className="card wm-panel">
      <div className="wm-head">
        <h3>
          <Layers3 size={16} />
          字段核对
        </h3>
        <span>
          已配对 <b>{count(s.paired)}</b> 个业务键 · 每笔 {s.columns.length} 个字段
        </span>
        <button className="link" onClick={() => move({ view: 'results', filter: 'diff' })}>
          未配对 {count(s.unpaired)} 个键，查看明细 <ArrowRight size={14} />
        </button>
      </div>
      <XmlSummary run={run} select={locate} />
      {focus && s.xml?.[focus.side] && (
        <XmlEvidence
          run={run}
          project={project}
          current={focus}
          select={locate}
          close={() => locate(undefined)}
        />
      )}
      <FixedSummary run={run} select={locate} />
      {focus && s.fixed?.[focus.side] && (
        <FixedEvidence
          run={run}
          project={project}
          current={focus}
          select={locate}
          close={() => locate(undefined)}
        />
      )}
      <div className="wm-summary">
        {(['', ...Object.keys(categories)] as (Category | '')[]).map((k) => (
          <button
            key={k}
            aria-pressed={category === k}
            onClick={() => {
              scope(k)
              go(1)
            }}
          >
            {k ? categories[k] : '全部异常'}
            <b>{count(k ? s[k] : totalMarks(s))}</b>
          </button>
        ))}
      </div>
      <div className="wm-analysis">
        <div className="wm-list">
          <label className="bc-search">
            <Search size={14} />
            <input
              value={q}
              aria-label="搜索报文列"
              placeholder="搜索两侧字段"
              onChange={(e) => search(e.target.value)}
            />
          </label>
          <button aria-pressed={index === undefined} onClick={() => pick()}>
            全部字段<b>{count(stats(s))}</b>
          </button>
          <div>
            {filtered.map((x) => (
              <button key={x.index} aria-pressed={index === x.index} onClick={() => pick(x.index)}>
                <span>
                  {wire.columns[x.index].left}
                  <small>{wire.columns[x.index].right}</small>
                </span>
                <b>{count(stats(x))}</b>
              </button>
            ))}
            {!filtered.length && <small>未找到该列</small>}
          </div>
        </div>
        <div className="wm-results">
          <div className="wm-cap">
            <b>
              {index === undefined
                ? '全部字段'
                : wire.columns[index].left + ' / ' + wire.columns[index].right}
            </b>
            <small>
              {s.xml ? 'XML 按记录序号定位，展示解析值。' : '逐笔展示原行与原值，'}
              箭头后为比较值。差额按本次减基准。
            </small>
          </div>
          {error ? (
            <div className="bw-error" role="alert">
              {error}{' '}
              <button className="link" onClick={() => retry((v) => v + 1)}>
                重试
              </button>
            </div>
          ) : !data ? (
            <Spinner />
          ) : !data.total ? (
            <div className="bc-empty-cell">
              {category === 'format' ? '没有仅格式或单位不同的字段' : '当前范围内没有此类字段异常'}
              {s.unpaired > 0 && <small>另有 {count(s.unpaired)} 个键无法配对，请核实整笔记录。</small>}
            </div>
          ) : (
            <>
              <div className="wm-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>业务键与字段</th>
                      <th>本次原值</th>
                      <th>基准原值</th>
                      <th>核对结论</th>
                      {investigate && category !== 'format' && <th>跟进</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((c) => {
                      const col = wire.columns[c.index]
                      return (
                        <tr key={c.ll + '-' + c.index}>
                          <td>
                            <code>{keyLabel(c.key)}</code>
                            <b>{col.left}</b>
                            <small>
                              {col.right} · {kinds[col.kind]}
                            </small>
                          </td>
                          <td>
                            <Value xml={!!s.xml?.left} v={c.left} n={c.lv} line={c.ll} />
                            {(s.fixed?.left || s.xml?.left) && can('batch') && (
                              <button
                                className="link"
                                onClick={() => locate({ side: 'left', line: c.ll, name: col.left })}
                              >
                                {s.xml?.left ? '本次 XML 定位' : '本次原行'}
                              </button>
                            )}
                          </td>
                          <td>
                            <Value xml={!!s.xml?.right} v={c.right} n={c.rv} line={c.rl} />
                            {(s.fixed?.right || s.xml?.right) && can('batch') && (
                              <button
                                className="link"
                                onClick={() => locate({ side: 'right', line: c.rl, name: col.right })}
                              >
                                {s.xml?.right ? '基准 XML 定位' : '基准原行'}
                              </button>
                            )}
                          </td>
                          <td>
                            <span className={c.category === 'format' ? 'bc-green' : 'wm-warn'}>
                              {c.reason}
                            </span>
                            {c.delta !== null && (
                              <b>
                                差 {c.delta}
                                {col.kind === 'money' ? ' 元' : ''}
                              </b>
                            )}
                          </td>
                          {investigate && c.category !== 'format' && (
                            <td>
                              <button
                                className="link"
                                onClick={() => investigate({ run: run.id, k: c.k, view: 'results' })}
                              >
                                <FileSearch size={14} />
                                调查
                              </button>
                            </td>
                          )}
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              <div className="bc-grid-footer">
                <small>共 {count(data.total)} 处</small>
                <Pager key={page} page={page} pages={Math.ceil(data.total / limit)} go={go} />
              </div>
            </>
          )}
        </div>
      </div>
    </section>
  )
}
