import { useEffect, useRef, useState } from 'react'
import {
  Check,
  ChevronRight,
  FileSpreadsheet,
  GitCompareArrows,
  LockKeyhole,
  Play,
  Plus,
  Trash2,
} from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { MaterialSide } from './BatchWizard'
import { batchApi, sourceFor, blankSource, type Material, type Sample, type Source } from './batch'
import { blankPlan, emptySource, measure, PlanEditor, ReadPlan } from './CrossPlan'
import {
  CROSS_MAX_METRICS,
  CROSS_MAX_SOURCES,
  cross,
  type CrossPackCompiled,
  type CrossPackInfo,
  type CrossPlan,
  type CrossConfig,
  type CrossRun,
  type CrossEdition,
} from './cross'
import type { WizardProps } from './TestShell'

type Review = { config: CrossConfig; digest: string }
type Draft = { source: Source; sample?: Sample }
type Bindings = Record<string, Draft>
const dimensionNames = {
  date: ['报告日', '业务日', '账期', '报送日期', '日期', 'report_date', 'biz_date', 'data_dt'],
  org: ['机构', '机构号', '报送机构', '机构代码', 'org_code', 'org_id', 'br_no'],
  currency: ['币种', '原币', '币别', '币种代码', 'currency', 'ccy'],
}
function infer(headers: string[], names: string[]) {
  const matches = headers.filter((v) => names.includes(v.toLowerCase()))
  return matches.length === 1 ? matches[0] : ''
}

export function CrossWizard({ project, actor, start, close, done }: WizardProps<CrossRun>) {
  const access = useAccess()
  const { parent, copy } = start
  const [plan, setPlan] = useState<CrossPlan>(
    () =>
      parent?.config.plan ||
      (copy ? { ...copy.config.plan, name: copy.name.slice(0, 82) + ' · 副本' } : blankPlan()),
  )
  const [docs, list] = useState<Material[]>([])
  const [inputs, bind] = useState<Bindings>({})
  const [current, select] = useState(0)
  const [step, goto] = useState(0)
  const [checked, review] = useState<Review>()
  const [incoming, offer] = useState<CrossPlan>()
  const [busy, wait] = useState(false)
  const [uploading, transfer] = useState(false)
  const [yes, agree] = useState(false)
  const [error, fail] = useState('')
  const [person, name] = useState(actor)
  const picker = useRef<HTMLInputElement>(null)
  const packPicker = useRef<HTMLInputElement>(null)
  const [packs, setPacks] = useState<CrossPackInfo[]>([])
  const [compiled, setCompiled] = useState<CrossPackCompiled>()
  const [editions, setEditions] = useState<CrossEdition[]>([])
  const [edition, setEdition] = useState(
    parent?.config.edition?.catalog || copy?.config.edition?.catalog || '',
  )
  const top = useRef<HTMLDivElement>(null)
  const launched = useRef(false)
  const demoMode = (parent?.demo && plan.sources.map((s) => s.id).join(',') === 'A,B,C') || start.example
  const lock = busy || uploading
  const complete = plan.sources.every((s) => inputs[s.id]?.sample)
  const update = (v: Partial<CrossPlan>) => {
    setPlan((old) => ({ ...old, ...v }))
    review(undefined)
    fail('')
  }
  const add = (m: Material) => list((v) => [m, ...v.filter((x) => x.id !== m.id)])
  function patch(key: string, v: Partial<Draft>) {
    bind((old) => ({ ...old, [key]: { ...old[key], ...v } }))
  }
  useEffect(() => {
    let live = true
    cross<{ items: CrossPackInfo[] }>(project, 'packs')
      .then((r) => {
        if (live) setPacks(r.items)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    cross<{ items: CrossEdition[] }>(project, 'editions')
      .then((r) => {
        if (!live) return
        setEditions(r.items)
        setEdition(
          (old) =>
            old || r.items.find((item) => item.status === 'official')?.catalog || r.items[0]?.catalog || '',
        )
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    batchApi<{ items: Material[] }>(project, 'materials')
      .then((r) => {
        if (live) list((old) => [...old, ...r.items.filter((m) => !old.some((x) => x.id === m.id))])
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project])
  useEffect(() => {
    top.current?.closest('.dialog-body')?.scrollTo({ top: 0 })
  }, [step, error, incoming])
  async function stage(n: number) {
    wait(true)
    fail('')
    try {
      const data = await cross<{ docs: Record<string, Material>; plan: CrossPlan }>(project, 'demo', {
        stage: n,
      })
      Object.values(data.docs).forEach(add)
      if (!parent) setPlan(data.plan)
      select(0)
      bind(Object.fromEntries(Object.entries(data.docs).map(([id, m]) => [id, { source: sourceFor(m) }])))
      review(undefined)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  useEffect(() => {
    if (start.example && !launched.current) {
      launched.current = true
      void stage(1)
    }
  }, [])
  async function importFile(file?: File) {
    if (!file) return
    wait(true)
    fail('')
    try {
      if (!/\.xlsx$/i.test(file.name) || file.size > 3 * 1024 * 1024)
        throw Error('请使用 3 MB 以内的勾稽计划 Excel')
      const encoded = await new Promise<string>((ok, no) => {
        const reader = new FileReader()
        reader.onload = () => ok(String(reader.result).split(',')[1])
        reader.onerror = () => no(Error('文件无法读取'))
        reader.readAsDataURL(file)
      })
      const data = await cross<{ plan: CrossPlan }>(project, 'import', { encoded })
      offer(data.plan)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function nextSourceId() {
    const used = new Set(plan.sources.map((s) => s.id))
    for (const id of 'ABCDEFGHIJKLMNOPQRSTUVWX') if (!used.has(id)) return id
    for (let n = 1; n <= CROSS_MAX_SOURCES; n++) {
      const id = 'T' + String(n).padStart(2, '0')
      if (!used.has(id)) return id
    }
    return ''
  }
  function addSource() {
    const id = nextSourceId()
    if (!id) return
    let n = 1
    while (plan.metrics.some((m) => m.id === id + n)) n++
    update({
      sources: [...plan.sources, emptySource(id)],
      metrics: plan.metrics.length < CROSS_MAX_METRICS ? [...plan.metrics, measure(id, id + n)] : plan.metrics,
    })
    select(plan.sources.length)
  }
  function applyPack(data: CrossPackCompiled) {
    setCompiled(data)
    if (!data.plans[0]) throw Error('勾稽包没有可执行计划')
    offer(data.plans[0])
  }
  async function loadPack(id: string) {
    wait(true)
    fail('')
    try {
      applyPack(await cross<CrossPackCompiled>(project, 'pack', { id }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function importPack(file?: File) {
    if (!file) return
    wait(true)
    fail('')
    try {
      if (!/\.json$/i.test(file.name) || file.size > 512 * 1024) throw Error('请使用 512 KB 以内的勾稽包 JSON')
      applyPack(await cross<CrossPackCompiled>(project, 'importPack', { text: await file.text() }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function removeSource() {
    const id = plan.sources[current].id
    update({
      sources: plan.sources.filter((s) => s.id !== id),
      metrics: plan.metrics.filter((m) => m.source !== id),
    })
    bind((v) => Object.fromEntries(Object.entries(v).filter(([k]) => k !== id)))
    select(Math.min(current, plan.sources.length - 2))
  }
  async function advance() {
    if (lock || !complete || incoming) return
    fail('')
    if (step === 0 && !parent) {
      if (!plan.name.trim() || !plan.date) {
        fail('请填写计划名称和报告日')
        return
      }
      if (!demoMode && editions.length && !edition) {
        fail('请绑定本项目已登记的制度版本')
        return
      }
      update({
        sources: plan.sources.map((s) => {
          const input = inputs[s.id].sample!
          const headers = input.headers
          const file = docs.find((m) => m.id === input.source.id)
          return {
            ...s,
            name: s.name || (input.source.sheet || file?.name.replace(/\.[^.]+$/, '') || '').slice(0, 64),
            org: s.org || infer(headers, dimensionNames.org),
            currency: s.currency || infer(headers, dimensionNames.currency),
            date: s.date || infer(headers, dimensionNames.date),
            extra: plan.extra ? s.extra || infer(headers, [plan.extra.toLowerCase()]) : '',
          }
        }),
      })
      goto(1)
      return
    }
    wait(true)
    try {
      if (!demoMode && editions.length && !edition) {
        fail('请绑定本项目已登记的制度版本')
        return
      }
      const body = {
        parent: parent?.id,
        plan,
        bindings: Object.fromEntries(plan.sources.map((s) => [s.id, inputs[s.id].sample!.source])),
        edition: edition || undefined,
      }
      if (step < 2) {
        const d = await cross<Review>(project, 'check', body)
        review(d)
        agree(false)
        goto(2)
      } else if (checked) {
        const r = await cross<{ id: string }>(project, 'submit', {
          ...body,
          digest: checked.digest,
          confirmed: yes,
          actor: person,
        })
        done(r.id)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const back = () => {
    if (!step) close()
    else {
      goto(parent ? 0 : step - 1)
      fail('')
      agree(false)
    }
  }
  const selected = plan.sources[current]
  return (
    <Overlay
      title={
        <>
          <GitCompareArrows size={18} />
          {parent ? '跨表复测' : copy ? '复用勾稽计划' : '新建跨表勾稽'}
        </>
      }
      size="qa-wizard cr-wizard"
      onClose={() => {
        if (!lock) close()
      }}
      footer={
        <>
          <button className="secondary" disabled={lock} onClick={back}>
            {step ? '上一步' : '取消'}
          </button>
          <button
            className="primary"
            disabled={lock || !complete || !!incoming || (step === 2 && (!yes || !person.trim()))}
            onClick={advance}
          >
            {lock ? <Spinner /> : step === 2 ? <Play size={14} /> : null}
            {step === 2
              ? parent
                ? '开始复测'
                : '开始勾稽'
              : step === 0 && !parent
                ? '配置指标与关系'
                : '预检计划'}
            {step !== 2 && <ChevronRight size={14} />}
          </button>
        </>
      }
    >
      <div ref={top} className="qa qa-stack">
        <div className="qa-steps">
          {['绑定来源', parent ? '锁定口径' : '指标与关系', '执行确认'].map((v, i) => (
            <div className={step >= i ? 'qa-on' : ''} key={v}>
              <i>{step > i ? <Check size={14} /> : i + 1}</i>
              {v}
            </div>
          ))}
        </div>
        {error && (
          <div className="form-error" role="alert">
            {error}
          </div>
        )}
        {step === 0 ? (
          <>
            {parent && (
              <div className="qa-note">
                <LockKeyhole size={14} /> {parent.name} · {plan.date}　沿用 R{parent.revision} 的{' '}
                {plan.metrics.length} 个指标、{plan.rules.length} 条关系。请重新选择各表的复测材料。
              </div>
            )}
            {demoMode ? (
              <div className="qa-bar qa-note">
                <b>合成演练 · 仅演示三表核对</b>
                <div className="qa-line">
                  {['初检材料', '部分修复', '完整修复'].map((v, i) => (
                    <button className="secondary" key={v} disabled={lock} onClick={() => stage(i + 1)}>
                      {v}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              !parent && (
                <div className="qa-bar">
                  <small>
                    导入已有口径或勾稽包，或从两张表开始，最多 {CROSS_MAX_SOURCES} 张。勾稽包须带来源和版本日期。
                  </small>
                  <input
                    ref={picker}
                    type="file"
                    hidden
                    aria-label="选择勾稽计划文件"
                    accept=".xlsx,.json"
                    onChange={(e) => {
                      const file = e.target.files?.[0]
                      if (file && /\.json$/i.test(file.name)) void importPack(file)
                      else void importFile(file)
                      e.target.value = ''
                    }}
                  />
                  <button className="secondary" disabled={lock} onClick={() => picker.current?.click()}>
                    <FileSpreadsheet size={15} />
                    导入勾稽计划
                  </button>
                  <input
                    ref={packPicker}
                    type="file"
                    hidden
                    aria-label="选择勾稽包文件"
                    accept=".json"
                    onChange={(e) => {
                      void importPack(e.target.files?.[0])
                      e.target.value = ''
                    }}
                  />
                  <button className="secondary" disabled={lock} onClick={() => packPicker.current?.click()}>
                    导入勾稽包
                  </button>
                </div>
              )
            )}
            {!parent && !demoMode && packs.length > 0 && !incoming && (
              <div className="qa-note qa-stack">
                <b>内置勾稽包</b>
                <p>内置包只含标明出处的规则。当前内置规则均为示例，不代表监管口径。</p>
                <div className="qa-line">
                  {packs.map((item) => (
                    <button className="secondary" key={item.id} disabled={lock} onClick={() => void loadPack(item.id)}>
                      {item.title}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {incoming ? (
              <div className="qa-note qa-stack">
                <b>
                  {incoming.name} · {incoming.date}　{incoming.sources.length} 张表 /{' '}
                  {incoming.metrics.length} 个指标 / {incoming.rules.length} 条关系
                </b>
                <p>此操作会替换当前未提交的计划并清空选表，请重新绑定项目文件。</p>
                {compiled && (
                  <p>
                    {compiled.pack.title} · {compiled.pack.source} · 版本日期 {compiled.pack.sourceDate} · 包版本{' '}
                    {compiled.pack.packVersion}
                    {compiled.plans.length > 1 ? ` · 已按主题拆成 ${compiled.plans.length} 份计划，当前载入第一份` : ''}
                    {compiled.uncovered.length
                      ? ` · 未覆盖 ${compiled.uncovered.map((x) => x.id || x.name).join('、')}`
                      : ''}
                  </p>
                )}
                {compiled?.pack.disclaimer && <p>{compiled.pack.disclaimer}</p>}
                <div className="qa-line">
                  <button className="secondary" onClick={() => offer(undefined)}>
                    保留当前
                  </button>
                  <button
                    className="primary"
                    onClick={() => {
                      setPlan(incoming)
                      offer(undefined)
                      select(0)
                      bind({})
                      review(undefined)
                    }}
                  >
                    使用此计划
                  </button>
                </div>
              </div>
            ) : (
              <>
                {!demoMode && editions.length > 0 && (
                  <label>
                    绑定制度版本
                    <select
                      value={edition}
                      onChange={(e) => {
                        setEdition(e.target.value)
                        review(undefined)
                        fail('')
                      }}
                    >
                      <option value="">请选择本项目已登记的制度版本</option>
                      {editions.map((item) => (
                        <option key={item.catalog} value={item.catalog}>
                          {item.title} · {item.version}
                          {item.versionDate ? ` · ${item.versionDate}` : ''}
                          {item.status === 'sample' ? ' · 示例' : ''}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {!parent && (
                  <div className="cr-heading">
                    <label>
                      计划名称
                      <input
                        value={plan.name}
                        placeholder="制度 / 主题 / 期次"
                        maxLength={90}
                        onChange={(e) => update({ name: e.target.value })}
                      />
                    </label>
                    <label>
                      报告日
                      <input
                        type="date"
                        value={plan.date}
                        onChange={(e) => update({ date: e.target.value })}
                      />
                    </label>
                    <label>
                      扩展维度 · 选填
                      <input
                        value={plan.extra}
                        placeholder="如业务条线"
                        maxLength={32}
                        onChange={(e) => update({ extra: e.target.value })}
                      />
                    </label>
                  </div>
                )}
                <div className="cr-bind">
                  <nav>
                    {plan.sources.map((s, i) => {
                      const chosen = inputs[s.id]?.sample
                      return (
                        <button
                          disabled={lock}
                          key={s.id}
                          className={current === i ? 'active' : ''}
                          onClick={() => select(i)}
                        >
                          <span>
                            <b>{s.id}</b>
                            {chosen ? <Check size={14} /> : null}
                          </span>
                          <strong>{s.name || '来源表 ' + s.id}</strong>
                          <small>
                            {chosen
                              ? chosen.source.sheet || docs.find((m) => m.id === chosen.source.id)?.name
                              : '待选择材料'}
                          </small>
                        </button>
                      )
                    })}
                    {!parent && !demoMode && plan.sources.length < CROSS_MAX_SOURCES && (
                      <button className="link" disabled={lock} onClick={addSource}>
                        <Plus size={14} />
                        添加来源表
                      </button>
                    )}
                  </nav>
                  <div>
                    {plan.sources.map((s, i) => (
                      <div className="qa-input" hidden={current !== i} key={s.id}>
                        <MaterialSide
                          ordinal={i + 1}
                          caption={s.id + ' · ' + (s.name || '选择来源表')}
                          project={project}
                          side="left"
                          docs={docs}
                          selected={inputs[s.id]?.source || blankSource()}
                          pick={(v) => {
                            patch(s.id, { source: v, sample: undefined })
                            review(undefined)
                            fail('')
                          }}
                          ready={(sample) => patch(s.id, { sample })}
                          sample={inputs[s.id]?.sample}
                          uploaded={add}
                          loading={transfer}
                        />
                      </div>
                    ))}
                    <div className="qa-bar cr-bind-status">
                      <small>
                        已就绪 {plan.sources.filter((s) => inputs[s.id]?.sample).length} /{' '}
                        {plan.sources.length} 张来源表
                      </small>
                      {!parent && !demoMode && plan.sources.length > 2 && (
                        <button className="link" disabled={lock} onClick={removeSource}>
                          <Trash2 size={14} />
                          移除 {selected.id} 表及指标
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              </>
            )}
          </>
        ) : step === 1 ? (
          <>
            <label>
              核对范围与口径说明
              <input
                maxLength={600}
                value={plan.scope}
                placeholder="如表内贷款余额，按法人机构和原币汇总"
                onChange={(e) => update({ scope: e.target.value })}
              />
            </label>
            <PlanEditor
              plan={plan}
              update={update}
              samples={Object.fromEntries(Object.entries(inputs).map(([k, v]) => [k, v.sample]))}
            />
          </>
        ) : (
          checked && (
            <>
              <ReadPlan config={checked.config} />
              <div className="qa-warn">
                {checked.config.demo ? '合成演练材料不作为正式验收凭证。' : ''}
                预检已核对表头、指标单位和关系。执行时逐行检查日期、维度和金额，异常将按关系登记至问题台账。
              </div>
              <label>
                经办人
                <input
                  value={person}
                  maxLength={40}
                  disabled={access.team}
                  onChange={(e) => name(e.target.value)}
                />
              </label>
              <label className="qa-consent">
                <input type="checkbox" checked={yes} onChange={(e) => agree(e.target.checked)} />
                已核实材料授权、报告日、单位、筛选范围和逐条勾稽依据
              </label>
            </>
          )
        )}
      </div>
    </Overlay>
  )
}
