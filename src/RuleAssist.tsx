import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, CirclePause, ScanText, Sparkles, ListTree } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { bound } from './rule-order'
import { checks, type CheckRule } from './quality'
import {
  here,
  type Call,
  type Clause,
  type Decision,
  type Propose,
  type Reading,
  type Work,
} from './rulebook'
import './rule-assist.css'

type Props = {
  work: Work
  call: Call
  enabled?: boolean
  answers: Record<string, Propose>
  record: (id: string, v: Propose) => void
  close: () => void
  inspect: (index: number) => void
}

const hand = (c: Clause) => c.dismissed || !c.hints.rules.length
const explain = (op: string) => checks[op]?.[0] || op
const summary = (r: CheckRule) =>
  r.field +
  ' · ' +
  explain(r.check) +
  (r.arg ? ' ' + r.arg : '') +
  ' · ' +
  r.level +
  ' · ' +
  (r.skipBlank ? '跳过空值' : '含空值')
const identity = (r: CheckRule) => JSON.stringify([r.field, r.check, r.arg, r.skipBlank, r.level])
function assess(c: Clause, d: Decision, v?: Propose) {
  const original = c.hints.rules
  const planned = d.mode === '执行' ? d.rules : []
  const added = planned.filter((r) => !original.some((k) => identity(k) === identity(r)))
  const removed = original.filter((r) => !planned.some((k) => identity(k) === identity(r)))
  const changed = !!(added.length || removed.length)
  const manual = d.mode !== '执行' || hand(c)
  const conflict = !!(v?.field && !v.match)
  const noAnswer = !!v && !v.field
  const multi = original.length > 1
  const partial = !!(v?.match && v.others?.length)
  const issues = original.some((r) => r.skipBlank) || c.hints.alerts.length > 0 || multi || !planned.length
  const score =
    (manual ? 48 : 0) +
    (changed ? 36 : 0) +
    (conflict ? 32 : 0) +
    (partial ? 14 : 0) +
    (noAnswer ? 9 : 0) +
    (issues ? 5 : 0) +
    (d.ack ? 0 : 3)
  const tags = [
    manual && '人工判断',
    changed && '口径改动',
    conflict && '比选分歧',
    noAnswer && '未判明',
    partial && '仅比中一项',
    multi && '多项义务',
  ].filter((s): s is string => !!s)
  return { manual, conflict, changed, noAnswer, score, tags, partial }
}

function guidance(c: Clause, d: Decision) {
  if (d.mode === '不适用' || c.dismissed) return '保留不适用的机构、报表或生效期依据，回查原文及适用范围。'
  if (d.mode === '人工核验') return '记录人工核实方法、责任人和凭据位置，单独跟踪结论。'
  if (d.mode === '待核实' || !d.rules.length)
    return c.hints.alerts[0] || '核对前后文与接口字段，补充依据后再确定检查方式。'
  if (d.rules.some((r) => r.check === 'blank_when'))
    return '核实禁填条件和例外码。用空串、空格、0、缺少触发值和例外记录验证不同结果。'
  if (d.rules.some((r) => r.check === 'blank'))
    return '核对原文是否明确要求留空。检查接口空值表示，区分空串、空格、0 和占位文本。'
  if (d.rules.some((r) => r.check === 'required_when' || r.check === 'required_if'))
    return '核实每个触发码和例外依据，补充应触发、不触发和缺少触发值的样例。'
  if (c.hints.rules.length > 1) return '本段包含多项义务，逐项检查目标字段、空值处理与边界。'
  if (d.rules.some((r) => r.check === 'enum' || r.check === 'is'))
    return '区分单个固定值和多个合法代码，核对前导零、大小写和空白处理。'
  if (d.rules.some((r) => r.check === 'unique_with' || r.check === 'unique'))
    return '明确业务键与检查粒度，验证重复值、空值及跨机构同号。'
  if (d.rules.some((r) => ['date', 'date8', 'not_after'].includes(r.check)))
    return '核对日期分隔符、起止方向与同日边界，关注无效日期。'
  if (d.rules.some((r) => bound(r.check))) return '确认币种、单位、比较方向、相等是否合规，并核对两侧空值。'
  if (d.rules.some((r) => ['decimal', 'nonnegative', 'money', 'sum', 'range'].includes(r.check)))
    return '核实单位、精度、舍入和允许区间，补充临界值及越界样例。'
  return c.hints.alerts[0] || '对齐业务含义、检查对象和空值处理，保留复核依据。'
}

export function Pick({ v }: { v: Propose }) {
  if (v.reason) return <>{v.reason}</>
  if (!v.field) return <>没有选到有效组合，待人工核实</>
  return (
    <>
      {v.field} · {explain(v.check)}　
      {v.match ? (v.others?.length ? '仅比中一项' : '与初选一致') : '与初选有分歧'}
      {!!v.others?.length && v.match && (
        <>。还需核对 {v.others.map((x) => x.field + ' · ' + explain(x.check)).join('、')}</>
      )}
    </>
  )
}

function Sentence({ value: item }: { value: Reading }) {
  return (
    <div className="ra-parts">
      {item.clauses.map((x) => (
        <div key={x.role} data-kind={x.role}>
          <b>{x.role}</b>
          <span>{x.text}</span>
        </div>
      ))}
      {item.options.length ? (
        <small>
          {item.facts.length > 0 && item.facts.join('，') + '　·　'}复核选项　
          {item.options.map(explain).join(' / ')}
        </small>
      ) : (
        <small>仅拆分原句。未生成可执行建议，请核对例外、适用范围和前后条款。</small>
      )}
    </div>
  )
}

export function RuleAssist({ work, call, enabled, answers, record, close, inspect }: Props) {
  const a = work.analysis
  const [active, set] = useState('全部')
  const [running, start] = useState(false)
  const [notice, tell] = useState('')
  const [ref, reviewing] = useState('')
  const [error, fail] = useState('')
  const generation = useRef(0)
  const [pieces, keep] = useState<Record<string, Reading>>()
  const [expanded, expand] = useState(false)
  const [loading, wait] = useState(false)
  async function breakdown() {
    if (loading) return
    if (expanded) {
      expand(false)
      if (active === '触发和例外') set('全部')
      return
    }
    fail('')
    wait(true)
    try {
      if (!pieces) {
        const res = await call<{ items: Record<string, Reading> }>('readings', {
          input: a.source,
          stamp: a.stamp,
        })
        keep(res.items)
      }
      expand(true)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  useEffect(
    () => () => {
      generation.current++
    },
    [],
  )
  const items = a.items
    .map((c, i) => {
      const d = work.plan.items[i],
        v = answers[c.id]
      return { i, c, d, v, ...assess(c, d, v) }
    })
    .sort((l, r) => r.score - l.score || l.i - r.i)
  const candidates = items.filter((r) => !hand(r.c))
  const remaining = candidates.filter((r) => !r.v)
  const total = candidates.length
  const done = total - remaining.length
  const disagree = items.filter((r) => r.conflict).length
  const partial = items.filter((r) => r.partial)
  const match = items.filter((r) => r.v?.match && !r.partial).length
  const direct = items.filter((r) => r.v?.method === 'text').length
  const asked = items.filter((r) => r.v?.method === 'model').length
  const tabs = [
    ['全部', items],
    ['人工判断', items.filter((r) => r.manual)],
    ['口径改动', items.filter((r) => r.changed)],
    ...(expanded
      ? [['触发和例外', items.filter((r) => (pieces?.[r.c.id]?.clauses.length || 0) > 1)] as const]
      : []),
    ...(partial.length ? [['仅比中一项', partial] as const] : []),
    ['比选分歧', items.filter((r) => r.conflict)],
    ['未判明', items.filter((r) => r.noAnswer)],
    ['未确认', items.filter((r) => !r.d.ack)],
  ] as const
  const visible = tabs.find(([name]) => name === active)?.[1] || items
  function exit() {
    generation.current++
    close()
  }
  async function run() {
    if (running) return
    const round = ++generation.current
    start(true)
    fail('')
    tell('')
    try {
      for (const { c } of remaining) {
        if (round !== generation.current) return
        reviewing(c.id)
        const v = await call<Propose>('advise', { input: a.source, stamp: a.stamp, ref: c.id })
        if (round !== generation.current) return
        record(c.id, v)
      }
      tell('比选完成。先核对分歧、部分匹配和未判明的条款，再查改动与遗漏。')
    } catch (e) {
      if (round === generation.current) fail((e as Error).message + '。本轮已暂停，保留已完成的比选。')
    } finally {
      if (round === generation.current) {
        start(false)
        reviewing('')
      }
    }
  }
  return (
    <Overlay
      size="ra-window"
      title="条款审校"
      onClose={exit}
      footer={
        <>
          <small className="ra-note">
            比选仅核对初选字段和检查类型，意见在本次编制页保留，切换步骤后清除。不会改写规则或代为确认。
          </small>
          <button type="button" className="secondary" onClick={exit}>
            返回编制
          </button>
        </>
      }
    >
      <div className="ra-body">
        <header>
          <div className="ra-title">
            <div>
              <b>
                <ScanText size={17} />
                原文与草稿核对
              </b>
              <p>
                {items.length} 段原文　{candidates.length} 段有候选　{items.length - total} 段无候选或不适用
              </p>
            </div>
            <div className="ra-actions">
              <button
                type="button"
                className="secondary"
                disabled={loading || running}
                aria-pressed={expanded}
                onClick={breakdown}
              >
                {loading ? <Spinner /> : <ListTree size={15} />}
                {expanded ? '收起拆解' : '拆解原文'}
              </button>
              {enabled &&
                !!total &&
                (running ? (
                  <button
                    className="secondary"
                    onClick={() => {
                      generation.current++
                      start(false)
                      reviewing('')
                      tell('已暂停。当前请求可能仍在完成，结果将忽略。')
                    }}
                  >
                    <CirclePause size={15} />
                    暂停比选
                  </button>
                ) : (
                  <button className="primary" disabled={!remaining.length || loading} onClick={run}>
                    <Sparkles size={15} />
                    {!remaining.length
                      ? '已完成比选'
                      : (done ? '继续本机比选 ' : '开始本机比选 ') + remaining.length + ' 条'}
                  </button>
                ))}
            </div>
          </div>
          {enabled && !!total ? (
            <p>
              原文能限定到一个组合时直接核对。其余可比选条款才向沙箱本机模型提供本段、拆句、相关字段与含义。仅处理获准材料。
            </p>
          ) : (
            <p>{!enabled ? '本机模型未就绪。' : ''}可直接核对初选、人工改动和待核实条款。</p>
          )}
          {enabled && !!total && (
            <div className="ra-progress">
              {running && <Spinner />}
              <span>
                {running ? '正在比选 ' + ref : '已处理'}　{done} / {total}
              </span>
              <progress max={total} value={done} />
              <span>
                一致 {match}　部分 {partial.length}　分歧 {disagree}　未判明{' '}
                {done - match - disagree - partial.length}
              </span>
            </div>
          )}
          {!!done && (
            <p className="ra-count">
              原文限定 {direct}　·　本机比选 {asked}　·　候选中跳过 {done - direct - asked}
            </p>
          )}
          {expanded && (
            <p className="ra-count">已按原文拆解，方括号标注物理列名。保留原句供核对。拆解不调用模型。</p>
          )}
          {notice && <p role="status">{notice}</p>}
          {error && <p role="alert">{error}</p>}
        </header>
        <nav aria-label="筛选条款审校结果">
          {tabs.map(([name, rows]) => (
            <button type="button" key={name} aria-pressed={active === name} onClick={() => set(name)}>
              {name} {rows.length}
            </button>
          ))}
        </nav>
        <div className="ra-list">
          {!visible.length && <p>当前筛选下暂无条款。</p>}
          {visible.map(({ c, d, v, i, tags, changed, conflict }) => (
            <article key={c.id}>
              <div className="ra-row">
                <b>{here(c)}</b>
                {tags.map((flag) => (
                  <span key={flag}>{flag}</span>
                ))}
                <small>{d.ack ? '已确认' : '未确认'}</small>
                <button
                  type="button"
                  className="link"
                  onClick={() => {
                    generation.current++
                    inspect(i)
                  }}
                  aria-label={'查看原文 ' + c.id}
                >
                  查看原文
                  <ArrowUpRight size={14} />
                </button>
              </div>
              <h3>{c.text}</h3>
              {expanded && pieces?.[c.id] && <Sentence value={pieces[c.id]} />}
              {!!c.hints.rules.length && <p>初选　{c.hints.rules.map(summary).join('　/　')}</p>}
              {(changed || d.mode !== '执行') && (
                <p>
                  当前　{d.mode !== '执行' ? d.mode : d.rules.map(summary).join('　/　') || '尚未添加规则'}
                </p>
              )}
              {v && (
                <p className={conflict || !!(v.others?.length && v.match) ? 'risk' : 'answer'}>
                  {v.model}　<Pick v={v} />
                  {v.field && changed && '。仅比选初选字段与类别，未验证草稿改动'}
                </p>
              )}
              <div className="ra-tip">{guidance(c, d)}</div>
            </article>
          ))}
        </div>
      </div>
    </Overlay>
  )
}
