import { useEffect, useState } from 'react'
import { Check, FileSpreadsheet, UploadCloud, ShieldCheck } from 'lucide-react'
import { batchApi, uploadFile, type Material } from './batch'
import { defaults, type WireSource } from './wire'
import WireSourceCard from './WireSourceCard'
import {
  bound,
  hasOutput,
  layerRoles,
  layers,
  ready,
  titles,
  type Draft,
  type History,
  type HistorySpec,
  type Profile,
  type ReturnLayer,
  type Request,
  type Do,
} from './mart'
import { Field, Unit } from './MartSetup'
import './wire.css'

type Props = {
  project: string
  p: Profile
  d: Draft
  edit: (x: Partial<Draft>) => void
  act: Do
  request: Request
  seed: Draft
}
function HistorySide({
  project,
  p,
  d,
  act,
  request,
  layer,
  value,
  update,
  docs,
  add,
}: Pick<Props, 'project' | 'p' | 'd' | 'act' | 'request'> & {
  layer: ReturnLayer
  value?: History
  update: (h?: History) => void
  docs: Material[]
  add: (material: Material) => void
}) {
  const prev = value?.source
  const start =
    prev && 'method' in prev && prev.method !== 'cells'
      ? prev
      : prev && 'method' in prev && prev.method === 'cells'
        ? { ...defaults(), id: prev.id, sheet: prev.sheet }
        : defaults()
  const [selection, select] = useState<WireSource>(start)
  const [cells, matrix] = useState(!!(prev && 'method' in prev && prev.method === 'cells'))
  const [pins, place] = useState(prev && 'method' in prev && prev.method === 'cells' ? prev.pins : '')
  const [loaded, set] = useState<{ headers: string[]; name: string } | undefined>()
  const [percent, progress] = useState(0)
  const report = layer === 'report'
  const label = report ? '历史报表' : '历史报文'
  const doc = docs.find((x) => x.id === selection.id)
  const change = (data: Partial<WireSource>) => {
    update()
    set(undefined)
    select({ ...selection, ...data })
  }
  const choose = (item?: Material) => {
    update()
    set(undefined)
    select(defaults(item))
    matrix(false)
    place('')
  }
  const drop = (f: File) =>
    act('上传' + label, async () => {
      try {
        const item = await uploadFile(project, f, progress, !report)
        add(item)
        choose(item)
      } finally {
        progress(0)
      }
    })
  const source: HistorySpec = cells
    ? { id: selection.id, sheet: selection.sheet, method: 'cells', pins }
    : selection
  const inspect = () =>
    act('识别' + label, async () => {
      const info = await request<History & { headers: string[]; name: string }>('history', {
        profile: p.id,
        scope: d.scope,
        layer,
        source,
        mode: d.mode,
      })
      const keys = ['day', 'org', ...layerRoles(d, layer)]
      const fields = Object.fromEntries(keys.map((k) => [k, info.fields[k] || '']))
      set(info)
      update({
        fields,
        unit: info.unit || '元',
        source: info.source,
        sha: info.sha,
        headers: info.headers,
        name: info.name,
      })
    })
  const labels = titles(d)
  const columns = loaded?.headers || value?.headers || Object.values(value?.fields || {})
  const used = Object.values(value?.fields || {})
  const other = columns.filter((c) => !used.includes(c))
  return (
    <section className="mt-material">
      <div className="mt-heading">
        <h3>
          <FileSpreadsheet size={17} />
          {label}
        </h3>
        {value && (
          <span className="mt-pill good">
            <Check size={13} /> 已选 · {value.sha.slice(0, 10)}
          </span>
        )}
      </div>
      {p.demo ? (
        <p className="mt-muted">同一报告日的合成{report ? '报表指标' : '报文记录'}，仅供演练。</p>
      ) : (
        <>
          {report ? (
            <div className="mt-grid">
              <label>
                项目已有材料
                <select
                  aria-label="已有历史报表"
                  value={doc?.id || ''}
                  onChange={(e) => choose(docs.find((x) => x.id === e.target.value))}
                >
                  <option value="">选择报表…</option>
                  {docs
                    .filter((x) => x.format !== 'xml')
                    .map((x) => (
                      <option key={x.id} value={x.id}>
                        {x.name}
                      </option>
                    ))}
                </select>
              </label>
              <label className="secondary upload">
                <UploadCloud size={15} />
                上传历史报表
                <input
                  type="file"
                  aria-label="上传历史报表"
                  hidden
                  accept=".csv,.xlsx,.txt,.tsv,.dat"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    e.target.value = ''
                    if (f) drop(f)
                  }}
                />
              </label>
              {doc?.format === 'xlsx' && (
                <>
                  <label>
                    工作表
                    <select value={selection.sheet} onChange={(e) => change({ sheet: e.target.value })}>
                      {doc.sheets.map((s) => (
                        <option key={s.name}>{s.name}</option>
                      ))}
                    </select>
                  </label>
                  <label className="mt-check">
                    <input
                      type="checkbox"
                      checked={cells}
                      onChange={(e) => {
                        matrix(e.target.checked)
                        update()
                        set(undefined)
                      }}
                    />
                    按报表单元格取值
                  </label>
                </>
              )}
              {doc && !cells && (
                <label>
                  表头行
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={selection.header}
                    onChange={(e) => change({ header: Number(e.target.value) })}
                  />
                </label>
              )}
              {doc?.format === 'csv' && (
                <label>
                  分隔符
                  <select
                    value={selection.delimiter}
                    onChange={(e) => change({ delimiter: e.target.value })}
                  >
                    {[',', '\t', '|', ';'].map((c) => (
                      <option value={c} key={c}>
                        {c === '\t' ? 'Tab' : c}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          ) : (
            <WireSourceCard
              key={selection.id}
              side="right"
              project={project}
              other={defaults()}
              source={selection}
              doc={doc}
              docs={docs}
              choose={choose}
              edit={change}
              drop={drop}
              busy={percent > 0}
              retest={false}
            />
          )}
          {report && cells && (
            <label>
              每行填写指标代码、币种、金额单元格
              <textarea
                rows={3}
                value={pins}
                onChange={(e) => {
                  place(e.target.value)
                  update()
                  set(undefined)
                }}
                placeholder={'LN_BAL CNY D8\nLN_BAL USD E8'}
              />
              <small>取值区上方需标明报告日、机构代码、金额单位。使用单机构、已另存为值的工作表。</small>
            </label>
          )}
          {percent > 0 && <progress max="100" value={percent} />}
          <div className="mt-heading">
            <small>{doc?.name || '请选择相同机构与报告日的原始报送材料。'}</small>
            <button className="secondary" onClick={inspect} disabled={!ready(d.scope) || !doc}>
              {'识别' + label + '列'}
            </button>
          </div>
        </>
      )}
      {value && (
        <>
          <div className="mt-grid">
            {['day', 'org', ...layerRoles(d, layer)].map((k) => (
              <label key={k}>
                {k === 'key' && report ? '指标代码' : labels[k]}
                <Field
                  name={label + ' · ' + labels[k]}
                  columns={columns}
                  value={value.fields[k]}
                  change={(col) => update({ ...value, fields: { ...value.fields, [k]: col } })}
                />
              </label>
            ))}
            <label>
              历史金额单位
              <Unit
                name={label + '金额单位'}
                value={value.unit}
                change={(unit) => update({ ...value, unit })}
              />
            </label>
          </div>
          {!!other.length && <small>未参与核对的列　{other.join('、')}</small>}
          {!p.demo && !loaded && !value.headers && (
            <small>已按保存的方案绑定。调整列对应前请重新识别。</small>
          )}
        </>
      )}
    </section>
  )
}

export default function MartHistory(props: Props) {
  const { project, p, d, edit, seed } = props
  const outputs = bound(p, d).filter(hasOutput)
  const [docs, list] = useState<Material[]>([])
  const [error, fail] = useState('')
  const history = d.mode === 'history'
  useEffect(() => {
    if (p.demo || !history) return
    let active = true
    batchApi<{ items: Material[] }>(project, 'materials', { includeXml: true })
      .then((r) => {
        if (active)
          list((recent) =>
            Array.from(new Map([...recent, ...r.items].map((item) => [item.id, item])).values()),
          )
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [p.demo, project, history])
  const mode = (next: string) => {
    if (next === d.mode) return
    const files: Draft['history'] = {}
    if (next === 'history' && p.demo)
      for (const v of outputs) files[v.layer as ReturnLayer] = seed.history[v.layer as ReturnLayer]
    edit({ mode: next, history: files })
  }
  if (!outputs.length) return <p className="mt-note">本次仅检查集市链路，不执行历史报送比对。</p>
  return (
    <>
      <div className="mt-heading">
        <h3>是否已有历史报送</h3>
        <small>历史与本次按相同报告日、机构和业务键核对。</small>
      </div>
      <div className="mt-modes">
        {[
          ['history', '已有报送记录', '对比同一报告日的报表和明细报文'],
          ['first', '新系统首次报送', '仅执行当前链路校验，不读取历史文件'],
        ].map(([k, label, desc]) => (
          <button
            className={k === d.mode ? 'on' : ''}
            key={k}
            aria-pressed={k === d.mode}
            onClick={() => mode(k)}
          >
            <ShieldCheck size={19} />
            <span>
              <strong>{label}</strong>
              <small>{desc}</small>
            </span>
          </button>
        ))}
      </div>
      {error && <p className="mt-warning">{error}</p>}
      {history &&
        outputs.map((v) => {
          const layer = v.layer as ReturnLayer
          return (
            <HistorySide
              key={layer}
              {...props}
              layer={layer}
              docs={docs}
              add={(doc) => list((ds) => [doc, ...ds.filter((x) => x.id !== doc.id)])}
              value={d.history[layer]}
              update={(h) => {
                const src = { ...d.history }
                if (h) src[layer] = h
                else delete src[layer]
                edit({ history: src })
              }}
            />
          )
        })}
      {d.mode === 'first' ? (
        <p className="mt-note">
          首次报送仍会检查{outputs.map((v) => layers[v.layer]).join('、')}。历史缺失不会被计为比对通过。
        </p>
      ) : (
        <small>如尚未拿到历史底稿，请等材料齐备后预检，不要将缺少材料标为首次报送。</small>
      )}
    </>
  )
}
