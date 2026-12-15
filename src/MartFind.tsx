import { ArrowLeft, ArrowRight, BookOpen, ChevronLeft, ChevronRight, Search } from 'lucide-react'
import { layers, roleNames, type Profile, type View } from './mart'

type Entry = {
  id: string
  column: string
  unit: string
  role: string
  source: string
  reason: string
  matches: number
  actions: { label: string; text: string }[]
}

export type Directory = {
  items: Entry[]
  count: number
  views: number
  page: number
  size: number
  terms: string[]
  subject: string
  mode: 'columns' | 'fields' | 'views' | 'units' | 'route'
  units: string[]
  question: string
}

export type Selection = { result: Directory; view?: string; previous?: Directory }

// Only classify the input here. The server does name lookup, checks the current
// project and validates every suggested question with the standard parser.
export function dictionaryIntent(question: string) {
  const text = question.trim().replace(/^(请帮我|帮我|请问|请|想知道|我想知道)\s*/, '')
  return (
    /^(?:[【\[]|(?:在|从).+(?:中|里)|(?:查找|搜索|查看|列出|找|查)(?:数据表|表|视图|字段|列|字典)|查询字典|全部表|所有表|可查视图)/.test(
      text,
    ) ||
    /(?:哪(?:些|几[个张]?|一?[个张])|包含哪些|有什么(?:样的)?)(?:数据表|表|视图|列|字段)|(?:表|视图)列表|(?:字段名?|列名?)(?:叫|是)/.test(
      text,
    ) ||
    /(?:叫什么|单位(?:是(?:什么|多少|元还是分)|如何|怎么填)?|的(?:数据表|表|视图))[？。!?！]*$/.test(text)
  )
}

type Props = {
  profile: Profile
  selection: Selection
  search: (page: number, view?: string) => void
  back: () => void
  change: (text: string) => void
  pick: (id: string, text: string) => void
}

const physical = (v: View) => [v.schema, v.table].filter(Boolean).join('.')

export default function MartFind({ profile, selection, search, back, pick, change }: Props) {
  const { result: data, previous, view } = selection
  const fields = data.mode !== 'views' && data.mode !== 'route'
  const views = new Map(profile.views.map((v) => [v.id, v]))
  const first = data.page * data.size + 1
  const pages = Math.ceil(data.count / data.size)
  const hasUnits = data.units.length > 1
  const heading = data.mode === 'route' ? '选择查询来源' : fields ? '字段位置与口径' : '已登记视图'
  return (
    <section className="mt-find" aria-label="字典结果" tabIndex={-1}>
      <div className="mt-heading">
        <h3>
          <BookOpen size={17} />
          {heading}
          {data.count > 0 && (
            <span className="mt-pill">
              {data.views} 个视图{fields ? ' · ' + data.count + ' 列' : ''}
            </span>
          )}
        </h3>
        {previous ? (
          <button className="link" onClick={back}>
            <ArrowLeft size={14} />
            返回查找结果
          </button>
        ) : (
          <small>仅查项目登记信息 · 不连接业务库</small>
        )}
      </div>
      {data.count === 0 ? (
        <div className="mt-find-empty">
          <Search size={20} />
          <div>
            <strong>当前数据源中未找到匹配的{fields ? '字段' : '视图'}</strong>
            <p>请核对授权清单中的名称或改用物理列名。多个字段用顿号隔开，只列出同时包含它们的视图。</p>
            <button className="link" onClick={() => change('有哪些表')}>
              查看全部已登记视图 <ArrowRight size={14} />
            </button>
          </div>
        </div>
      ) : (
        <>
          {data.mode === 'route' ? (
            <p>
              待带入的问句　<b>{data.question}</b>
            </p>
          ) : data.subject || data.terms.length > 1 ? (
            <small>
              {data.subject}
              {data.subject && data.terms.length > 0 ? ' · ' : ''}
              {data.terms.length > 1 ? '同时包含 ' : ''}
              {data.terms.join('、')}
            </small>
          ) : null}
          {hasUnits && (
            <div className="mt-find-note">
              <b>金额单位不同</b>
              <span>
                匹配的字段使用{data.units.join('、')}。各视图按本身单位取数，跨系统汇总前请核对换算。
              </span>
            </div>
          )}
          <div className="mt-find-list" role="list">
            {data.items.map((entry) => {
              const v = views.get(entry.id)!
              const col = entry.column
              const label = entry.role === 'key' && v.layer === 'report' ? '指标代码' : roleNames[entry.role]
              const multiple = entry.matches > 1 && data.terms.length === 1 && data.mode !== 'columns'
              return (
                <div className="mt-find-item" role="listitem" key={JSON.stringify([v.id, col])}>
                  <div>
                    <button
                      className="mt-find-view link"
                      title={'查看 ' + v.label + ' 的已登记字段'}
                      onClick={() => search(0, v.id)}
                    >
                      {v.label}
                    </button>
                    <small>
                      {layers[v.layer]} · {physical(v)}
                    </small>
                  </div>
                  <div>
                    {col ? (
                      <>
                        <strong>{v.titles[col] || col}</strong>
                        {v.titles[col] && <code>{col}</code>}
                      </>
                    ) : (
                      <>
                        <strong>
                          {v.columns.length} 列 · {entry.unit}
                        </strong>
                        <small>
                          {v.dialect} · {v.dateFormat}
                        </small>
                      </>
                    )}
                  </div>
                  <div>
                    {col ? (
                      <>
                        <span>
                          {label || '其他字段'}
                          {entry.role === 'value' && <b className="mt-find-unit">{entry.unit}</b>}
                          {entry.role === 'day' ? ' · ' + v.dateFormat : ''}
                        </span>
                        <small>
                          {[entry.reason, entry.source, multiple ? '同视图多列匹配' : '']
                            .filter(Boolean)
                            .join(' · ')}
                        </small>
                      </>
                    ) : (
                      <button className="link" onClick={() => search(0, v.id)}>
                        查看字段
                        <ChevronRight size={13} />
                      </button>
                    )}
                  </div>
                  <div className="mt-find-actions">
                    {entry.actions.map((a) => (
                      <button type="button" key={a.label} title={a.text} onClick={() => pick(v.id, a.text)}>
                        {a.label}
                      </button>
                    ))}
                    {!entry.actions.length && <small>请核实列名和角色</small>}
                  </div>
                </div>
              )
            })}
          </div>
          <div className="mt-heading">
            <small>
              点视图名看字段。右侧操作只带入问题，取数前仍需预览和确认。联测口径含初步建议，需人工核实。
            </small>
            {pages > 1 && (
              <div className="mt-line">
                <button className="link" disabled={!data.page} onClick={() => search(data.page - 1, view)}>
                  <ChevronLeft size={14} />
                  上一页
                </button>
                <small>
                  {first}–{first + data.items.length - 1} / {data.count}
                </small>
                <button
                  className="link"
                  disabled={data.page >= pages - 1}
                  onClick={() => search(data.page + 1, view)}
                >
                  下一页
                  <ChevronRight size={14} />
                </button>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  )
}
