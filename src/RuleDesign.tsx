import { compound } from './trigger-fields'
import { reference, bound } from './rule-order'
import { TriggerEditor, wording } from './TriggerEditor'
import { PopulationScope } from './PopulationScope'
import { useState, useRef, useEffect } from 'react'
import {
  ArrowDown,
  Check,
  CheckCircle2,
  CircleDashed,
  FileText,
  ListChecks,
  Plus,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { Pick, RuleAssist } from './RuleAssist'
import { Overlay } from './common'
import { checks, canSkip, type CheckRule } from './quality'
import {
  label,
  dependencies,
  here,
  tally,
  same,
  needs,
  type Analysis,
  type Clause,
  type Decision,
  type Draft,
  type RuleConflict,
  type Work,
  type Call,
  type Propose,
  type Act,
} from './rulebook'

type Update = (p: Partial<Draft>) => void
function RuleForm({
  rule: r,
  fields,
  replace,
  remove,
}: {
  rule: CheckRule
  fields: Analysis['target']['fields']
  replace: (r: CheckRule) => void
  remove: () => void
}) {
  const update = (diff: Partial<CheckRule>) => replace({ ...r, ...diff })
  const [, hint, help] = checks[r.check] || ['', '参数', '请重新选择检查类型']
  const single = reference(r.check)
  const options = fields.map((f) => (
    <option key={f.field} value={f.field}>
      {label(f)}
    </option>
  ))
  return (
    <div className="rb-form">
      <header className="mt-subhead">
        <strong className="mt-code">{r.id}</strong>
        <button className="link" onClick={remove}>
          <Trash2 size={14} />
          移除
        </button>
      </header>
      <div className="rb-triplet">
        <label>
          检查字段
          <select value={r.field} onChange={(e) => update({ field: e.target.value })}>
            {options}
          </select>
        </label>
        <label>
          检查类型
          <select
            value={r.check}
            onChange={(e) => update({ check: e.target.value, arg: '', skipBlank: canSkip(e.target.value) })}
          >
            {Object.entries(checks).map(([v, [name]]) => (
              <option key={v} value={v}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          级别
          <select value={r.level} onChange={(e) => update({ level: e.target.value })}>
            <option>阻断</option>
            <option>提示</option>
          </select>
        </label>
      </div>
      {hint && (
        <label>
          参数
          {single ? (
            <select value={r.arg} onChange={(e) => update({ arg: e.target.value })}>
              <option value="">选择参照列</option>
              {bound(r.check)
                ? fields.map((f) => (
                    <option key={f.field} value={f.field} disabled={f.field === r.field}>
                      {label(f)} · {f.type || '类型待核'}
                    </option>
                  ))
                : options}
            </select>
          ) : (
            <input
              className="mt-code"
              value={r.arg}
              maxLength={256}
              placeholder={'例如 ' + hint}
              onChange={(e) => update({ arg: e.target.value })}
            />
          )}
        </label>
      )}
      {compound(r.check) && (
        <div className="te-design">
          <TriggerEditor
            prohibited={r.check === 'blank_when'}
            target={r.field}
            headers={fields.map((f) => f.field)}
            names={Object.fromEntries(fields.map((f) => [f.field, f.name]))}
            value={r.arg}
            change={(arg) => update({ arg })}
          />
          {r.arg && (
            <p>
              {wording(
                r.field,
                r.arg,
                Object.fromEntries(fields.map((f) => [f.field, f.name])),
                r.check === 'blank_when',
              )}
            </p>
          )}
        </div>
      )}
      <div className="mt-subhead">
        <small>{help}</small>
        {canSkip(r.check) && (
          <label className="mt-check">
            <input
              type="checkbox"
              checked={r.skipBlank}
              onChange={(e) => update({ skipBlank: e.target.checked })}
            />
            跳过空值
          </label>
        )}
      </div>
      <label>
        检查说明
        <input value={r.message} maxLength={200} onChange={(e) => update({ message: e.target.value })} />
      </label>
    </div>
  )
}
function Bulk({
  work: w,
  close,
  edit,
  answers,
}: {
  work: Work
  close: () => void
  edit: Update
  answers: Record<string, Propose>
}) {
  const entries = w.plan.items.flatMap((d, i) =>
    d.mode === '执行' && !d.ack && same(d, w.analysis.items[i]) && !d.reason
      ? [{ ...d, c: w.analysis.items[i] }]
      : [],
  )
  const [ids, choose] = useState<string[]>([])
  const [reason, note] = useState('')
  return (
    <Overlay
      size="wide"
      title="核对原文与候选规则"
      onClose={close}
      footer={
        <>
          <button className="secondary" onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={!ids.length || !reason.trim()}
            onClick={() => {
              edit({
                items: w.plan.items.map((d) => (ids.includes(d.ref) ? { ...d, reason, ack: true } : d)),
              })
              close()
            }}
          >
            确认所选 {ids.length} 条
          </button>
        </>
      }
    >
      <div className="mt-work rb-desk rb-bulk">
        <p>仅列出未修改、未填写依据的候选项。逐项勾选口径一致的条款，例外情况请回到编制页单独处理。</p>
        <div className="mt-scroll">
          <table className="mt-table">
            <thead>
              <tr>
                {['核对', '条款', '条件', '需确认'].map((v) => (
                  <th key={v}>{v}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {entries.map((d) => (
                <tr key={d.ref}>
                  <td>
                    <input
                      aria-label={'确认 ' + d.ref}
                      type="checkbox"
                      checked={ids.includes(d.ref)}
                      onChange={(e) =>
                        choose(e.target.checked ? [...ids, d.ref] : ids.filter((v) => v !== d.ref))
                      }
                    />
                  </td>
                  <td>
                    <small>{here(d.c)}</small>
                    {d.c.text}
                  </td>
                  <td>
                    {d.rules.map((r) => (
                      <div key={r.id}>
                        <b>{r.field}</b> {checks[r.check][0]} {r.arg} · {r.level} ·{' '}
                        {r.skipBlank ? '跳过空值' : '含空值'}
                      </div>
                    ))}
                  </td>
                  <td>
                    {d.c.hints.alerts.join('。') || '核实字段和业务含义'}
                    {answers[d.ref] && (
                      <div
                        className={answers[d.ref].match && !answers[d.ref].others?.length ? '' : 'rb-flag'}
                      >
                        <Pick v={answers[d.ref]} />
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <label>
          共同核对依据
          <input
            maxLength={480}
            value={reason}
            onChange={(e) => note(e.target.value)}
            placeholder="记录字段口径、空值策略和例外核对结果"
          />
        </label>
      </div>
    </Overlay>
  )
}
export function Scope({ project, work: w, edit }: { project: string; work: Work; edit: Update }) {
  const { plan: p, analysis: a } = w,
    fields = a.target.fields
  const [find, q] = useState('')
  const keys = fields.filter((f) => label(f).toLowerCase().includes(find.toLowerCase()))
  return (
    <div className="mt-card rb-scope">
      <div className="rb-triplet">
        <label>
          规则集名称
          <input maxLength={78} value={p.title} onChange={(e) => edit({ title: e.target.value })} />
        </label>
        <label>
          适用起始日
          <input type="date" value={p.start} onChange={(e) => edit({ start: e.target.value })} />
        </label>
        <label>
          结束日 · 可选
          <input type="date" value={p.end} onChange={(e) => edit({ end: e.target.value })} />
        </label>
      </div>
      <label>
        适用数据范围
        <input
          maxLength={240}
          placeholder="明确机构、表名、报送时点与数据筛选条件。运行前按范围准备数据。"
          value={p.scope}
          onChange={(e) => edit({ scope: e.target.value })}
        />
      </label>
      <PopulationScope
        project={project}
        fields={fields}
        value={p.population}
        fromBook
        update={(population) => edit({ population })}
      />
      <p className="qa-note">尚未绑定制度规则包。当前规则集使用通用字段规则。演练通过不能写入正式验收结论。</p>
      <details>
        <summary>
          <span>复测业务键 · {p.keys.length}/8</span> {p.keys.join(' + ') || '未配置，无法逐笔核实修复情况'}
        </summary>
        <div className="mt-search">
          <Search size={14} />
          <input
            value={find}
            onChange={(e) => q(e.target.value)}
            aria-label="查找业务键"
            placeholder="按物理字段和业务含义查找"
          />
        </div>
        <div className="rb-fields">
          {keys.map((f) => (
            <label className="mt-check" key={f.field}>
              <input
                type="checkbox"
                checked={p.keys.includes(f.field)}
                disabled={!p.keys.includes(f.field) && p.keys.length >= 8}
                onChange={(e) =>
                  edit({
                    keys: e.target.checked ? [...p.keys, f.field] : p.keys.filter((k) => k !== f.field),
                  })
                }
              />
              {label(f)} <small>{f.type}</small>
            </label>
          ))}
        </div>
      </details>
    </div>
  )
}
function Citation({ c, a, ask, advice }: { c: Clause; a: Analysis; ask?: () => void; advice?: Propose }) {
  return (
    <div className="rb-quote">
      <div className="mt-subhead">
        <strong>
          <FileText size={14} />
          {here(c)}
        </strong>
        {ask && (
          <button
            className="link"
            title="仅将已获准条文和定位到的至多 20 个字段交给本机模型，不改动规则"
            onClick={ask}
          >
            <Sparkles size={14} />
            模型比选
          </button>
        )}
      </div>
      <p>{c.text}</p>
      {!!c.hints.related.length && (
        <div className="mt-opts">
          {c.hints.related.map((key) => {
            const f = a.target.fields.find((x) => x.field === key)!
            return (
              <span key={key} title={label(f) + ' · ' + f.type}>
                {label(f)}
              </span>
            )
          })}
        </div>
      )}
      {c.hints.alerts.map((t) => (
        <div className="rb-flag" key={t}>
          {t}
        </div>
      ))}
      {advice && (
        <div className="mt-ai-hint">
          <strong>{advice.model}</strong>　
          <Pick v={advice} />
          。比选针对原文初选中的一项，未核实草稿改动、参数和适用性。
        </div>
      )}
    </div>
  )
}
export function Design({
  project,
  work: w,
  conflict,
  edit,
  model,
  call,
  act,
  selected,
  select,
}: {
  project: string
  work: Work
  conflict?: RuleConflict
  edit: Update
  model?: boolean
  call: Call
  act: Act
  selected: number
  select: (n: number) => void
}) {
  const { analysis: a, plan: p } = w
  const [view, show] = useState('全部'),
    [q, search] = useState(''),
    [bulk, group] = useState(false),
    [audit, auditing] = useState(false),
    [answers, receive] = useState<Record<string, Propose>>({})
  const list = useRef<HTMLDivElement>(null)
  const idx = selected,
    c = a.items[idx],
    d = p.items[idx]
  const { approved, total, manual, rules, missing } = tally(w)
  useEffect(() => {
    const b = list.current?.querySelector('.current') as HTMLElement | undefined
    const holder = list.current
    if (
      b &&
      holder &&
      (b.offsetTop < holder.scrollTop ||
        b.offsetTop + b.clientHeight > holder.scrollTop + holder.clientHeight)
    )
      holder.scrollTop = b.offsetTop - holder.clientHeight / 3
  }, [idx])
  function change(patch: Partial<Decision>) {
    const next = { ...d, ack: false, ...patch },
      tests = { ...p.tests }
    for (const r of d.rules) {
      const t = next.mode === '执行' && next.rules.find((other) => other.id === r.id)
      if (
        t &&
        t.field === r.field &&
        t.check === r.check &&
        JSON.stringify(dependencies(t).sort()) === JSON.stringify(dependencies(r).sort())
      )
        continue
      if (
        tests[r.id]?.length &&
        !window.confirm(
          '检查对象、类型或所需列变更。继续将移除本草稿中该规则关联的自定义用例，请保留依据后重新造数。',
        )
      )
        return
      delete tests[r.id]
    }
    edit({ items: p.items.map((v, i) => (i === idx ? next : v)), tests })
  }
  function create() {
    let n = 1
    while (d.rules.some((r) => r.id === d.ref + '-M' + n)) n++
    const newRule: CheckRule = {
      id: d.ref + '-M' + n,
      field: c.hints.related[0] || a.target.fields[0].field,
      check: 'required',
      arg: '',
      skipBlank: false,
      message: c.text.slice(0, 180),
      level: '阻断',
    }
    change({ mode: '执行', rules: [...d.rules, newRule] })
  }
  const eligible =
    d.mode !== '待核实' &&
    (d.mode !== '执行' ||
      (d.rules.length > 0 &&
        d.rules.every((r) => r.message.trim() && (!checks[r.check]?.[1] || r.arg.trim())))) &&
    (!needs(d, c) || !!d.reason.trim())
  function move() {
    const next = p.items.findIndex((v, i) => !v.ack && i > idx)
    const other = p.items.findIndex((v, i) => !v.ack && i < idx)
    const n = next < 0 ? other : next
    if (n >= 0) {
      show('全部')
      search('')
      select(n)
    }
  }
  const visible = a.items
    .map((cl, i) => ({ cl, i, it: p.items[i] }))
    .filter(
      ({ cl, it }) =>
        (view === '全部' || (view === '未确认' ? !it.ack : it.mode === view)) &&
        [cl.id, cl.text, ...cl.hints.related, ...it.rules.map((r) => r.id + ' ' + r.field)]
          .join(' ')
          .toLowerCase()
          .includes(q.trim().toLowerCase()),
    )
  return (
    <>
      <div className="mt-card rb-module">
        <header className="mt-review-head mt-subhead">
          <h2>
            <ListChecks size={17} />
            逐条编制{' '}
            <small>
              {approved}/{total} 已确认
            </small>
          </h2>
          <div className="mt-opts">
            <small>
              执行 {rules.length} 项　人工 {manual} 条　待核实 {missing} 条
            </small>
            <button className="secondary" onClick={() => auditing(true)}>
              <Sparkles size={15} />
              条款审校
            </button>
            <button
              className="secondary"
              disabled={
                !p.items.some((v, i) => v.mode === '执行' && !v.ack && same(v, a.items[i]) && !v.reason)
              }
              onClick={() => group(true)}
            >
              集中核对候选
            </button>
          </div>
        </header>
        {conflict && (
          <section className="rb-conflict" role="alert">
            <h3>
              {conflict.target} · 禁填与{conflict.cause}冲突
            </h3>
            <p>条件有交集　{conflict.scope}</p>
            <div>
              {conflict.rules.map((rid) => {
                const i = p.items.findIndex((v) => v.mode === '执行' && v.rules.some((r) => r.id === rid))
                if (i < 0) return null
                const item = a.items[i],
                  r = p.items[i].rules.find((r) => r.id === rid)!
                return (
                  <button
                    key={rid}
                    type="button"
                    onClick={() => {
                      show('全部')
                      search('')
                      select(i)
                    }}
                    aria-label={'核对 ' + item.id + ' 的 ' + rid}
                    aria-current={idx === i ? 'true' : undefined}
                  >
                    <b>
                      {item.id}　{checks[r.check]?.[0] || r.check}　{rid}
                    </b>
                    <span>{item.text}</span>
                    <code>
                      当前规则　{r.arg || '全部记录'}　{r.skipBlank ? '跳过空值' : '检查空值'}
                    </code>
                  </button>
                )
              })}
            </div>
            <p>点选条款核对原文、码表、例外和空值策略。修改后请重新运行正反例。</p>
          </section>
        )}
        <div className="rb-layout">
          <div className="mt-targets">
            <div className="mt-target-controls">
              <label className="mt-search">
                <Search size={14} />
                <input
                  type="search"
                  aria-label="检索条款"
                  value={q}
                  placeholder="条文或字段"
                  onChange={(e) => search(e.target.value)}
                />
              </label>
              <select aria-label="处置筛选" value={view} onChange={(e) => show(e.target.value)}>
                {['全部', '未确认', '待核实', '执行', '人工核验', '不适用'].map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </div>
            <div className="rb-list" ref={list}>
              {visible.map(({ cl, it, i }) => (
                <button key={cl.id} className={i === idx ? 'current' : ''} onClick={() => select(i)}>
                  <span>
                    {it.ack ? <CheckCircle2 size={15} className="rb-ok" /> : <CircleDashed size={15} />}
                    <strong>{cl.id}</strong>
                    <em className={it.mode === '待核实' ? 'rb-flag' : ''}>
                      {it.mode === '执行' ? it.rules.length + ' 项检查' : it.mode}
                    </em>
                  </span>
                  <b>{cl.text}</b>
                  <small>{cl.hints.related.join(' · ') || '未定位字段'}</small>
                </button>
              ))}
              {!visible.length && <p className="mt-empty">没有符合条件的条款</p>}
            </div>
          </div>
          <div className="rb-editor">
            <Citation
              c={c}
              a={a}
              ask={
                model
                  ? () =>
                      act(async () => {
                        const v = await call<Propose>('advise', {
                          input: a.source,
                          stamp: a.stamp,
                          ref: c.id,
                        })
                        receive((old) => ({ ...old, [c.id]: v }))
                      })
                  : undefined
              }
              advice={answers[c.id]}
            />
            <div className="mt-subhead">
              <div className="mt-tabs">
                {['执行', '人工核验', '不适用', '待核实'].map((m) => (
                  <button
                    key={m}
                    className={d.mode === m ? 'on' : ''}
                    disabled={c.dismissed && m === '执行'}
                    onClick={() => {
                      if (m !== d.mode) change({ mode: m })
                    }}
                  >
                    {m}
                  </button>
                ))}
              </div>
              {d.mode === '执行' && (
                <button className="link" disabled={d.rules.length >= 16} onClick={create}>
                  <Plus size={14} />
                  添加检查
                </button>
              )}
            </div>
            {d.mode === '执行' ? (
              <>
                {!d.rules.length && (
                  <button className="secondary" onClick={create}>
                    选择字段和条件
                  </button>
                )}
                {d.rules.some((r) => p.tests[r.id]?.length) && (
                  <p className="mt-preview">
                    已关联回归用例。检查字段、类型和依赖列不变时，调整参数将保留原业务预期并在下次造数时重验。
                  </p>
                )}
                {d.rules.map((r, j) => (
                  <RuleForm
                    key={r.id}
                    rule={r}
                    fields={a.target.fields}
                    remove={() => change({ rules: d.rules.filter((_, k) => j !== k) })}
                    replace={(v) => change({ rules: d.rules.map((other, k) => (j === k ? v : other)) })}
                  />
                ))}
                {!same(d, c) && !!c.hints.rules.length && (
                  <button className="link" onClick={() => change({ rules: c.hints.rules })}>
                    恢复初选条件
                  </button>
                )}
              </>
            ) : (
              <p className="mt-caution">
                {d.mode === '人工核验'
                  ? '交付说明书中单列核验事项。请记录责任组、所需凭据和核对步骤。'
                  : d.mode === '不适用'
                    ? '请说明适用边界和不适用依据，保留该条记录。'
                    : '未核实的条款会阻止发布。可安排人工核验，或选择执行并补充检查条件。'}
              </p>
            )}
            <label>
              核对依据{needs(d, c) ? ' · 必填' : ' · 选填'}
              <input
                value={d.reason}
                maxLength={480}
                onChange={(e) => change({ reason: e.target.value })}
                placeholder="记录口径、人工判断或核验安排"
              />
            </label>
            <div className="mt-subhead">
              {d.ack ? (
                <button className="link" onClick={() => change({ ack: false })}>
                  <CheckCircle2 size={15} />
                  已确认 · 撤销
                </button>
              ) : (
                <button
                  className="primary"
                  disabled={!eligible}
                  onClick={() => {
                    change({ ack: true })
                    move()
                  }}
                >
                  <Check size={15} />
                  确认并继续
                </button>
              )}
              {approved < total ? (
                <button className="link" onClick={move}>
                  下一条未确认
                  <ArrowDown size={14} />
                </button>
              ) : (
                <span className="rb-ok">已逐条核对</span>
              )}
            </div>
          </div>
        </div>
      </div>
      <Scope project={project} work={w} edit={edit} />
      {audit && (
        <RuleAssist
          work={w}
          enabled={model}
          call={call}
          answers={answers}
          record={(id, v) => receive((old) => ({ ...old, [id]: v }))}
          close={() => auditing(false)}
          inspect={(i) => {
            auditing(false)
            select(i)
            show('全部')
            search('')
          }}
        />
      )}
      {bulk && <Bulk work={w} answers={answers} close={() => group(false)} edit={edit} />}
    </>
  )
}
