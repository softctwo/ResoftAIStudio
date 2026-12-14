import { useState, useEffect, useRef } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  FileDown,
  FileUp,
  PlayCircle,
  Database,
} from 'lucide-react'
import { MaterialSide } from './BatchWizard'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { batchApi, blankSource, sourceFor, sameCol, uploadFile, type Sample, type Material } from './batch'
import { source, file, type Study, type Call, type Proof } from './deltas'
import {
  type Plan,
  type Options,
  type Choice,
  type Binding,
  type SourceSpec,
  type Trace,
  ready,
} from './delta-replay'
import { Execution } from './ReplayEvidence'
import { ExtractIntake } from './ExtractIntake'
import './extract-groups.css'
import './extract.css'

type Props = { project: string; x: Study; call: Call; updateProof: (d: Proof) => void }
export default function DeltaReplay(props: Props) {
  const [open, toggle] = useState(false)
  const { can } = useAccess()
  const { form, proof, facts } = props.x
  if (!can('batch') || !form.mappingRef || !proof.mapTrace || facts.run.grain !== '明细' || facts.run.matrix)
    return null
  return (
    <>
      <button className="secondary" onClick={() => toggle(true)}>
        <PlayCircle size={15} />
        {form.replayRef ? '重做回放' : '同源回放'}
      </button>
      {open && <ReplayDialog {...props} close={() => toggle(false)} />}
    </>
  )
}

function resolve(s: SourceSpec, b?: Binding, sample?: Sample): Choice {
  const columns: Record<string, string> = {}
  const headers = sample?.headers
  for (const f of s.fields) {
    const old = b?.columns[f] || ''
    if (!headers || headers.includes(old)) {
      columns[f] = old
      continue
    }
    const exact = headers.filter((h) => f.toLowerCase() === h.toLowerCase())
    columns[f] =
      exact.length === 1
        ? exact[0]
        : exact.length === 0 && headers.filter((h) => sameCol(f, [h])).length === 1
          ? sameCol(f, headers)
          : ''
  }
  return { key: s.key, source: b?.source || blankSource(), columns, sample }
}

function ReplayDialog({ project, x, call, updateProof, close }: Props & { close: () => void }) {
  const { can } = useAccess()
  const ref = x.proof.mapTrace!
  const saved = x.form.replayRef
  const { fields, date } = x.facts.run
  const args = { ...source(x), form: x.form }
  const [plan, describe] = useState<Plan>()
  const [docs, store] = useState<Material[]>([])
  const [choices, update] = useState<Record<string, Choice>>({})
  const [bulk, intake] = useState(false)
  const [active, focus] = useState(0)
  const [keys, align] = useState<string[]>([])
  const [linkedSide, orient] = useState(saved?.linkedSide || '')
  const [unit, scale] = useState(saved?.unit || '')
  const [currency, denominate] = useState(saved?.currency || '')
  const [basis, write] = useState(saved?.basis || '')
  const [preview, show] = useState<Trace>()
  const [step, go] = useState(0)
  const [busy, pending] = useState('')
  const [error, fail] = useState('')
  const [ack, accept] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const [fileProgress, progress] = useState(0)
  const dual = plan?.editions.length === 2
  const s = plan?.sources[active]
  const current = s && choices[s.key]
  const missing = plan?.sources.filter((v) => !ready(v, choices[v.key])) || []
  const accounted =
    plan &&
    keys.length === plan.keys.length &&
    keys.every((k) => plan.keys.includes(k)) &&
    new Set(keys).size === keys.length &&
    (!plan.currency || plan.targets.includes(currency)) &&
    (!plan.money || plan.units.includes(unit))
  const locked = !!busy
  const config: Options = {
    mapping: ref.stamp,
    date,
    dual,
    ...(dual && plan?.money && linkedSide ? { linkedSide } : {}),
    keys,
    unit,
    currency,
    basis,
    bindings: (plan?.sources || []).map(({ key }) => ({
      key,
      source: choices[key].source,
      columns: choices[key].columns,
    })),
  }

  function change(step: number) {
    go(step)
    fail('')
    accept(false)
    if (step !== 2) show(undefined)
  }
  async function run(label: string, f: () => Promise<void>) {
    if (busy) return
    pending(label)
    fail('')
    try {
      await f()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      pending('')
    }
  }
  function add(m: Material) {
    store((v) => [m, ...v.filter((d) => d.id !== m.id)])
  }
  async function load(dual: boolean, start = false) {
    const p = await call<Plan>('replayPlan', { ...args, dual })
    describe(p)
    const previous = start ? saved?.bindings : Object.values(choices)
    update(
      Object.fromEntries(
        p.sources.map((v) => [
          v.key,
          resolve(
            v,
            previous?.find((b) => b.key === v.key),
          ),
        ]),
      ),
    )
    align(
      fields.map(({ left }, i) => {
        const known = ref.items.find((e) => e.column.kind === '业务键' && e.column.left === left)
        return (
          known?.mapping.field ||
          (start ? saved?.keys[i] : keys[i]) ||
          sameCol(left, p.keys) ||
          (p.keys.length === 1 ? p.keys[0] : '')
        )
      }),
    )
    focus(0)
    if (start) store((await batchApi<{ items: Material[] }>(project, 'materials')).items)
  }
  useEffect(() => {
    void run('正在核对取数版本', () => load(saved?.dual ?? ref.config.against > ref.config.version, true))
  }, [x.facts.stamp])
  function choose(next: Choice) {
    update((v) => ({ ...v, [next.key]: next }))
    fail('')
  }
  function sample(res?: Sample) {
    if (!s || !current || !res) return
    update((v) => {
      const prev = v[s.key]
      if (
        !prev ||
        Object.keys(prev.source).some(
          (k) => prev.source[k as keyof typeof prev.source] !== res.source[k as keyof typeof prev.source],
        )
      )
        return v
      return { ...v, [s.key]: resolve(s, prev, res) }
    })
  }
  async function useBindings(bindings: Binding[]) {
    if (!plan) return
    const next: Record<string, Choice> = {}
    for (const spec of plan.sources) {
      const b = bindings.find((b) => b.key === spec.key)
      if (!b) throw Error('缺少 ' + spec.table + ' 的源材料')
      const sample = await batchApi<Sample>(project, 'preview', { source: b.source })
      next[spec.key] = resolve(spec, b, sample)
    }
    update(next)
    focus(
      Math.max(
        0,
        plan.sources.findIndex((v) => !ready(v, next[v.key])),
      ),
    )
    write('')
  }
  async function importAll(f: File) {
    if (!plan) return
    progress(0)
    const m = await uploadFile(project, f, progress)
    add(m)
    const list = plan.sources.map((spec, i) => {
      const name = '源表' + String(i + 1).padStart(2, '0')
      if (!m.sheets.some((c) => c.name === name))
        throw Error('找不到工作表「' + name + '」。请使用本次回放模板或逐表绑定。')
      return { key: spec.key, source: { ...sourceFor(m), sheet: name, header: 1 }, columns: {} }
    })
    await useBindings(list)
  }
  async function inspect() {
    const r = await call<Trace>('replayCheck', { ...args, config })
    show(r)
    change(2)
  }
  async function apply() {
    updateProof(await call<Proof>('replayApply', { ...args, config, confirmed: ack, token: preview?.token }))
    close()
  }
  return (
    <>
      <Overlay
        size="dl-pop dml-pop rpv-pop"
        title={
          <>
            <PlayCircle size={18} />
            同源回放
          </>
        }
        onClose={() => {
          if (!busy) close()
        }}
        footer={
          <>
            {error && (
              <div role="alert" className="dl-risk">
                {error}
              </div>
            )}
            {busy ? (
              <>
                <Spinner />
                <small>
                  {busy}
                  {busy === '正在上传' && ' ' + fileProgress + '%'}
                </small>
              </>
            ) : (
              <small>
                {!plan
                  ? '需具备可执行的取数版本'
                  : step === 0
                    ? '核对两侧业务键、单位和取数范围'
                    : step === 1
                      ? '已对齐 ' +
                        (plan.sources.length - missing.length) +
                        ' / ' +
                        plan.sources.length +
                        ' 张源表'
                      : '可核实 ' + preview?.ready + ' / ' + preview?.results.length + ' 处'}
              </small>
            )}
            <span className="dl-gap" />
            {step > 0 ? (
              <button className="secondary" disabled={locked} onClick={() => change(step - 1)}>
                <ArrowLeft size={14} />
                上一步
              </button>
            ) : (
              <button className="secondary" disabled={locked} onClick={close}>
                返回调查
              </button>
            )}
            {plan &&
              (!step ? (
                <button className="primary" disabled={!accounted || locked} onClick={() => change(1)}>
                  准备源表
                  <ArrowRight size={14} />
                </button>
              ) : step === 1 ? (
                missing.length && !missing.includes(s!) ? (
                  <button
                    className="primary"
                    disabled={locked}
                    onClick={() => focus(plan.sources.indexOf(missing[0]))}
                  >
                    下一张源表
                    <ArrowRight size={14} />
                  </button>
                ) : (
                  <button
                    className="primary"
                    disabled={!!missing.length || locked || basis.trim().length < 5}
                    onClick={() => void run('在隔离区执行回放', inspect)}
                  >
                    <PlayCircle size={15} />
                    运行回放
                  </button>
                )
              ) : (
                <button
                  className="primary"
                  disabled={!preview?.ready || locked || !ack}
                  onClick={() => void run('正在核验底稿', apply)}
                >
                  <Check size={14} />
                  带入回放证据
                </button>
              ))}
          </>
        }
      >
        {plan && (
          <div className="dml-options" key={step}>
            <div className="dml-title rpv-stage">
              {['核对口径', '绑定快照', '核实结果'].map((v, i) => (
                <span key={i} aria-current={step === i ? 'step' : undefined}>
                  {i + 1}　{v}
                </span>
              ))}
              <span className="dl-gap" />
              <b>{ref.scene}</b>
              <small>
                {date}　{plan.pairs} 个业务键 · {plan.cells} 处差异
              </small>
            </div>
            {step === 0 && (
              <>
                <div className="dml-title">
                  <div className="dml-switch">
                    <button
                      disabled={locked || !dual}
                      aria-pressed={!dual}
                      onClick={() => void run('正在调整范围', () => load(false))}
                    >
                      仅回放 V{ref.config.version}
                    </button>
                    {ref.config.against > ref.config.version && (
                      <button
                        disabled={dual || locked || !!plan.reason}
                        aria-pressed={dual}
                        onClick={() => void run('正在检查版本', () => load(true))}
                      >
                        同源对照 V{ref.config.version} 与 V{ref.config.against}
                      </button>
                    )}
                  </div>
                  <span className="dl-gap" />
                  <small>只读工作簿　·　隔离执行　·　不生成正式任务</small>
                </div>
                {plan.reason && <div className="dml-alert">仅可单版核实。{plan.reason}</div>}
                <div className={'rpv-metrics' + (dual ? '' : ' single')}>
                  {plan.editions.map((v, i) => (
                    <div key={i}>
                      <div className="dml-title">
                        <Database size={14} />
                        <b>
                          V{v.version}　{i ? '对照版本' : '关联版本'}
                        </b>
                        <span>{v.table}</span>
                      </div>
                      <small>筛选　{v.where || '全量'}</small>
                      {v.columns.map((c, j) => (
                        <div className={'rpv-rule' + (c.terms ? ' rcp-formula' : '')} key={j}>
                          {c.terms ? (
                            <span>
                              {c.terms.map((t, k) => (
                                <span key={k}>
                                  <b>
                                    {t.way} · {t.system}
                                  </b>
                                  　{t.physical}.{t.field || '唯一流水'}　{t.op} {t.unit} → {t.dest}
                                </span>
                              ))}
                            </span>
                          ) : (
                            <span>{c.source || '常量'}</span>
                          )}
                          <b>{c.rule}</b>
                          <span>{c.target}</span>
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
                <div className="dml-title">
                  <b>原批次业务键 → 输出主键</b>
                  <small>保持比对时的键顺序，逐列选择对应的目标字段</small>
                </div>
                <div className="rpv-align">
                  {fields.map(({ left }, i) => (
                    <label key={i}>
                      {left}
                      <select
                        value={keys[i] || ''}
                        onChange={(e) => align(keys.map((v, j) => (i === j ? e.target.value : v)))}
                      >
                        <option value="">请选择对应主键</option>
                        {plan.keys.map((k) => (
                          <option key={k}>{k}</option>
                        ))}
                      </select>
                    </label>
                  ))}
                  {plan.money && (
                    <label>
                      回放输出金额单位
                      <select
                        aria-label="回放输出金额单位"
                        value={unit}
                        onChange={(e) => scale(e.target.value)}
                      >
                        <option value="">请核实单位</option>
                        {plan.units.map((k) => (
                          <option key={k}>{k}</option>
                        ))}
                      </select>
                    </label>
                  )}
                  {dual && plan.money && (
                    <label>
                      版本与报送侧
                      <select
                        value={linkedSide}
                        aria-label="关联版对应"
                        onChange={(e) => orient(e.target.value)}
                      >
                        <option value="">未确认 · 仅回放</option>
                        <option value="基准">
                          V{ref.config.version} 基准 / V{ref.config.against} 本次
                        </option>
                        <option value="本次">
                          V{ref.config.version} 本次 / V{ref.config.against} 基准
                        </option>
                      </select>
                    </label>
                  )}
                  {plan.currency && (
                    <label>
                      输出币种列
                      <select value={currency} onChange={(e) => denominate(e.target.value)}>
                        <option value="">请核实币种</option>
                        {plan.targets.map((k) => (
                          <option key={k}>{k}</option>
                        ))}
                      </select>
                    </label>
                  )}
                </div>
                <div className="dml-info">
                  {dual && plan.money
                    ? '请依据运行记录指定两版与报送侧，才能核算报送余差。无法确认时请保留“仅回放”。'
                    : '按报告日快照验证各版本会产生哪些值。'}
                  {dual ? '两版共用同一套源表，按各自的过滤、关联和转换逻辑执行。' : ''}
                  {plan.money
                    ? '请核对输出的金额单位，回放沿用原批次容差 ' + x.facts.run.tolerance + ' 元。'
                    : ''}
                  {!!plan.skipped && '另有 ' + plan.skipped + ' 个业务键不符合单笔回放条件。'}
                </div>
              </>
            )}

            {step === 1 && s && current && (
              <>
                <div className="dml-title">
                  {plan.sources.length > 1 && (
                    <button
                      className="secondary"
                      disabled={locked || plan.sources.every((v) => choices[v.key].source.id)}
                      onClick={() => intake(true)}
                    >
                      <FileUp size={15} />
                      批量识别快照
                    </button>
                  )}
                  {can('internal') && (
                    <button
                      className="secondary"
                      disabled={locked}
                      onClick={() =>
                        void run('准备模板', () => file(project, 'replayTemplate', { ...args, dual }))
                      }
                    >
                      <FileDown size={15} />
                      下载源表模板
                    </button>
                  )}
                  <button className="secondary" disabled={locked} onClick={() => picker.current?.click()}>
                    <FileUp size={15} />
                    导入整套快照
                  </button>
                  <input
                    ref={picker}
                    type="file"
                    accept=".xlsx"
                    hidden
                    aria-label="导入整套快照"
                    onChange={(e) => {
                      const f = e.target.files?.[0]
                      e.target.value = ''
                      if (f) void run('正在上传', () => importAll(f))
                    }}
                  />
                  {!!plan.recent.length && (
                    <select
                      aria-label="沿用同日联调材料"
                      disabled={locked}
                      value=""
                      onChange={(e) => {
                        const v = plan.recent.find((b) => b.id === e.target.value)
                        if (v) void run('核对联调材料', () => useBindings(v.bindings))
                      }}
                    >
                      <option value="">沿用同日联调材料…</option>
                      {plan.recent.map((v) => (
                        <option key={v.id} value={v.id}>
                          V{v.version} · {v.actor} · {v.id.slice(0, 8)}
                        </option>
                      ))}
                    </select>
                  )}
                  <span className="dl-gap" />
                  <small>请保留关联、过滤和重复键涉及的记录。整套导入会换掉现有绑定。</small>
                </div>
                <div className="dml-switch">
                  {plan.sources.map((v, i) => (
                    <button
                      key={v.key}
                      disabled={locked}
                      aria-pressed={i === active}
                      onClick={() => focus(i)}
                    >
                      {ready(v, choices[v.key]) && <CheckCircle2 size={14} />}{' '}
                      {v.physical ? v.system + ' · ' + v.physical : v.table} · {v.fields.length} 列
                    </button>
                  ))}
                </div>
                <div className="rpv-bind">
                  <div className="bw">
                    <MaterialSide
                      key={s.key}
                      project={project}
                      side="left"
                      caption={s.physical ? s.system + ' · ' + s.physical : s.table}
                      ordinal={active + 1}
                      docs={docs}
                      selected={current.source}
                      sample={current.sample}
                      loading={(t) => pending(t ? '正在上传材料' : '')}
                      uploaded={add}
                      pick={(source) => {
                        choose({ key: s.key, source, columns: {} })
                        write('')
                      }}
                      ready={sample}
                    />
                  </div>
                  <div className="rpv-assign">
                    <div className="dml-title">
                      <b>
                        {s.system} · {s.role}
                      </b>
                      <span className="dl-gap" />
                      <small>
                        {s.versions
                          .map((v, j) => 'V' + v + (s.aliases ? ' ' + s.aliases[j] : ''))
                          .join(' / ')}
                      </small>
                    </div>
                    <small>取数依赖 → 快照中的实际列</small>
                    <div>
                      {s.fields.map((f) => {
                        const cols = current.sample?.headers || []
                        const v = current.columns[f] || ''
                        const dup =
                          !!v &&
                          s.fields.some(
                            (k) => k !== f && current.columns[k]?.toLowerCase() === v.toLowerCase(),
                          )
                        return (
                          <label key={f} className={dup ? 'dml-warn' : ''}>
                            <span>
                              {f}
                              {dup && ' · 已重复'}
                            </span>
                            <select
                              aria-label={'源列 ' + f}
                              value={v}
                              disabled={!cols.length || locked}
                              onChange={(e) =>
                                choose({ ...current, columns: { ...current.columns, [f]: e.target.value } })
                              }
                            >
                              <option value="">{cols.length ? '请匹配材料列' : '待选择材料'}</option>
                              {!cols.length && v && <option>{v}</option>}
                              {cols.map((h) => (
                                <option key={h}>{h}</option>
                              ))}
                            </select>
                          </label>
                        )
                      })}
                    </div>
                  </div>
                </div>
                <label className="dml-text">
                  回放快照依据
                  <input
                    value={basis}
                    aria-label="回放快照依据"
                    maxLength={300}
                    placeholder="记录来源系统、快照时点、抽取批次和范围，至少 5 字"
                    onChange={(e) => write(e.target.value)}
                  />
                </label>
              </>
            )}
            {step === 2 && preview && (
              <>
                <Execution
                  t={preview}
                  exportParts={
                    can('internal') && !locked
                      ? (row, v) =>
                          void run('复核原行', () =>
                            file(project, 'replayParts', {
                              ...args,
                              config,
                              token: preview.token,
                              confirmed: true,
                              edition: v,
                              index: row.index,
                              ref: row.ref,
                            }),
                          )
                      : undefined
                  }
                />
                {preview.ready ? (
                  <label className="mt-check dml-agree">
                    <input type="checkbox" checked={ack} onChange={(e) => accept(e.target.checked)} />
                    已核实快照、版本、业务键与口径。回放仅说明复现场景，实际运行版本和应报值须另行取证。
                  </label>
                ) : (
                  <div className="dml-alert">没有可核实的结果。请回到上一步核对源表、主键及异常记录。</div>
                )}
              </>
            )}
          </div>
        )}
      </Overlay>
      {bulk && plan && (
        <ExtractIntake
          project={project}
          specs={plan.sources.map((s) => ({ ...s, join: [] }))}
          current={choices}
          add={add}
          close={() => intake(false)}
          apply={(pairs) => {
            const next = { ...choices }
            for (const [key, pair] of Object.entries(pairs)) next[key] = { key, ...pair }
            update(next)
            focus(
              Math.max(
                0,
                plan.sources.findIndex((s) => !ready(s, next[s.key])),
              ),
            )
            write('')
            fail('')
            intake(false)
          }}
        />
      )}
    </>
  )
}
