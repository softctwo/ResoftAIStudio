import { useState } from 'react'
import { ArrowLeft, ArrowRight, Copy, Database, GitFork, KeyRound, Search, Table2 } from 'lucide-react'
import { copy, Loading, None, Pages, useQuery } from './Shared'
import { num, type Anchor, type Context, type Dictionary, type DocumentInfo } from './reference'

type Props = { d: DocumentInfo; c: Context; jump: (n: number, line?: number) => void }
export default function DictionaryView({ d, c, jump }: Props) {
  const [query, search] = useState('')
  const [table, select] = useState('')
  const [logic, logical] = useState(false)
  const [page, go] = useState(1)
  const state = useQuery<Dictionary>(c.request, 'dictionary', { id: d.id, query, table, page })
  const v = state.value
  const t = v?.table
  function choose(code: string) {
    select(code)
    search('')
    go(1)
  }
  function origin(a: Anchor) {
    return (
      <button
        className="ref-link"
        onClick={() => jump(a.n, a.line)}
        title={a.sheet + ' · 第 ' + a.source + ' 行'}
      >
        {a.sheet} {a.source}
      </button>
    )
  }
  return (
    <div className="ref-dict">
      <div className="ref-line">
        <label className="ref-input">
          <Search size={15} />
          <input
            aria-label="在字典内查询"
            value={query}
            placeholder="表名、字段、注释、业务定义、值域"
            onChange={(e) => {
              search(e.target.value)
              select('')
              go(1)
            }}
          />
        </label>
        {v && (
          <small>
            {num(v.tables.length)} 张表 · {num(v.hits)} 个字段
          </small>
        )}
        <div className="ref-grow" />
        <div className="ref-segment">
          <button aria-pressed={!logic} onClick={() => logical(false)}>
            <Table2 size={15} />
            物理视图
          </button>
          <button aria-pressed={logic} onClick={() => logical(true)}>
            <GitFork size={15} />
            逻辑视图
          </button>
        </div>
      </div>
      {!v ? (
        <Loading error={state.error} />
      ) : !t ? (
        <None title="未找到匹配的表或字段" />
      ) : (
        <div className="ref-split">
          <div className="ref-block ref-object-menu">
            <div className="ref-cap">
              <Database size={15} />
              {d.meta.system}
            </div>
            <div className="ref-list">
              {v.tables.map((a) => (
                <button key={a.code} aria-pressed={t.code === a.code} onClick={() => choose(a.code)}>
                  <span>
                    <b>{logic ? a.label || a.code : a.code}</b>
                    <small>{logic ? a.code : a.label || '未标中文名'}</small>
                  </span>
                  <em>{num(a.hits)}</em>
                </button>
              ))}
            </div>
          </div>
          <div className="ref-table-body">
            <div className="ref-line">
              <h3>{logic ? t.label || t.code : t.code}</h3>
              <small>{logic ? t.code : t.label}</small>
              <span className="ref-grow" />
              {origin(t.anchor)}
            </div>
            <p>{t.body || '原件没有提供表定义。'}</p>
            {logic && (
              <div className="ref-relations">
                <div className="ref-line">
                  <b>业务关系</b>
                  <small>仅显示原件登记的联合键与基数</small>
                </div>
                {!v.relations.length ? (
                  <small>这张表未登记表间业务关系。</small>
                ) : (
                  v.relations.map((r) => {
                    const forward = t.code === r.src
                    const related = forward ? r.dst : r.src
                    return (
                      <div className="ref-relation" key={r.seq}>
                        <div className="ref-node">
                          <Table2 size={15} />
                          <div>
                            <b>{t.label || t.code}</b>
                            <small>{t.code}</small>
                          </div>
                        </div>
                        <div className="ref-edge">
                          <b>{forward ? r.shape : r.shape.split(':').reverse().join(':')}</b>
                          {forward ? <ArrowRight size={17} /> : <ArrowLeft size={17} />}
                        </div>
                        <button className="ref-node" onClick={() => choose(related)}>
                          <Table2 size={15} />
                          <div>
                            <b>{v.labels[related] || related}</b>
                            <small>{related}</small>
                          </div>
                        </button>
                        <div>
                          <b>{r.meaning || '未注明关系说明'}</b>
                          <code>
                            {r.pairs.map(([a, b]) => r.src + '.' + a + ' = ' + r.dst + '.' + b).join(' AND ')}
                          </code>
                          {origin(r.anchor)}
                        </div>
                      </div>
                    )
                  })
                )}
              </div>
            )}
            <div className="ref-scroll ref-data-table">
              <table>
                <thead>
                  <tr>
                    <th>{logic ? '业务字段' : '物理字段'}</th>
                    <th>{logic ? '业务定义' : '类型与约束'}</th>
                    <th>{logic ? '取值范围与注释' : '字段注释与业务定义'}</th>
                    <th>出处</th>
                  </tr>
                </thead>
                <tbody>
                  {v.fields.map((f) => (
                    <tr key={f.code}>
                      <td>
                        <button
                          className="ref-title"
                          title="复制物理路径"
                          onClick={() => void copy(f.tbl + '.' + f.code, c.toast)}
                        >
                          {['是', 'y', 'yes', '1', 'true', 'pk'].includes(f.pk.toLowerCase()) && (
                            <KeyRound size={13} />
                          )}
                          <b>{logic ? f.label || f.code : f.code}</b>
                          <Copy size={12} />
                        </button>
                        <small>{logic ? f.code : f.label}</small>
                      </td>
                      <td>
                        {logic ? (
                          f.definition || '—'
                        ) : (
                          <>
                            {f.datatype || '未标类型'}
                            <small>
                              主键 {f.pk || '未标'} · 可空 {f.nullable || '未标'}
                            </small>
                          </>
                        )}
                      </td>
                      <td>
                        {logic ? f.domain || '—' : f.comment || '—'}
                        <small>{logic ? f.comment : f.definition}</small>
                      </td>
                      <td>{origin(f.anchor)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pages page={page} size={60} total={v.total} go={go} />
          </div>
        </div>
      )}
    </div>
  )
}
