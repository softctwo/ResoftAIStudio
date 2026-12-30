import { Fragment, useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  CircleCheck,
  ClipboardCheck,
  FileSpreadsheet,
  FlaskConical,
  LockKeyhole,
  ScanSearch,
  TriangleAlert,
} from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { batchApi, count, label, sides, uploadFile, type Material, type Batch, type Side } from './batch'
import { gridPlan, names, type GridPlan, type Inspection, type Preflight } from './reportGrid'
import GridSheet from './GridSheet'
import { BatchFiling, filingReady } from './BatchFiling'
import './reportGrid.css'

type Props = {
  project: string
  actor: string
  parent?: Batch
  copy?: Batch
  close: () => void
  started: (id: string) => void
}
type Sheets = Partial<Record<Side, Inspection>>
type Load = { side: Side; doc: Material; sheet?: string; start?: number; col?: number }
const unique = (docs: Material[]) =>
  docs.filter((d, i) => d.format === 'xlsx' && docs.findIndex((r) => d.id === r.id) === i)

function Review({ data, plan }: { data: Preflight; plan: GridPlan }) {
  const { summary: g, sample, sources } = data
  return (
    <div className="gs-review">
      <header>
        <span>
          <CircleCheck size={18} />
          核对范围已解析
        </span>
        <b>{plan.name}</b>
        <small>
          {data.demo ? '合成演练 · ' : ''}
          {plan.date} · 机构 {plan.org} · {plan.report} · {plan.currency} · 容差 {plan.tolerance} 元
        </small>
      </header>
      <div className="gs-totals">
        {(
          [
            ['两侧同码', g.matched],
            ['原格移动', g.moved],
            ['仅本次', g.leftOnly],
            ['仅基准', g.rightOnly],
            ['名称有变', g.renamed],
            ['无效金额', sources.left.invalid + sources.right.invalid],
          ] as const
        ).map(([k, n], i) => (
          <div className={i > 1 && n ? 'alert' : ''} key={k}>
            <b>{count(n)}</b>
            {k}
          </div>
        ))}
      </div>
      <div className="gs-origins">
        {sides.map((side) => {
          const info = sources[side]
          const manual = Object.keys(names).filter((k) => !info.markers[k])
          return (
            <div key={side} title={info.sha}>
              <b>
                {label(side)} · {plan[side].sheet}
              </b>
              <span>
                {count(info.count)} 格 · {plan.units[side]} · 空白 {count(info.empty)} 格
              </span>
              {info.outside.length > 0 && (
                <small className="gs-warning">
                  范围外仍有相邻编码 {info.outside.join('、')}，请核实遗漏。
                </small>
              )}
              <small>
                {manual.length
                  ? '由经办人声明 ' + manual.map((k) => names[k]).join('、')
                  : '表头标注与声明一致'}
              </small>
            </div>
          )
        })}
      </div>
      {!!g.untitled && (
        <small className="gs-warning">有 {count(g.untitled)} 格缺少行名或列名。请检查编码和指标含义。</small>
      )}
      <div className="gs-review-caption">
        <b>原格对照</b>
        <span>抽查 {sample.length} 项，优先列出缺项、名称变化和无效金额。金额按源表单位展示。</span>
      </div>
      <div className="gs-review-table">
        <table>
          <thead>
            <tr>
              <th>行码 / 列码</th>
              <th>指标名称</th>
              <th>本次原格</th>
              <th>本次 · {plan.units.left}</th>
              <th>基准原格</th>
              <th>基准 · {plan.units.right}</th>
              <th>取值检查</th>
            </tr>
          </thead>
          <tbody>
            {sample.map((p, i) => (
              <tr key={i}>
                <td>
                  {p.row} / {p.col}
                </td>
                <td>
                  {p.left?.label || p.right?.label || '无标题'}
                  {p.left && p.right && p.left.label !== p.right.label && (
                    <small>基准　{p.right.label || '无标题'}</small>
                  )}
                </td>
                {sides.map((s) => (
                  <Fragment key={s}>
                    <td>{p[s]?.addr || '缺失'}</td>
                    <td className={p[s]?.valid ? '' : 'invalid'}>{!p[s] ? '—' : p[s].raw || '空白'}</td>
                  </Fragment>
                ))}
                <td className={p.status === '已对齐' ? 'ok' : 'invalid'}>{p.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="gs-explain">
        <TriangleAlert size={14} />
        空白及无效金额将记为异常。对齐只表示编码相同，不代表金额一致。期初、期末及小计分别核对。
      </p>
    </div>
  )
}

export default function ReportGrid({ project, actor, parent, copy, close, started }: Props) {
  const access = useAccess()
  const [plan, set] = useState(() => gridPlan(parent, copy))
  const [docs, store] = useState<Material[]>([])
  const [tables, display] = useState<Sheets>({})
  const [check, review] = useState<Preflight>()
  const [note, write] = useState('')
  const [confirmed, ack] = useState(false)
  const [who, sign] = useState(actor)
  const [busy, wait] = useState('')
  const [error, fail] = useState('')
  const lock = useRef(false)
  const main = useRef<HTMLDivElement>(null)
  const loaded = !!tables.left && !!tables.right
  const valid =
    loaded &&
    who.trim() &&
    plan.name.trim() &&
    plan.report &&
    plan.date &&
    plan.currency &&
    plan.org &&
    plan.units.left &&
    plan.units.right &&
    (parent || !filingReady(plan))
  useEffect(() => {
    let active = true
    batchApi<{ items: Material[] }>(project, 'materials')
      .then((d) => {
        if (active) store((all) => unique([...all, ...d.items]))
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    if (parent) {
      const spec = parent.config.right
      batchApi<Inspection>(project, 'gridInspect', { source: spec })
        .then((data) => {
          if (active) {
            display((old) => ({ ...old, right: data }))
            store((old) => unique([parent.docs.right, ...old]))
          }
        })
        .catch((e) => {
          if (active) fail(e.message)
        })
    }
    return () => {
      active = false
    }
  }, [parent, project])
  useEffect(() => {
    main.current?.closest('.dialog-body')?.scrollTo(0, 0)
  }, [check])
  const update = (v: Partial<GridPlan>) => {
    set((old) => ({ ...old, ...v }))
    ack(false)
    fail('')
  }
  async function execute(title: string, fn: () => Promise<void>) {
    if (lock.current) return
    lock.current = true
    wait(title)
    fail('')
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
      lock.current = false
    }
  }
  async function read(inputs: Load[], demo = false) {
    const next =
      demo && !parent ? gridPlan() : { ...plan, layouts: { ...plan.layouts }, units: { ...plan.units } }
    const results: Sheets = {}
    const files = inputs.map((o) => o.doc)
    store((all) => unique([...files, ...all]))
    for (const { side, doc, sheet, start, col } of inputs) {
      const preferred = (parent || copy)?.config[side].sheet
      const chosen =
        sheet || (preferred && doc.sheets.some((s) => s.name === preferred) ? preferred : doc.sheets[0].name)
      const src = { id: doc.id, sheet: chosen, header: 1, delimiter: '' }
      const data = await batchApi<Inspection>(project, 'gridInspect', { source: src, start, col })
      results[side] = data
      if (start) continue
      next[side] = src
      if (parent) continue
      if (!copy || demo) next.layouts[side] = data.options[0]?.layout || { kind: 'area' }
      const mark = (k: string) => (data.markers[k] && !data.markers[k].multiple ? data.markers[k].value : '')
      next.units[side] = mark('unit') || (copy && !demo ? next.units[side] : '')
      for (const key of ['date', 'report', 'org', 'currency'] as const) {
        const prior = tables[side]?.markers[key]
        if (!next[key] || (!copy && prior && prior.value === next[key])) next[key] = mark(key)
      }
      if (!next.name || demo)
        next.name = demo ? '余额表初始化核对' : (next.report || doc.sheets[0].name) + ' · 报表核对'
    }
    display((old) => ({ ...old, ...results }))
    set(next)
    ack(false)
  }
  function load(side: Side, input: Material | File, sheet?: string, start?: number, col?: number) {
    void execute('解析工作表', async () => {
      if (input instanceof File && !/\.xlsx$/i.test(input.name)) throw Error('请选择以值保存的 XLSX 报表')
      const doc =
        input instanceof File ? await uploadFile(project, input, (n) => wait('上传 ' + n + '%')) : input
      if (parent && side === 'left' && !doc.sheets.some((s) => s.name === parent.config.left.sheet))
        throw Error('复测需保留原工作表「' + parent.config.left.sheet + '」')
      wait('识别轴向和表头')
      await read([{ side, doc, sheet, start, col }])
    })
  }
  function demo() {
    void execute('读取表样演练', async () => {
      const data = await batchApi<{ left: Material; right: Material }>(project, 'gridDemo', {
        repair: !!parent,
      })
      await read(
        parent ? [{ side: 'left', doc: data.left }] : sides.map((side) => ({ side, doc: data[side] })),
        true,
      )
    })
  }
  function submit() {
    void execute(check ? '正在提交' : '检查两侧口径', async () => {
      const source = parent ? { parent: parent.id, left: plan.left } : { plan }
      if (!check) {
        const result = await batchApi<Preflight>(project, 'gridCheck', source)
        review(result)
        ack(false)
      } else {
        const r = await batchApi<{ id: string }>(project, 'gridSubmit', {
          ...source,
          stamp: check.stamp,
          confirmed,
          note,
          actor: who,
        })
        started(r.id)
      }
    })
  }
  const canDemo =
    !copy &&
    (!parent || (parent.demo && parent.revision === 1 && parent.docs.left.name === '表样演练-初始化.xlsx'))
  return (
    <Overlay
      size="gs-window"
      title={parent ? '表样复测 · V' + (parent.revision + 1) : copy ? '复用报表表样' : '报表表样比对'}
      onClose={() => {
        if (!lock.current) close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="gs-error">
              {error}
            </div>
          )}
          {!check && !error && (
            <small>
              {loaded ? '可手工修订取值范围，提交前先检查两侧原格。' : '请先选择两侧工作表，或载入演练。'}
            </small>
          )}
          <button
            className="secondary"
            disabled={!!busy}
            onClick={() => {
              if (check) {
                review(undefined)
                fail('')
              } else close()
            }}
          >
            {check ? (
              <>
                <ArrowLeft size={14} />
                返回修改
              </>
            ) : (
              '取消'
            )}
          </button>
          <button
            className="primary"
            onClick={submit}
            disabled={
              !!busy || (!check ? !valid : !confirmed || (check.summary.needsNote && note.trim().length < 8))
            }
          >
            {busy ? (
              <>
                <Spinner />
                {busy}
              </>
            ) : check ? (
              <>
                <ClipboardCheck size={16} />
                {parent ? '提交表样复测' : '提交指标核对'}
              </>
            ) : (
              <>
                检查取值
                <ArrowRight size={15} />
              </>
            )}
          </button>
        </>
      }
    >
      <div ref={main} className="bw gs-body">
        <fieldset disabled={!!busy}>
          {!check ? (
            <>
              <div className="gs-intro">
                <span>
                  <ScanSearch size={17} />
                  <b>选择取值范围</b>按行码和列码对齐，保留原始坐标。
                </span>
                {!!canDemo && (
                  <button className="secondary" onClick={demo}>
                    <FlaskConical size={14} />
                    {parent ? '载入修正表样' : '载入表样演练'}
                  </button>
                )}
              </div>
              {parent && (
                <div className="gs-locked">
                  <LockKeyhole size={14} />
                  仅更换本次文件。基准、表名、取值坐标、单位和指标范围已锁定。
                </div>
              )}
              {copy && (
                <div className="gs-locked">
                  <FileSpreadsheet size={14} />
                  沿用 V{copy.revision} 取值定义。重新选择两侧表样并确认本期报送日期。
                </div>
              )}
              <div className="gs-forms">
                {sides.map((side) => (
                  <GridSheet
                    key={side}
                    side={side}
                    data={tables[side]}
                    materials={docs}
                    locked={!!parent}
                    load={load}
                    plan={plan}
                    update={update}
                  />
                ))}
              </div>
              <div className="gs-legend">
                <span>编码</span>
                <span>金额</span>
                <span>空白</span>
                <small>
                  工作簿请先重算并粘贴为值。单张表选择一个金额单位，比例、笔数及混合币种请分开核实。
                </small>
              </div>
              <div className="gs-info">
                <label>
                  批次名称
                  <input
                    value={plan.name}
                    disabled={!!parent}
                    onChange={(e) => update({ name: e.target.value })}
                    maxLength={96}
                    placeholder="报表初始化核对"
                  />
                </label>
                <label>
                  场景
                  <select
                    value={plan.scheme}
                    disabled={!!parent}
                    onChange={(e) => update({ scheme: e.target.value })}
                  >
                    {['历史报送', '双轨并行', '跨制度'].map((k) => (
                      <option key={k}>{k}</option>
                    ))}
                  </select>
                </label>
                {(['date', 'org', 'report', 'currency', 'tolerance'] as const).map((k, i) => (
                  <label key={k}>
                    {names[k] || '容差（元）'}
                    <input
                      value={plan[k]}
                      type={i ? 'text' : 'date'}
                      maxLength={k === 'currency' ? 3 : 64}
                      placeholder={['', '保留前导零', '报表编号', 'CNY', '0'][i]}
                      disabled={!!parent}
                      onChange={(e) =>
                        update({ [k]: k === 'currency' ? e.target.value.toUpperCase() : e.target.value })
                      }
                    />
                  </label>
                ))}
                {!parent && (
                  <BatchFiling project={project} value={plan} onChange={(filing) => update(filing)} />
                )}
                <label>
                  经办人
                  <input
                    value={who}
                    disabled={access.team}
                    maxLength={40}
                    onChange={(e) => sign(e.target.value)}
                  />
                </label>
              </div>
            </>
          ) : (
            <>
              <Review data={check} plan={plan} />
              <label>
                范围核对依据{check.summary.needsNote ? ' · 必填，至少 8 字' : ' · 可选'}
                <input
                  maxLength={600}
                  value={note}
                  onChange={(e) => {
                    write(e.target.value)
                    ack(false)
                  }}
                  placeholder="记录单侧项目、名称变更、逐格定位或表头未标明信息的核实依据"
                />
              </label>
              <label className="bw-check gs-confirm">
                <input type="checkbox" checked={confirmed} onChange={(e) => ack(e.target.checked)} />
                我已对照原表，确认机构、报送日、币种、单位与所选指标范围，未将非金额指标纳入。
              </label>
            </>
          )}
        </fieldset>
      </div>
    </Overlay>
  )
}
