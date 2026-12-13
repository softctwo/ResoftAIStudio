import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, ChevronRight, FileDown, FileUp, Search, Waypoints } from 'lucide-react'
import { useAccess } from './Access'
import { MaterialSide } from './BatchWizard'
import { Overlay, Spinner } from './common'
import { batchApi, uploadFile, type Material, type Sample } from './batch'
import { file, source, type Call, type Proof, type Study } from './deltas'
import {
  blank,
  defaults,
  labels,
  ready,
  stages,
  type Column,
  type Config,
  type Input,
  type Menu,
  type Scan,
  type Stage,
} from './delta-fields'
import { EvidenceGrid } from './FieldEvidence'

type Props = { x: Study; project: string; call: Call; updateProof: (proof: Proof) => void }

export default function FieldWizard(props: Props) {
  const [open, toggle] = useState(false)
  const { facts, form } = props.x
  if (
    facts.run.grain !== '明细' ||
    !facts.items.some((r) =>
      facts.run.attributes.some(
        (a) => r.qualityFields?.includes(a.left) || r.changes.some((m) => m.field === a.left),
      ),
    )
  )
    return null
  return (
    <>
      <button className="secondary df-start" onClick={() => toggle(true)}>
        <Waypoints size={15} />
        {form.fieldProof ? '重新追查字段' : '追查字段'}
      </button>
      {open && <Dialog {...props} close={() => toggle(false)} />}
    </>
  )
}

function Dialog({ x, project, call, updateProof, close }: Props & { close: () => void }) {
  const { can } = useAccess()
  const { facts, form } = x
  const saved = form.fieldProof
  const [menu, setMenu] = useState<Menu>()
  const [docs, setDocs] = useState<Material[]>([])
  const [fields, select] = useState<string[]>(saved?.fields || [])
  const [inputs, modify] = useState<Config['inputs']>(saved?.inputs || {})
  const [selected, choose] = useState<Stage>('base')
  const [step, go] = useState(0)
  const [preview, show] = useState<Scan>()
  const [sample, inspect] = useState<Sample>()
  const [ack, confirm] = useState(false)
  const [q, search] = useState('')
  const [error, fail] = useState('')
  const [busy, lock] = useState(false)
  const [bundle, marked] = useState('')
  const [progress, tick] = useState<number>()
  const args = { ...source(x), form }
  const config: Config = { asof: facts.run.date, fields, inputs }
  const wanted = fields.map((k) => menu?.choices.find((c) => c.left === k)).filter((v): v is Column => !!v)
  const count = wanted.reduce((sum, v) => sum + v.count, 0)
  const currency = wanted.some((v) => v.currency)
  const active = inputs[selected] || blank(facts, fields)
  const done = stages.filter((k) => inputs[k])
  const ok = !!inputs.base && done.every((k) => ready(inputs[k], currency))
  const limitOK = menu && fields.length > 0 && fields.length <= menu.limit && count <= menu.maxCells
  const current =
    menu?.choices.filter((c) =>
      [c.left, c.right, c.label].join(' ').toLowerCase().includes(q.trim().toLowerCase()),
    ) || []
  useEffect(() => {
    let live = true
    Promise.all([call<Menu>('fieldMenu', args), batchApi<{ items: Material[] }>(project, 'materials')])
      .then(([m, d]) => {
        if (!live) return
        setMenu(m)
        setDocs(d.items)
        if (!saved && m.choices.length) {
          const all = m.choices.length <= m.limit && m.choices.reduce((n, c) => n + c.count, 0) <= m.maxCells
          select((all ? m.choices : m.choices.slice(0, 1)).map((c) => c.left))
        }
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, facts.stamp])
  function pick(next: string[]) {
    select(next)
    modify({})
    choose('base')
    inspect(undefined)
    marked('')
    fail('')
  }
  function stage(next: Stage) {
    if (next !== selected) {
      choose(next)
      inspect(undefined)
      fail('')
    }
  }
  function patch(values: Partial<Input>) {
    modify((prev) => ({ ...prev, [selected]: { ...(prev[selected] || blank(facts, fields)), ...values } }))
    fail('')
  }
  function uploaded(m: Material) {
    setDocs((old) => [m, ...old.filter((a) => a.id !== m.id)])
  }
  function move(n: number) {
    go(n)
    show(undefined)
    confirm(false)
    fail('')
  }
  async function perform(fn: () => Promise<void>) {
    if (busy) return
    lock(true)
    fail('')
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
      tick(undefined)
    }
  }
  async function readBundle(f: File) {
    const doc = await uploadFile(project, f, tick)
    uploaded(doc)
    const info = await call<Config>('fieldBundle', { ...args, fields, material: doc.id })
    inspect(undefined)
    choose('base')
    modify(info.inputs)
    marked(doc.name)
    move(1)
  }
  async function check() {
    const v = await call<Scan>('fieldScan', { ...args, config })
    show(v)
    confirm(false)
    go(2)
  }
  async function accept() {
    const next = await call<Proof>('fieldApply', { ...args, config, token: preview?.token, confirmed: ack })
    updateProof(next)
    close()
  }
  const col = (title: string, value: string, onSelect: (v: string) => void) => (
    <label>
      {title}
      <select aria-label={'字段底稿 · ' + title} value={value} onChange={(e) => onSelect(e.target.value)}>
        <option value="">选择对应列</option>
        {sample?.headers.map((s) => (
          <option key={s}>{s}</option>
        ))}
      </select>
    </label>
  )
  const replace = (key: 'keys' | 'columns', i: number, s: string) =>
    patch({ [key]: active[key].map((v, j) => (i === j ? s : v)) })
  return (
    <Overlay
      size="dl-pop df-pop"
      title={
        <>
          <Waypoints size={18} />
          逐环节字段核查
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <div className="dl-risk" role="alert">
              {error}
            </div>
          )}
          {busy && <Spinner />}
          <small>
            {progress != null
              ? '上传取证表 ' + progress + '%'
              : step === 0
                ? '已选 ' + fields.length + ' 个字段 · ' + count + (facts.run.quality ? ' 处待核' : ' 处差异')
                : step === 1
                  ? '已配置 ' +
                    done.filter((k) => ready(inputs[k], currency)).length +
                    ' / ' +
                    (done.length + Number(!inputs.base)) +
                    ' 份底稿'
                  : preview?.blocked
                    ? '请先处理 ' + preview.blocked + ' 项阻断'
                    : '核查依据仅写入当前编制稿'}
          </small>
          <div className="dl-gap" />
          {step > 0 && (
            <button className="secondary" disabled={busy} onClick={() => move(step - 1)}>
              <ArrowLeft size={15} />
              上一步
            </button>
          )}
          {step === 0 ? (
            <button className="primary" disabled={busy || !limitOK} onClick={() => move(1)}>
              匹配底稿列
              <ArrowRight size={15} />
            </button>
          ) : step === 1 ? (
            <button className="primary" disabled={busy || !ok} onClick={() => void perform(check)}>
              核对原始值
              <ArrowRight size={15} />
            </button>
          ) : (
            <button
              className="primary"
              disabled={busy || !ack || !!preview?.blocked}
              onClick={() => void perform(accept)}
            >
              <Check size={15} />
              带入字段证据
            </button>
          )}
        </>
      }
    >
      <div className="dl-body df-body" key={step}>
        <div className="df-flex df-heading">
          {[facts.run.quality ? '选择待核字段' : '选择差异字段', '对齐各环节', '核对证据'].map((s, i) => (
            <span key={i} className={i === step ? 'current' : ''}>
              {i > 0 && <ChevronRight size={13} />}
              {i + 1}　{s}
            </span>
          ))}
          <span className="df-gap" />
          <small>
            {facts.run.scheme}　{facts.run.date}　{facts.items.length} 个调查项
          </small>
        </div>
        {!menu && !error && <Spinner />}
        {menu && step === 0 && (
          <>
            <div className="df-flex">
              <b>{facts.run.quality ? '命中质量规则或存在比对差异的字段' : '原比对中存在差异的字段'}</b>
              <small>
                最多 {menu.limit} 列、{menu.maxCells} 处
              </small>
              <span className="df-gap" />
              <label className="dl-search">
                <Search size={14} />
                <input value={q} placeholder="字段名或比较方式" onChange={(e) => search(e.target.value)} />
              </label>
            </div>
            {!!menu.skipped && (
              <small>已排除 {menu.skipped} 个未能一一配对、缺键或币种无法核对的业务键。</small>
            )}
            <div className="df-fields">
              <div className="df-field-head">
                <span />
                <span>本次字段</span>
                <span>基准字段</span>
                <span>比较方式与约束</span>
                <span>{facts.run.quality ? '待核数' : '差异数'}</span>
              </div>
              {current.map((v) => {
                const used = fields.includes(v.left)
                return (
                  <label key={v.left} className={used ? 'selected' : ''}>
                    <input
                      type="checkbox"
                      checked={used}
                      disabled={
                        busy || (!used && (fields.length >= menu.limit || count + v.count > menu.maxCells))
                      }
                      onChange={() => pick(used ? fields.filter((w) => w !== v.left) : [...fields, v.left])}
                    />
                    <b>{v.left}</b>
                    <span>
                      <span className="df-mobile">基准　</span>
                      {v.right}
                    </span>
                    <small>
                      {v.label} · {v.required ? '必填' : '允许空值'}
                    </small>
                    <strong>{v.count} 处</strong>
                  </label>
                )
              })}
              {!current.length && <p>当前范围没有可按键核查的字段，请检查差异类型或检索词。</p>}
            </div>
            {fields.length > 0 && (
              <div className="df-flex df-selected">
                <small>取值列序</small>
                {fields.map((s, i) => (
                  <button
                    className="link"
                    key={s}
                    disabled={busy}
                    onClick={() => pick(fields.filter((f) => f !== s))}
                  >
                    {i + 1} · {s} ×
                  </button>
                ))}
              </div>
            )}
            {saved && <p className="mt-caution">带入后将替换当前编制稿中的字段证据。关闭窗口可保留原稿。</p>}
            {(can('internal') || can('batch')) && (
              <div className="df-template">
                <div className="df-flex">
                  <b>需要业务人员协助取证</b>
                  <span className="df-gap" />
                  {can('internal') && (
                    <button
                      className="secondary"
                      disabled={busy || !limitOK}
                      onClick={() => void perform(() => file(project, 'fieldSheet', { ...args, fields }))}
                    >
                      <FileDown size={15} />
                      下载取证表
                    </button>
                  )}
                  {can('batch') && (
                    <label className={'secondary mt-file' + (!limitOK ? ' disabled' : '')}>
                      <FileUp size={15} />
                      回收取证表
                      <input
                        type="file"
                        accept=".xlsx"
                        disabled={busy || !limitOK}
                        aria-label="回收字段取证表"
                        onChange={(e) => {
                          const f = e.target.files?.[0]
                          e.target.value = ''
                          if (f) void perform(() => readBundle(f))
                        }}
                      />
                    </label>
                  )}
                </div>
                <small>
                  按当前列序生成带业务键的
                  Excel。回收时识别已填环节并替换此窗口内的选项。已有独立底稿，可直接进入下一步。
                </small>
              </div>
            )}
          </>
        )}

        {menu && step === 1 && (
          <>
            {bundle && (
              <small>
                已读取 {bundle}，识别 {done.length} 个环节。请逐项确认各自依据。
              </small>
            )}
            <div className="df-tabs">
              {menu.roles.map(({ id, name }) => (
                <button key={id} disabled={busy} aria-pressed={id === selected} onClick={() => stage(id)}>
                  {ready(inputs[id], currency) && <Check size={14} />}
                  {name}
                  <small>
                    {inputs[id]?.source.id
                      ? ready(inputs[id], currency)
                        ? '已配置'
                        : '待补充'
                      : id === 'base'
                        ? '必填'
                        : '可选'}
                  </small>
                </button>
              ))}
            </div>
            <div className="df-flex">
              <small>
                {selected === 'base'
                  ? '按同一业务键、日期和代码域独立复算。原比对文件及其副本不可充当依据。'
                  : '选用同一报告日及取值口径的材料，未经代码转换的源值需先换成可比口径。'}
              </small>
              <span className="df-gap" />
              {selected !== 'base' && inputs[selected] && (
                <button
                  className="link"
                  disabled={busy}
                  onClick={() => {
                    modify((old) => {
                      const v = { ...old }
                      delete v[selected]
                      return v
                    })
                    inspect(undefined)
                    fail('')
                  }}
                >
                  取消此环节
                </button>
              )}
            </div>
            <MaterialSide
              key={selected}
              project={project}
              side="left"
              ordinal={menu.roles.findIndex((s) => s.id === selected) + 1}
              caption={labels[selected]}
              pickOnly={!can('batch')}
              docs={docs}
              selected={active.source}
              sample={sample}
              uploaded={uploaded}
              loading={lock}
              pick={(s) => {
                if (
                  active.source.id === s.id &&
                  active.source.header === s.header &&
                  active.source.sheet === s.sheet &&
                  active.source.delimiter === s.delimiter
                )
                  return
                inspect(undefined)
                patch({ ...blank(facts, fields), source: s })
              }}
              ready={(v) => {
                if (v && !active.keys.some(Boolean) && !active.columns.some(Boolean) && !active.day) {
                  const values = defaults(facts, wanted, selected, v, currency)
                  patch({ ...values, basis: active.basis })
                }
                inspect(v)
              }}
            />
            {sample && (
              <>
                <div className="df-map">
                  <strong>键与时点</strong>
                  <div>
                    {facts.run.fields.map((p, i) => (
                      <div key={p.left}>
                        {col('键 ' + (i + 1) + ' · ' + p.left, active.keys[i], (v) => replace('keys', i, v))}
                      </div>
                    ))}
                    {col('报告日', active.day, (v) => patch({ day: v }))}
                    {currency && col('币种', active.currency, (v) => patch({ currency: v }))}
                  </div>
                </div>
                <div className="df-map">
                  <strong>字段取值</strong>
                  <div>
                    {wanted.map((c, i) => (
                      <div key={c.left}>
                        {col(c.left + ' · ' + c.label, active.columns[i], (v) => replace('columns', i, v))}
                      </div>
                    ))}
                  </div>
                </div>
                <label className="df-basis">
                  {labels[selected]}依据
                  <input
                    aria-label={labels[selected] + '依据'}
                    value={active.basis}
                    maxLength={200}
                    placeholder="记录底稿来源、处理批次、同口径确认凭据"
                    onChange={(e) => patch({ basis: e.target.value })}
                  />
                </label>
                <small>
                  空白表示未取证。明确为空值请填写 {menu.empty}。对齐同键同日期{currency ? '同币种' : ''}
                  的唯一行，有重复时需另行核实。
                </small>
              </>
            )}
          </>
        )}
        {step === 2 && preview && (
          <>
            {!!preview.blocked && (
              <div className="df-issue" role="alert">
                <b>尚有 {preview.blocked} 项需要处理</b>
                {preview.issues.slice(0, 4).map((s, i) => (
                  <p key={i}>{s}</p>
                ))}
              </div>
            )}
            {!preview.blocked && (
              <label className="df-ack mt-check">
                <input type="checkbox" checked={ack} onChange={(e) => confirm(e.target.checked)} />
                已核实应报值独立来源、业务键、报告时点和取值口径。取值变化仍需核对业务原因与授权。
              </label>
            )}
            <EvidenceGrid trace={preview} facts={facts} />
          </>
        )}
      </div>
    </Overlay>
  )
}
