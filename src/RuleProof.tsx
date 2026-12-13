import { RuleImpact } from './RuleImpact'
import { PopulationRead } from './PopulationScope'
import { useState } from 'react'
import { AlertTriangle, ArrowLeft, CheckCircle2, FlaskConical, Plus, Trash2, XCircle } from 'lucide-react'
import { Overlay } from './common'
import { checks, type CheckRule } from './quality'
import { dependencies, type Fixture, type Draft, type Proof, type Analysis } from './rulebook'
type Rerun = (tests: Draft['tests']) => Promise<void>
function ExtraCases({
  rule,
  seed,
  plan,
  rerun,
  close,
}: {
  rule: CheckRule
  seed?: Fixture
  plan: Draft
  rerun: Rerun
  close: () => void
}) {
  const keys = dependencies(rule)
  const [cases, set] = useState<Fixture[]>(() => [...(plan.tests[rule.id] || []), ...(seed ? [seed] : [])]),
    [busy, wait] = useState(false),
    [err, fail] = useState('')
  const update = (i: number, d: Partial<Fixture>) => set(cases.map((c, j) => (j === i ? { ...c, ...d } : c)))
  function add() {
    set([...cases, { name: '', values: Object.fromEntries(keys.map((k) => [k, ''])), want: '命中' }])
  }
  async function apply() {
    wait(true)
    fail('')
    try {
      const tests = { ...plan.tests }
      if (cases.length) tests[rule.id] = cases
      else delete tests[rule.id]
      await rerun(tests)
      close()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      size="wide"
      title={'自定义用例 · ' + rule.field + ' ' + checks[rule.check][0]}
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={busy || cases.some((c) => !c.name.trim() || !c.want)}
            onClick={apply}
          >
            <FlaskConical size={15} />
            保存用例并重跑
          </button>
        </>
      }
    >
      <div className="mt-work rb-desk rb-bulk">
        <div className="mt-preview">
          {rule.message}　{rule.arg}
          {seed && (
            <p className="rb-flag">
              已带入选定差异样例的当前规则字段。请根据业务依据独立选择预期，跳过包含未触发、例外、待核或跳空。
            </p>
          )}
          <p>仅使用虚构值，空格按原样检查。自定义用例共同参加本条规则的运算，和系统样本分开执行。</p>
        </div>
        {cases.map((c, i) => (
          <section key={i} className="rb-form">
            <div className="rb-triplet">
              <label>
                用例名称
                <input
                  value={c.name}
                  maxLength={60}
                  placeholder="例如 特殊币种"
                  onChange={(e) => update(i, { name: e.target.value })}
                />
              </label>
              <label>
                预期
                <select value={c.want} onChange={(e) => update(i, { want: e.target.value })}>
                  {!c.want && (
                    <option value="" disabled>
                      选择预期
                    </option>
                  )}
                  <option>命中</option>
                  <option>通过</option>
                  <option>跳过</option>
                </select>
              </label>
              <button className="link" onClick={() => set(cases.filter((_, j) => j !== i))}>
                <Trash2 size={14} />
                移除
              </button>
            </div>
            <div className="rb-fields">
              {keys.map((key) => (
                <label key={key}>
                  {key}
                  <input
                    className="mt-code"
                    maxLength={300}
                    value={c.values[key]}
                    onChange={(e) => update(i, { values: { ...c.values, [key]: e.target.value } })}
                    placeholder="空字符串"
                  />
                </label>
              ))}
            </div>
          </section>
        ))}
        <button className="secondary" disabled={cases.length >= 12 || busy} onClick={add}>
          <Plus size={15} />
          增加用例 · {cases.length}/12
        </button>
        {err && (
          <p className="mt-alert" role="alert">
            {err}
          </p>
        )}
      </div>
    </Overlay>
  )
}

export function Results({
  proof: p,
  plan,
  analysis: a,
  rerun,
  back,
}: {
  proof: Proof
  plan: Draft
  analysis: Analysis
  rerun?: Rerun
  back?: (ref: string) => void
}) {
  const [sel, choose] = useState(''),
    [extra, edit] = useState<boolean | Fixture>(false)
  const { tests: t } = p
  const idx = Math.max(
    0,
    t.items.findIndex((i) => i.id === (sel || t.items.find((k) => k.failed)?.id || '')),
  )
  const r = p.plan.rules[idx],
    it = t.items[idx],
    basis = p.trace[idx]
  return (
    <>
      <div className="rb-metrics">
        <div>
          <b>
            {p.counts['执行'] || 0} <small>/ {a.document.total}</small>
          </b>
          <span>原文中执行的条款</span>
        </div>
        <div>
          <b>{p.plan.rules.length}</b>
          <span>可执行检查</span>
        </div>
        <div>
          <b>{p.manual.length}</b>
          <span>单列人工核验</span>
        </div>
        <div>
          <b className="rb-ok">
            {t.passed} <small>/ {t.total}</small>
          </b>
          <span>预期一致用例</span>
        </div>
        <div>
          <b className={t.failed ? 'rb-bad' : ''}>{t.failed}</b>
          <span>预期不一致</span>
        </div>
      </div>
      {p.effects && (
        <RuleImpact
          analysis={a}
          plan={plan}
          effects={p.effects}
          back={back}
          promote={
            rerun
              ? (id, seed) => {
                  choose(id)
                  edit(seed)
                }
              : undefined
          }
        />
      )}
      <PopulationRead value={p.plan.population} />
      {!!p.pending.length && (
        <div role="alert" className="mt-alert">
          <strong>暂不能发布 · {p.pending.length} 项</strong>　{p.pending.slice(0, 6).join('　')}
          {p.pending.length > 6 ? '…' : ''}
        </div>
      )}
      <div className="mt-card rb-module">
        <header className="mt-review-head mt-subhead">
          <h2>
            <FlaskConical size={17} />
            造数验证
          </h2>
          <small>同一执行引擎 · 合成数据逐条运行</small>
        </header>
        <div className="rb-layout">
          <div className="mt-targets rb-list">
            {t.items.map((k, i) => {
              const rule = p.plan.rules[i]
              return (
                <button key={k.id} onClick={() => choose(k.id)} className={i === idx ? 'current' : ''}>
                  <span>
                    {k.failed ? (
                      <XCircle className="rb-bad" size={14} />
                    ) : (
                      <CheckCircle2 size={14} className="rb-ok" />
                    )}
                    <strong>{p.trace[i].ref}</strong>
                    <em className={k.failed ? 'rb-bad' : ''}>
                      {k.cases.length - k.failed}/{k.cases.length} 符合
                    </em>
                  </span>
                  <b>
                    {rule.field} · {checks[rule.check]?.[0]}
                  </b>
                  <small>{rule.arg || rule.message}</small>
                </button>
              )
            })}
          </div>
          <div className="rb-editor">
            <div className="mt-subhead">
              <h3>
                {r.field} · {checks[r.check][0]} {r.arg}
              </h3>
              {rerun && (
                <button className="secondary" onClick={() => edit(true)}>
                  <Plus size={14} />
                  自定义用例
                </button>
              )}
            </div>
            <div className="rb-quote">
              <strong>
                {basis.ref} · 第 {basis.line} 行{basis.changed ? ' · 人工编制' : ''}
              </strong>
              <p>{basis.text}</p>
              <small>{basis.basis}</small>
            </div>
            <div className="mt-subhead">
              <small className="mt-code">
                {r.id} · {r.level} · {r.skipBlank ? '跳过空值' : '含空值'}
              </small>
              {back && (
                <button className="link" onClick={() => back(basis.ref)}>
                  <ArrowLeft size={13} />
                  修改条件
                </button>
              )}
            </div>
            <div className="mt-scroll">
              <table className="mt-table rb-examples">
                <thead>
                  <tr>
                    {['用例', '合成值', '预期', '实际', '判定说明'].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {it.cases.map((v, i) => (
                    <tr key={i} className={v.passed ? '' : 'rb-mismatch'}>
                      <td>
                        <span>{v.name}</span>
                        {v.custom && <small>自定义</small>}
                      </td>
                      <td className="mt-code">
                        {Object.entries(v.values).map(([key, val]) => (
                          <div key={key}>
                            {key} ={' '}
                            {val === ''
                              ? '空串'
                              : val.trim() === ''
                                ? val.length + ' 个空格'
                                : JSON.stringify(val)}
                          </div>
                        ))}
                      </td>
                      <td>{v.want}</td>
                      <td className={v.passed ? 'rb-ok' : 'rb-bad'}>{v.actual}</td>
                      <td>{v.reason || (v.passed ? '符合预期' : '预期不一致')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
      {!!p.alerts.length && (
        <div className="mt-caution">
          <strong>
            <AlertTriangle size={14} /> 核验边界
          </strong>
          {p.alerts.map((t) => (
            <p key={t}>{t}</p>
          ))}
        </div>
      )}
      {extra && rerun && (
        <ExtraCases
          rule={r}
          seed={typeof extra === 'object' ? extra : undefined}
          plan={plan}
          close={() => edit(false)}
          rerun={async (tests) => {
            choose(r.id)
            await rerun(tests)
          }}
        />
      )}
    </>
  )
}
