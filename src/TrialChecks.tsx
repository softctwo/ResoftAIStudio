import { useState, type ReactNode } from 'react'
import {
  ArrowUpRight,
  Check,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  FileSearch,
  Table2,
} from 'lucide-react'
import { points } from './meeting'
import {
  coordinate,
  display,
  inputValue,
  type Trial,
  type TrialData,
  type Binding,
  type Observation,
  type BusinessCase,
} from './trial'

export function Difference({ packet }: { packet: TrialData }) {
  const c = packet.comparison
  if (!c.number) return null
  const detail = (label: string, items?: string[]) =>
    items?.length ? '　' + label + ' ' + items.join('、') : ''
  return (
    <div className={'tv-line ' + (c.same ? '' : 'tv-attn')}>
      <span>与第 {c.number} 轮相比</span>
      {c.same ? (
        <b>
          输入和预期一致{detail('已修复', c.fixed)}
          {detail('持续未通过', c.remaining)}
          {detail('回归', c.regressed)}
        </b>
      ) : (
        <b>
          {c.preserved
            ? '保留 ' + c.preserved + ' 笔原输入和预期'
            : c.sameInput
              ? '预期已变'
              : '输入、日期或结构已变'}
          ，不计算修复数。{detail('新增', c.added)}
          {detail('新增关联行', c.lookups)}
          {detail('移除', c.removed)}
          {detail('预期变更', c.edited)}
        </b>
      )}
    </div>
  )
}

export function Rows({ cols, children, cls = '' }: { cols: string[]; children: ReactNode; cls?: string }) {
  return (
    <div className={'tv-scroll ' + cls}>
      <table>
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

function Lineage({
  trial,
  binding: link,
  item,
  back,
}: {
  trial: Trial
  binding: Binding
  item: Observation
  back?: (f: string) => void
}) {
  return (
    <div className="tv-lineage">
      <div className="tv-line">
        <b>字段映射 · 第 {link.address} 行</b>
        <span>
          {link.rule}　{link.key ? '业务主键' : ''}
        </span>
        {back && (
          <button className="link" onClick={() => back(link.field)}>
            返回核实字段
            <ArrowUpRight size={14} />
          </button>
        )}
      </div>
      {link.source.map(([table, j], index) => {
        const s = trial.schema.sources[table]
        const id = table ? item.joins[table - 1] : item.id
        const v = id ? inputValue(trial, table, id, j) : undefined
        return (
          <div className="tv-source-link" key={index}>
            <b>{index ? '备用值' : '来源值'}</b>
            <span>
              {s.table}.{s.fields[j][0]}
            </span>
            <small>
              {id
                ? id + ' · ' + s.name + ' ' + coordinate(id, j)
                : item.actual === '未执行' || item.actual === '排除'
                  ? '未投影'
                  : '未命中'}
            </small>
            <code>{display(v)}</code>
          </div>
        )
      })}
      {link.refs.map((n) => (
        <div className="tv-quote" key={n}>
          <b>P{n}</b>
          <span>{trial.quotes['P' + n]}</span>
        </div>
      ))}
      {link.note && <small>取数说明　{link.note}</small>}
    </div>
  )
}

function Fields({
  packet,
  trial,
  business: c,
  item,
  back,
}: {
  packet: TrialData
  trial?: Trial
  business: BusinessCase
  item?: Observation
  back?: (f: string) => void
}) {
  const [focus, select] = useState(-1)
  const [wrong, only] = useState(!!item?.wrong.length)
  const [q, filter] = useState('')
  const targets = packet.schema.target.fields
  const found = targets
    .map(([key, name], i) => ({ key, name, i }))
    .filter(
      (r) =>
        (!wrong || item?.wrong.includes(r.i)) &&
        [r.key, r.name].join(' ').toLowerCase().includes(q.toLowerCase().trim()),
    )
  return (
    <>
      <div className="tv-flex">
        <input
          className="tv-search"
          placeholder="筛选目标字段"
          aria-label="筛选目标字段"
          value={q}
          onChange={(e) => {
            filter(e.target.value)
            select(-1)
          }}
        />
        {item && !!item.wrong.length && (
          <label className="tv-tick">
            <input
              type="checkbox"
              checked={wrong}
              onChange={(e) => {
                only(e.target.checked)
                select(-1)
              }}
            />
            仅差异 {item.wrong.length}
          </label>
        )}
        <small>
          {found.length} 个字段{trial ? ' · 点击展开来源与原话' : ''}
        </small>
      </div>
      <Rows
        cols={
          trial
            ? ['目标字段', '业务预期', '程序实算', '加工与原话', '核对']
            : ['目标字段', '业务预期', '预期原格']
        }
        cls="tv-fields"
      >
        {found.map(({ key, name, i }) => {
          const link = trial?.result.links[i]
          const mismatch = item?.wrong.includes(i)
          const issue = item?.issues.find((z) => z.field === key)
          return (
            <Pair
              key={key}
              more={
                !!(focus === i && link && trial && item) && (
                  <Lineage trial={trial!} binding={link!} item={item!} back={back} />
                )
              }
            >
              <tr
                onClick={() => select(i === focus ? -1 : i)}
                className={
                  (trial ? 'linkage ' : '') + (focus === i ? 'active' : mismatch || issue ? 'mismatch' : '')
                }
              >
                <td>
                  {trial ? (
                    <button className="tv-field" aria-expanded={focus === i} aria-label={'追溯字段 ' + key}>
                      <ChevronRight size={13} />
                      {name || key}
                    </button>
                  ) : (
                    <b>{name || key}</b>
                  )}
                  <small>{key}</small>
                </td>
                <td>
                  <code>{display(c.values?.[i])}</code>
                </td>
                {item && link ? (
                  <>
                    <td>
                      <code>{display(item.values[i])}</code>
                      {item.fallback.includes(i) && <small>启用备用取值</small>}
                    </td>
                    <td>
                      {link.rule}
                      <small>{points(link.refs)}</small>
                    </td>
                    <td>
                      {mismatch || issue ? (
                        <b className="tv-bad">{mismatch ? '差异' : '异常'}</b>
                      ) : !item.values.length ? (
                        '未产出'
                      ) : !c.values ? (
                        '—'
                      ) : (
                        <span className="tv-good">
                          <Check size={13} />
                          一致
                        </span>
                      )}
                    </td>
                  </>
                ) : (
                  <td>{coordinate(c.id, i)}</td>
                )}
              </tr>
            </Pair>
          )
        })}
        {!found.length && (
          <tr>
            <td colSpan={5}>没有匹配的字段</td>
          </tr>
        )}
      </Rows>
    </>
  )
}

function Pair({ children, more }: { children: ReactNode; more: ReactNode }) {
  return (
    <>
      {children}
      {more && (
        <tr>
          <td className="tv-expanded" colSpan={5}>
            {more}
          </td>
        </tr>
      )}
    </>
  )
}

function Inputs({ packet, id, item }: { packet: TrialData; id: string; item?: Observation }) {
  const [index, select] = useState(0)
  const [other, pick] = useState('')
  const s = packet.schema.sources[index]
  const rows = packet.data.inputs[index]
  const current = index ? item?.joins[index - 1] : id
  const selected = rows.find((r) => r.id === (other || current)) || rows[0]
  return (
    <>
      <div className="tv-flex">
        <select
          aria-label="输入表"
          value={index}
          onChange={(e) => {
            select(Number(e.target.value))
            pick('')
          }}
        >
          {packet.schema.sources.map((v, i) => (
            <option value={i} key={i}>
              {v.name} · {v.table}
            </option>
          ))}
        </select>
        {!!index && selected && (
          <select aria-label="关联记录" value={selected.id} onChange={(e) => pick(e.target.value)}>
            {rows.map((r) => (
              <option value={r.id} key={r.id}>
                {r.id}
                {current === r.id ? ' · 实际命中' : ''}
              </option>
            ))}
          </select>
        )}
      </div>
      {!!index && (
        <small>
          {current
            ? '本条命中 ' + current
            : !item
              ? '关联输入独立编号，执行时按键匹配。'
              : item.actual === '排除' || item.actual === '未执行'
                ? '当前主表行没有投影结果。'
                : '本条未命中。此处可检查关联表全部样例。'}
        </small>
      )}
      {selected ? (
        <Rows cols={['输入字段', '声明类型', '源格', '输入值']} cls="tv-inputs">
          {s.fields.map(([field, name, type], j) => (
            <tr key={field}>
              <td>
                <b>{name}</b>
                <small>{field}</small>
              </td>
              <td>{type || '未登记'}</td>
              <td>{coordinate(selected.id, j)}</td>
              <td>
                <code>{display(selected.values[j])}</code>
              </td>
            </tr>
          ))}
        </Rows>
      ) : (
        <div className="tv-empty">此关联表未提供记录</div>
      )}
    </>
  )
}

export function Checks({
  packet,
  trial,
  back,
}: {
  packet: TrialData
  trial?: Trial
  back?: (f: string) => void
}) {
  const { data } = packet
  const [idx, select] = useState(Math.max(0, trial?.result.items.findIndex((r) => !!r.issue) ?? 0))
  const [tab, view] = useState(0)
  const c = data.cases[idx]
  const item = trial?.result.items[idx]
  const details = Boolean(c.values || item?.values.length)
  return (
    <div className="tv-split">
      <nav aria-label="逐条验算" className="tv-cases">
        <div>
          <b>业务样例</b>
          <span>{data.cases.length} 条</span>
        </div>
        {data.cases.map((sample, i) => {
          const r = trial?.result.items[i]
          return (
            <button
              key={i}
              aria-label={'查看样例 ' + sample.id}
              aria-pressed={idx === i}
              onClick={() => {
                select(i)
                view(0)
              }}
            >
              <span>
                {r ? (
                  r.issue ? (
                    <CircleAlert size={15} className="tv-bad" />
                  ) : (
                    <CheckCircle2 size={15} className="tv-good" />
                  )
                ) : (
                  <Table2 size={15} />
                )}
                <b>{sample.id}</b>
                <em>{sample.focus}</em>
                <span>{sample.expect}</span>
              </span>
              <small>{sample.note}</small>
            </button>
          )
        })}
      </nav>
      <div className="tv-check" key={idx}>
        <div className="tv-subject">
          <b>
            {c.id}　{c.note}
          </b>
          <div className="tv-line">
            <span>
              应{c.expect}
              {c.reason ? ' · ' + c.field + ' / ' + c.reason : ''}
            </span>
            {item && (
              <span className={item.issue ? 'tv-bad' : 'tv-good'}>
                实算{item.actual}　{item.issue || '符合预期'}
              </span>
            )}
          </div>
          {item?.issues.map((v, i) => (
            <small key={i}>
              {v.field} · {v.reason}
            </small>
          ))}
        </div>
        <div className="tv-tabs">
          {details && (
            <button aria-pressed={!tab} onClick={() => view(0)}>
              <FileSearch size={15} />
              {trial ? '逐格核对' : '业务预期'}
            </button>
          )}
          <button aria-pressed={!!tab || !details} onClick={() => view(1)}>
            <Table2 size={15} />
            源表输入
          </button>
        </div>
        {tab || !details ? (
          <Inputs packet={packet} id={c.id} item={item} />
        ) : (
          <Fields {...{ packet, trial, item, back }} business={c} />
        )}
        {trial && (
          <small className="tv-expression">
            筛选条件　{trial.result.filter || '无条件筛选'}　·　{data.date}
          </small>
        )}
      </div>
    </div>
  )
}
