import { useState } from 'react'
import { ArrowRight, Check, Database, KeyRound, Search, Sparkles } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { askInterview, inText } from './interview'
import {
  payload,
  recommended,
  required,
  type Option,
  type Target,
  type Pick,
  type Match,
  type Suggestion,
  type Column,
} from './sourceDesign'

type Props = {
  project: string
  row: Target
  match: Match
  selected?: Pick
  close: () => void
  save: (option?: Pick) => void
  model: boolean
}

function Constraints({ column }: { column: Column }) {
  return (
    <div className="sd-flags">
      {column.key === 'Y' && <span>主键</span>}
      <span>{column.nullable === 'N' ? '非空' : column.nullable === 'Y' ? '可空' : '空值待核'}</span>
      <span>字典第 {column.line} 行</span>
      {column.change === '高' && <span className="risk">高影响变更</span>}
    </div>
  )
}
export function SourceChoice({ project, row, match, selected, close, save, model }: Props) {
  const initial = selected?.review || recommended(row)
  const [option, choose] = useState(initial)
  const [direct, assign] = useState(selected?.direct || false)
  const [q, search] = useState('')
  const [all, every] = useState(!row.ranked.length)
  const [limit, more] = useState(80)
  const [asking, ask] = useState(false)
  const [checking, test] = useState(false)
  const [ai, advise] = useState<Suggestion>()
  const [error, fail] = useState('')
  const pool = new Map(match.columns.map((c) => [c.field, c]))
  const active = option && pool.get(option.field)
  const choices = all ? match.columns : row.ranked.map((x) => pool.get(x.field)!)
  const shown = choices.filter((c) => inText(q, c.field, c.name, c.type, c.domain))
  const scope = { ...payload(match), target: row.id }
  function select(o: Option) {
    choose(o)
    assign(false)
    fail('')
  }
  async function inspect(c: Column) {
    const known = row.ranked.find((x) => x.field === c.field)
    if (known) return select(known)
    test(true)
    fail('')
    try {
      select(await askInterview<Option>(project, 'sourceCheck', { ...scope, field: c.field }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      test(false)
    }
  }
  async function consult() {
    ask(true)
    fail('')
    try {
      advise(await askInterview<Suggestion>(project, 'sourceAdvice', { ...scope, localLabels: true }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      ask(false)
    }
  }
  const allow = option && active && !option.block
  return (
    <Overlay
      size="wide sd-choose"
      title="核对字段来源"
      onClose={close}
      footer={
        <>
          {selected && (
            <button className="link sd-left" onClick={() => save()}>
              取消此行选择
            </button>
          )}
          <button className="secondary" onClick={close}>
            返回
          </button>
          <button
            className="primary"
            disabled={!allow || checking}
            onClick={() => {
              if (option && allow) save({ id: row.id, field: option.field, review: option, direct })
            }}
          >
            <Check size={15} />
            采用此字段
          </button>
        </>
      }
    >
      <div className="sd-scope">
        <div>
          <strong>{row.name || '未命名目标'}</strong>
          <code>
            {row.field} · {row.type || '类型待确认'}
          </code>
        </div>
        <div className="sd-flags">
          {row.key === 'Y' && (
            <span>
              <KeyRound size={12} />
              主键
            </span>
          )}
          <span>{required(row) ? '必填' : row.required === 'C' ? '条件必填' : '非必填'}</span>
          {row.rule && <span>已有加工 · {row.rule}</span>}
        </div>
      </div>
      {row.domain && <small className="sd-domain">目标值域　{row.domain}</small>}
      <div className="sd-workspace">
        <div className="sd-search-col">
          <div className="sd-seg">
            <button
              className={!all ? 'on' : ''}
              onClick={() => {
                every(false)
                search('')
              }}
            >
              候选 {row.ranked.length}
            </button>
            <button
              className={all ? 'on' : ''}
              onClick={() => {
                every(true)
                search('')
              }}
            >
              全部源字段 {match.columns.length}
            </button>
          </div>
          <label className="sd-search">
            <Search size={15} />
            <input
              value={q}
              onChange={(e) => {
                search(e.target.value)
                more(80)
              }}
              placeholder="查找字段、类型或值域"
            />
          </label>
          <div className="sd-choice-list">
            {shown.slice(0, limit).map((c) => {
              const current = c.field === active?.field
              const ev = row.ranked.find((x) => x.field === c.field)
              return (
                <button
                  key={c.field}
                  className={current ? 'selected' : ''}
                  disabled={checking}
                  onClick={() => void inspect(c)}
                >
                  <div>
                    <strong>{c.name || c.field}</strong>
                    <code>
                      {c.field} · {c.type || '类型待核'}
                    </code>
                  </div>
                  {current ? <Check size={16} /> : ev && <small>{ev.block ? '不可用' : ev.reason}</small>}
                </button>
              )
            })}
            {!shown.length && <p>无匹配字段</p>}
            {shown.length > limit && (
              <button className="link" onClick={() => more(limit + 80)}>
                继续加载
              </button>
            )}
          </div>
        </div>
        <div className="sd-review">
          <div className="sd-system">
            <Database size={14} />
            {match.source.system} V{match.source.version} · {match.table}
          </div>
          {checking ? (
            <Spinner />
          ) : active && option ? (
            <div className="sd-evidence">
              <h3>{active.name || '未登记中文名'}</h3>
              <code>
                {active.field} · {active.type || '类型待核'}
              </code>
              <Constraints column={active} />
              {active.domain && <small className="sd-domain">源值域　{active.domain}</small>}
              <div className="sd-flags">
                <span className="ok">{option.reason}</span>
                {option.alerts.map((a) => (
                  <span className="risk" key={a}>
                    {a}
                  </span>
                ))}
              </div>
              {option.block ? (
                <div className="bw-error">{option.block}</div>
              ) : row.rule ? (
                <p>保留加工逻辑「{row.rule}」。</p>
              ) : option.direct ? (
                <label className="sd-check">
                  <input type="checkbox" checked={direct} onChange={(e) => assign(e.target.checked)} />
                  已核实语义与单位，同时补为直取
                </label>
              ) : (
                <p>只补来源，不自动写入加工逻辑。</p>
              )}
            </div>
          ) : (
            <p>先比对业务含义、单位和主键，再选取来源。可切换到全部源字段查找。</p>
          )}
          <div className="sd-ai">
            <button className="secondary" disabled={asking || !model} onClick={() => void consult()}>
              {asking ? <Spinner /> : <Sparkles size={14} />}本机 AI 比选
            </button>
            {ai ? (
              <div>
                <p>
                  {ai.mode} · 比选 {ai.count} 列。{ai.note}
                </p>
                {ai.option ? (
                  <button className="link" onClick={() => select(ai.option!)}>
                    核对 {ai.option.field}
                    <ArrowRight size={14} />
                  </button>
                ) : (
                  <small>未获得明确建议</small>
                )}
              </div>
            ) : (
              <small>
                {model
                  ? '点击后只向服务端本机模型提供此目标和最多 24 个源字段的中英文名与类型。'
                  : '本地模型未就绪，仍可根据字典逐项核对。'}
              </small>
            )}
          </div>
        </div>
      </div>
      {error && (
        <div role="alert" className="bw-error">
          {error}
        </div>
      )}
    </Overlay>
  )
}
