import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Check, ClipboardCheck, FlaskConical, LockKeyhole } from 'lucide-react'
import { Overlay, Spinner } from './common'
import {
  batchApi,
  count,
  keyLabel,
  label,
  sides,
  uploadFile,
  type Batch,
  type Material,
  type Side,
} from './batch'
import { defaults, initial, inferPairs, missing, spec, type Preview, type Reads, type WirePlan } from './wire'
import { XmlPaths } from './XmlLayout'
import { BatchFiling, filingReady } from './BatchFiling'
import WireSourceCard from './WireSourceCard'
import WireColumns from './WireColumns'
import './reportGrid.css'
import './wire.css'

type Props = {
  project: string
  actor: string
  parent?: Batch
  copy?: Batch
  close: () => void
  started: (id: string) => void
}
type Demo = { docs: Record<Side, Material>; plan: WirePlan }

export default function WireWizard({ project, actor, parent, copy, close, started }: Props) {
  const base = parent || copy
  const [plan, set] = useState(() => initial(base))
  const [docs, files] = useState<Material[]>(base ? Object.values(base.docs) : [])
  const [reads, see] = useState<Reads>()
  const [check, review] = useState<Preview>()
  const [confirmed, confirm] = useState(false)
  const [busy, wait] = useState('')
  const [error, fail] = useState('')
  const locked = useRef(false)
  const main = useRef<HTMLDivElement>(null)
  const lastHeaders = useRef(base?.config.wire?.headers)
  const step = check ? 2 : reads ? 1 : 0
  const names = ['材料与结构', '字段对应', '核对并提交']
  const demo =
    (!copy && !parent) ||
    (parent?.demo === 4 && ['本次报文.dat', '定长本次.dat', '借据本次.xml'].includes(parent.docs.left.name))
  function patch(v: Partial<WirePlan>) {
    set((p) => ({ ...p, ...v }))
    fail('')
  }
  function scroll() {
    if (main.current?.parentElement) main.current.parentElement.scrollTop = 0
  }
  function remember(list: Material[]) {
    files((d) => Array.from(new Map([...list, ...d].map((item) => [item.id, item])).values()))
  }
  useEffect(() => {
    let active = true
    batchApi<{ items: Material[] }>(project, 'materials', { includeXml: true })
      .then((r) => {
        if (active) remember(r.items)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project])
  async function action(info: string, work: () => Promise<void>) {
    if (locked.current) return
    locked.current = true
    fail('')
    wait(info)
    try {
      await work()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
      locked.current = false
    }
  }
  function choose(s: Side, d?: Material) {
    const current = plan[s]
    if (parent && d && (current.method === 'xml') !== (d.format === 'xml')) {
      fail('请使用与原批次一致的文件格式，复测将沿用上次记录路径和字段约定。')
      return
    }
    const retain = base && (!d || (current.method === 'xml') === (d.format === 'xml'))
    patch({ [s]: retain ? { ...current, id: d?.id || '' } : defaults(d) })
  }
  function upload(s: Side, f: File) {
    void action('正在上传', async () => {
      const doc = await uploadFile(project, f, (n) => wait('上传 ' + n + '%'), true)
      remember([doc])
      choose(s, doc)
    })
  }
  function sample(fixed = false, xml = false) {
    void action('读取演练', async () => {
      if (parent) {
        const d = await batchApi<Material>(project, 'wireDemo', {
          repair: true,
          fixed: parent.docs.left.name === '定长本次.dat',
          xml: parent.docs.left.name === '借据本次.xml',
        })
        remember([d])
        choose('left', d)
      } else {
        const data = await batchApi<Demo>(project, 'wireDemo', { fixed, xml })
        remember(Object.values(data.docs))
        set({
          ...data.plan,
          left: { ...defaults(data.docs.left), ...data.plan.left },
          right: { ...defaults(data.docs.right), ...data.plan.right },
        })
        lastHeaders.current = undefined
      }
    })
  }
  const params = parent ? { parent: parent.id, left: { id: plan.left.id } } : { plan }
  function next() {
    if (check)
      void action('提交中', async () => {
        const result = await batchApi<{ id: string }>(project, 'wireSubmit', {
          ...params,
          confirmed,
          actor,
          stamp: check.stamp,
        })
        started(result.id)
      })
    else if (reads)
      void action('正在预检', async () => {
        const v = await batchApi<Preview>(project, 'wireCheck', params)
        review(v)
        confirm(false)
        scroll()
      })
    else
      void action('正在读样本', async () => {
        const both = {} as Reads
        for (const side of sides) {
          try {
            both[side] = await batchApi(project, 'wireInspect', { source: plan[side] })
          } catch (e) {
            throw Error(label(side) + '报文 · ' + (e as Error).message)
          }
        }
        const h = { left: both.left.headers, right: both.right.headers }
        const changed =
          !!lastHeaders.current &&
          sides.some((s) => JSON.stringify(lastHeaders.current![s]) !== JSON.stringify(h[s]))
        if (changed && base) throw Error('与原批次的列名或顺序不符。请更换文件或按新结构新建报文比对。')
        const matches = sides.every((s) => {
          const configured = plan.columns.map((c) => c[s]).filter(Boolean)
          return configured.length === h[s].length && configured.every((c) => h[s].includes(c))
        })
        const columns = !changed && matches ? plan.columns : inferPairs(both)
        lastHeaders.current = h
        set((p) => ({ ...p, columns, left: both.left.source, right: both.right.source }))
        see(both)
        scroll()
        if (changed || (!matches && plan.columns.length))
          fail('结构已变化，已重新对应。请检查键、金额单位和每列用途。')
      })
  }
  const disabled =
    step === 0
      ? !plan.left.id ||
        !plan.right.id ||
        !plan.name.trim() ||
        !plan.date ||
        (!parent && !!filingReady(plan)) ||
        sides.some((s) => plan[s].method === 'xml' && !plan[s].xml?.record)
      : step === 1
        ? plan.columns.some(missing) || !plan.columns.some((c) => c.kind === 'key')
        : !confirmed
  const caption =
    step === 0
      ? parent
        ? '只更换本次报文，保持基准与核对口径。'
        : '两侧可使用不同文件结构，最多 512 列。'
      : step === 1
        ? '请指定 1 至 10 列联合业务键，逐列确认核对方式。'
        : '预检每侧最多展示 4 条业务键，提交后沙箱核对全量。'
  return (
    <Overlay
      size="gs-window"
      title={parent ? '报文复测 · V' + (parent.revision + 1) : copy ? '复用报文口径' : '报文逐字段比对'}
      onClose={() => {
        if (!locked.current) close()
      }}
      footer={
        <>
          {error ? (
            <div className="gs-error" role="alert">
              {error}
            </div>
          ) : (
            <small>{caption}</small>
          )}
          <button
            className="secondary"
            disabled={!!busy}
            onClick={() => {
              fail('')
              confirm(false)
              if (check) review(undefined)
              else if (reads) see(undefined)
              else close()
              scroll()
            }}
          >
            {step ? '上一步' : '取消'}
          </button>
          <button className="primary" disabled={!!busy || disabled} onClick={next}>
            {busy ? (
              <>
                <Spinner />
                {busy}
              </>
            ) : check ? (
              <>
                <ClipboardCheck size={15} />
                {parent ? '提交报文复测' : '提交报文比对'}
              </>
            ) : (
              <>
                {reads ? '预检业务键' : '识别字段'}
                <ArrowRight size={15} />
              </>
            )}
          </button>
        </>
      }
    >
      <div ref={main} className="bw gs-body wm">
        <fieldset disabled={!!busy}>
          <div className="wm-path">
            {names.map((name, n) => (
              <span key={name} className={step === n ? 'active' : ''}>
                <i>{step > n ? <Check size={14} /> : n + 1}</i>
                {name}
              </span>
            ))}
            {!reads && demo && (
              <button className="secondary" onClick={() => sample()}>
                <FlaskConical size={15} />
                {parent ? '载入整改报文' : '载入报文示例'}
              </button>
            )}
            {!reads && demo && !parent && (
              <button className="secondary wf-demo" onClick={() => sample(true)}>
                <FlaskConical size={15} />
                载入定长示例
              </button>
            )}
            {!reads && demo && !parent && (
              <button className="secondary wf-demo" onClick={() => sample(false, true)}>
                <FlaskConical size={15} />
                载入 XML 示例
              </button>
            )}
          </div>
          {!reads ? (
            <>
              <div className="wm-meta">
                <label>
                  批次名称
                  <input
                    disabled={!!parent}
                    value={plan.name}
                    maxLength={96}
                    placeholder="如 贷款明细与历史回执比对"
                    onChange={(e) => patch({ name: e.target.value })}
                  />
                </label>
                <label>
                  报告日
                  <input
                    disabled={!!parent}
                    type="date"
                    value={plan.date}
                    onChange={(e) => patch({ date: e.target.value })}
                  />
                </label>
                <label>
                  核对场景
                  <select
                    disabled={!!parent}
                    value={plan.scheme}
                    onChange={(e) => patch({ scheme: e.target.value })}
                  >
                    {['历史报送', '双轨并行', '跨制度'].map((v) => (
                      <option key={v}>{v}</option>
                    ))}
                  </select>
                </label>
              </div>
              {!parent && (
                <BatchFiling project={project} value={plan} onChange={(filing) => patch(filing)} />
              )}
              <div className="wm-sources">
                {sides.map((s) => (
                  <WireSourceCard
                    key={s + plan[s].id}
                    side={s}
                    project={project}
                    other={plan[s === 'left' ? 'right' : 'left']}
                    source={plan[s]}
                    doc={docs.find((x) => x.id === plan[s].id)}
                    docs={docs}
                    busy={!!busy}
                    retest={!!parent}
                    edit={(v) => patch({ [s]: { ...plan[s], ...v } })}
                    choose={(d) => choose(s, d)}
                    drop={(f) => upload(s, f)}
                  />
                ))}
              </div>
            </>
          ) : !check ? (
            <WireColumns
              locked={!!parent}
              reads={reads}
              columns={plan.columns}
              units={plan.units}
              change={(units) => patch({ units })}
              replace={(columns) => patch({ columns })}
            />
          ) : (
            <>
              <div className="wm-keyline">
                <span>
                  <b>{plan.name}</b>
                  {check.demo && ' · 合成演练'}
                </span>
                <span>{plan.date}</span>
                <span>{check.count} 列业务键</span>
                <span>逐笔比较 {count(check.fields)} 列</span>
                <span>排除 {check.omitted} 列</span>
              </div>
              <div className="wm-sources">
                {check.keys.map(({ side, keys }) => (
                  <section className="wm-source" key={side}>
                    <b>
                      {label(side)} · {docs.find((x) => x.id === plan[side].id)?.name}
                    </b>
                    <small>
                      {spec(plan[side])} · {reads[side].headers.length} 列
                      {plan.columns.some((c) => c.kind === 'money') ? ' · 主金额按' + plan.units[side] : ''}
                    </small>
                    <XmlPaths source={plan[side]} />
                    <div className="wm-samples">
                      <b>
                        {plan.columns
                          .filter((c) => c.kind === 'key')
                          .map((c) => c[side])
                          .join(' / ')}
                      </b>
                      {keys.map((r) => (
                        <div key={r.line}>
                          <small>
                            第 {r.line} {plan[side].method === 'xml' ? '笔' : '行'}
                          </small>
                          <code>{keyLabel(r.key)}</code>
                        </div>
                      ))}
                    </div>
                    <small title={reads[side].sha}>SHA-256　{reads[side].sha.slice(0, 24)}…</small>
                  </section>
                ))}
              </div>
              {check.same && <div className="wm-warning">两份文件的内容相同，需核对基准独立性。</div>}
              {!check.hasDay && (
                <div className="wm-warning">
                  {sides.some((s) => plan[s].xml)
                    ? '至少一侧未指定报告日列或文件报告日。'
                    : '未指定报告日列。'}
                  需根据来源资料另行确认两份文件均属于 {plan.date}。
                </div>
              )}
              {plan.columns
                .filter((c) => c.kind === 'omit')
                .map((c, i) => (
                  <small key={i}>
                    不比较 {c.left || '—'} / {c.right || '—'}　{c.note}
                  </small>
                ))}
              <div className="wm-keyline">
                <LockKeyhole size={14} />
                提交后保留两侧材料、核对口径和文件指纹。重复键和缺失键单独列出。
              </div>
              <label className="bw-check">
                <input type="checkbox" checked={confirmed} onChange={(e) => confirm(e.target.checked)} />
                我已核实报告日、业务键、逐列口径和排除依据，同意执行全量比对。
              </label>
            </>
          )}
        </fieldset>
      </div>
    </Overlay>
  )
}
