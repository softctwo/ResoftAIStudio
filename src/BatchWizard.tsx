import { compound } from './trigger-fields'
import { useAccess } from './Access'
import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ArrowRightLeft,
  Check,
  CircleAlert,
  FileSpreadsheet,
  FileUp,
  FolderOpen,
  Info,
  Layers3,
  LockKeyhole,
  Plus,
  RefreshCw,
  ScanText,
  Sparkles,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { api, formatTime } from './domain'
import { parseRows } from './DataGrid'
import { COL_PAGE, colRange } from './columnWindow'
import { ColPager } from './ColPager'
import {
  batchApi,
  blankConfig,
  blankPair,
  blankSource,
  infer,
  label,
  sameCol,
  sides,
  sizes,
  TEXT_MAX_MB,
  sourceFor,
  uploadFile,
  type Batch,
  type BatchPreset,
  type Config,
  type Material,
  type Pair,
  type Rule,
  type Sample,
  type Side,
  type Source,
} from './batch'
import { BatchFiling, filingReady } from './BatchFiling'

type Samples = Partial<Record<Side, Sample>>
type StartProps = {
  preset?: BatchPreset
  project: string
  actor: string
  copy?: Batch
  parent?: Batch
  files?: File[]
  close: () => void
  started: (id: string) => void
}
const fileAccept = '.csv,.tsv,.txt,.xlsx'
const delimiterOptions: [[string, string], ...[string, string][]] = [
  [',', '逗号'],
  ['\t', '制表符'],
  ['|', '竖线'],
  [';', '分号'],
]
import { boundOptions, bound } from './rule-order'
import { BoundField } from './BoundField'
import { TriggerEditor } from './TriggerEditor'
const ops: Record<string, [string, string]> = {
  required: ['非空', ''],
  unique: ['唯一', ''],
  unique_with: ['组合唯一', '机构号|币种'],
  money: ['金额格式', ''],
  nonnegative: ['非负金额', ''],
  enum: ['枚举', '正常|关注'],
  is: ['固定值', 'CNY'],
  date: ['日期 YYYY-MM-DD', ''],
  date8: ['日期 YYYYMMDD', ''],
  range: ['数值区间', '0|100'],
  length: ['最大长度', '32'],
  equal: ['字段相等', '另一列名'],
  ...boundOptions,
  not_after: ['日期不晚于', '到期日'],
  blank: ['禁填', ''],
  blank_when: ['条件禁填', '状态=01|02&类型=A!核销=Y'],
  required_if: ['条件必填', '类型=A'],
  required_when: ['组合条件必填', '状态=01|02&类型=A!核销=Y'],
  sum: ['分项加总', '本金|利息'],
}
function Col({
  headers,
  value,
  onChange,
  title,
  placeholder = '选择字段',
}: {
  headers: string[]
  value: string
  onChange: (v: string) => void
  title: string
  placeholder?: string
}) {
  return (
    <select
      aria-label={title}
      title={value || title}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">{placeholder}</option>
      {!!value && !headers.includes(value) && <option value={value}>缺少 · {value}</option>}
      {headers.map((h) => (
        <option key={h}>{h}</option>
      ))}
    </select>
  )
}

export function MaterialSide({
  caption,
  pickOnly,
  ordinal,
  project,
  side,
  docs,
  selected,
  pick,
  ready,
  sample,
  uploaded,
  locked,
  initial,
  loading,
}: {
  caption?: string
  pickOnly?: boolean
  ordinal?: number
  project: string
  side: Side
  docs: Material[]
  selected: Source
  pick: (s: Source) => void
  ready: (s?: Sample) => void
  sample?: Sample
  uploaded: (m: Material) => void
  locked?: boolean
  initial?: File
  loading: (b: boolean) => void
}) {
  const doc = docs.find((d) => d.id === selected.id)
  const [drag, setDrag] = useState(false)
  const [choose, browse] = useState(false)
  const [percentage, progress] = useState(-1)
  const [error, fail] = useState('')
  const [colPage, setColPage] = useState(0)
  const picker = useRef<HTMLInputElement>(null)
  const uploading = percentage >= 0
  function set(v: Partial<Source>) {
    pick({ ...selected, ...v })
  }
  async function upload(f?: File) {
    if (!f || uploading || locked || pickOnly) return
    loading(true)
    progress(0)
    fail('')
    browse(false)
    try {
      const item = await uploadFile(project, f, progress)
      uploaded(item)
      pick(sourceFor(item))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      progress(-1)
      loading(false)
    }
  }
  const used = useRef(false)
  useEffect(() => {
    if (initial && !used.current) {
      used.current = true
      void upload(initial)
    }
  }, [initial])
  useEffect(() => {
    if (!selected.id) return
    let active = true
    fail('')
    batchApi<Sample>(project, 'preview', { source: selected })
      .then((res) => {
        if (active) ready(res)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project, selected.id, selected.delimiter, selected.header, selected.sheet])
  return (
    <div className="bw-side">
      <div className="bw-side-head">
        <h3>
          <span>{ordinal || (side === 'left' ? 'A' : 'B')}</span>
          {caption || (side === 'left' ? '本次数据' : '核对基准')}
        </h3>
        {locked ? (
          <small>
            <LockKeyhole size={13} /> 已锁定
          </small>
        ) : (
          <button type="button" className="link" onClick={() => browse(!choose)}>
            <FolderOpen size={15} />
            {choose ? '收起材料' : '项目材料'} · {docs.length}
          </button>
        )}
      </div>
      {choose && (
        <select
          className="bw-source-list"
          aria-label={(caption || label(side)) + '项目材料'}
          onChange={(e) => {
            const item = docs.find((d) => d.id === e.target.value)
            if (item) {
              pick(sourceFor(item))
              browse(false)
            }
          }}
          value={selected.id}
        >
          <option value="">从已上传的文件中选择</option>
          {docs.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name} · {formatTime(d.created)} · {d.sha.slice(0, 6)}
            </option>
          ))}
        </select>
      )}
      <input
        hidden
        ref={picker}
        type="file"
        accept={fileAccept}
        aria-label={'上传' + (caption || label(side)) + '材料'}
        onChange={(e) => {
          void upload(e.target.files?.[0])
          e.target.value = ''
        }}
      />
      {!doc && pickOnly ? (
        <small>请从已有项目材料中选择，上传需要核对与联调权限。</small>
      ) : !doc || uploading ? (
        <button
          type="button"
          className={'bw-drop ' + (drag ? 'over' : '')}
          disabled={uploading || locked}
          onDragOver={(e) => {
            e.preventDefault()
            setDrag(true)
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDrag(false)
            void upload(e.dataTransfer.files[0])
          }}
          onClick={() => picker.current?.click()}
        >
          {uploading ? (
            <>
              <Spinner />
              <b>{percentage < 100 ? '正在上传 ' + percentage + '%' : '正在校验材料…'}</b>
            </>
          ) : (
            <>
              <FileUp size={28} />
              <b>拖入或选择{caption || label(side)}文件</b>
              <small>CSV / TSV / TXT ≤ {TEXT_MAX_MB} MB · XLSX ≤ 16 MB</small>
            </>
          )}
        </button>
      ) : (
        <>
          <div className="bw-picked">
            <FileSpreadsheet size={24} />
            <div>
              <strong title={doc.name}>{doc.name}</strong>
              <small>
                {sizes(doc.size)} · {doc.format === 'xlsx' ? 'Excel' : doc.encoding.toUpperCase()} ·{' '}
                {doc.sha.slice(0, 10)}
              </small>
            </div>
            {!locked && (
              <button
                aria-label={'移除' + (caption || label(side)) + '材料'}
                className="icon-btn"
                onClick={() => {
                  pick(blankSource())
                  fail('')
                }}
              >
                <X size={16} />
              </button>
            )}
          </div>
          <div className="bw-selectors">
            {doc.format === 'xlsx' ? (
              <label>
                工作表
                <select
                  disabled={locked}
                  value={selected.sheet}
                  onChange={(e) =>
                    set({
                      sheet: e.target.value,
                      header: doc.sheets.find((s) => s.name === e.target.value)?.header || 1,
                    })
                  }
                >
                  {doc.sheets.map((s) => (
                    <option key={s.name}>{s.name}</option>
                  ))}
                </select>
              </label>
            ) : (
              <label>
                分隔符
                <select
                  disabled={locked}
                  value={selected.delimiter}
                  onChange={(e) => set({ delimiter: e.target.value })}
                >
                  {delimiterOptions.map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label>
              表头行号
              <input
                type="number"
                value={selected.header || ''}
                min={1}
                max={100}
                disabled={locked}
                onChange={(e) => set({ header: Number(e.target.value) })}
              />
            </label>
          </div>
          {sample ? (
            <>
              <small>
                {sample.headers.length} 列 · 预览前 {sample.rows.length} 条记录
              </small>
              <div className="bw-sample">
                <table>
                  <thead>
                    <tr>
                      <th>行</th>
                      {sample.headers.slice(colRange(sample.headers.length, colPage).start, colRange(sample.headers.length, colPage).end).map((x) => (
                        <th key={x}>{x}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {sample.rows.map((r) => (
                      <tr key={r.line}>
                        <td>{r.line}</td>
                        {r.values
                          .slice(colRange(sample.headers.length, colPage).start, colRange(sample.headers.length, colPage).end)
                          .map((v, i) => (
                          <td key={i} title={v}>
                            {v || '∅'}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <ColPager
                count={sample.headers.length}
                page={colPage}
                size={COL_PAGE}
                onPage={setColPage}
              />
            </>
          ) : (
            !error && (
              <small>
                <Spinner /> 正在读取预览
              </small>
            )
          )}
          {doc.warnings.map((w) => (
            <small key={w}>{w}</small>
          ))}
        </>
      )}
      {error && (
        <div className="bw-error" role="alert">
          {error}
        </div>
      )}
    </div>
  )
}

function repeated(values: Pair[], title: string) {
  for (const side of sides) {
    const previous = new Map<string, number>()
    for (const [i, pair] of values.entries()) {
      const name = pair[side]
      if (!name) continue
      const at = previous.get(name)
      if (at)
        return (
          label(side) +
          title +
          '第 ' +
          at +
          ' 和第 ' +
          (i + 1) +
          ' 项都选择了 ' +
          name +
          '，请更换或移除重复项'
        )
      previous.set(name, i + 1)
    }
  }
  return ''
}

function PairEditor({
  kind,
  title,
  cfg,
  set,
  samples,
}: {
  kind: 'keys' | 'groups' | 'fields'
  title: string
  cfg: Config
  set: (v: Partial<Config>) => void
  samples: Samples
}) {
  const values = cfg[kind]
  const conflict = repeated(values, title)
  const put = (v: Pair[]) => set({ [kind]: v })
  const minimum = kind === 'keys' || (kind === 'groups' && cfg.mode === 'total') ? 1 : 0
  return (
    <div className="bw-pair-group">
      {conflict && (
        <div className="bw-error" role="status">
          {conflict}
        </div>
      )}
      {values.map((v, i) => (
        <div className="bw-pair" key={i}>
          <span>
            {title} {i + 1}
          </span>
          {sides.map((side, index) => (
            <div className="bw-pair-col" key={side}>
              {index === 1 && <ArrowRight size={14} />}
              <Col
                headers={samples[side]?.headers || []}
                value={v[side]}
                title={label(side) + title + (i + 1)}
                onChange={(value) =>
                  put(
                    values.map((a, j) =>
                      j === i
                        ? {
                            ...a,
                            [side]: value,
                            ...(side === 'left' && !a.right
                              ? { right: sameCol(value, samples.right?.headers || []) }
                              : {}),
                          }
                        : a,
                    ),
                  )
                }
              />
            </div>
          ))}
          <button
            className="icon-btn"
            title={'移除' + title}
            disabled={values.length <= minimum}
            onClick={() => put(values.filter((_, j) => i !== j))}
          >
            <Trash2 size={15} />
          </button>
        </div>
      ))}
      <button
        className="link"
        onClick={() => put([...values, blankPair()])}
        disabled={values.length >= { keys: 10, groups: 8, fields: 12 }[kind]}
      >
        <Plus size={14} />
        添加{title}
      </button>
    </div>
  )
}

type RulePack = { id: string; title: string; rules: string; version: number; status: string }
function Rules({
  project,
  headers,
  cfg,
  set,
}: {
  project: string
  headers: string[]
  cfg: Config
  set: (v: Partial<Config>) => void
}) {
  const [library, entries] = useState<RulePack[]>([])
  const [error, fail] = useState('')
  useEffect(() => {
    api<RulePack[]>('knowledge', { project, op: 'list' })
      .then((items) => entries(items.filter((r) => r.rules && r.status === '已发布')))
      .catch((e) => fail(e.message))
  }, [project])
  function apply(data: string, ref = '') {
    try {
      const [names, ...records] = parseRows(data).rows
      if (
        !names ||
        !records.length ||
        ['id', 'field', 'check', 'arg', 'message'].some((k) => !names.includes(k))
      )
        throw Error('规则表需包含 id、field、check、arg、message 列')
      const rows = records.map((values) => {
        const read = (k: string) => values[names.indexOf(k)]?.trim() || ''
        const op = read('check')
        if (!Object.hasOwn(ops, op)) throw Error('不支持的规则类型 ' + op)
        return {
          id: read('id'),
          field: read('field'),
          check: op,
          arg: read('arg'),
          message: read('message'),
          reference: ref || read('reference'),
          severity: read('severity'),
        }
      })
      if (cfg.rules.length + rows.length > 50) throw Error('附加规则最多 50 条')
      set({ rules: [...cfg.rules, ...rows] })
      fail('')
    } catch (e) {
      fail((e as Error).message)
    }
  }
  function add() {
    let n = cfg.rules.length + 1
    while (cfg.rules.some((r) => r.id === 'R' + n)) n++
    set({
      rules: [
        ...cfg.rules,
        {
          id: 'R' + n,
          field: cfg.value.left,
          check: 'required',
          arg: '',
          message: '字段必填',
          reference: '',
          severity: '中',
        },
      ],
    })
  }
  return (
    <div className="bw-rules">
      <div className="bw-actions">
        <h3>附加质量规则 · {cfg.rules.length} / 50</h3>
        <div className="rp-buttons">
          {library.length > 0 && (
            <select
              aria-label="从交付经验库复用"
              value=""
              onChange={(e) => {
                const v = library.find((x) => x.id === e.target.value)
                if (v) apply(v.rules, v.title + ' V' + v.version)
              }}
            >
              <option value="">复用公司规则</option>
              {library.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title} V{p.version}
                </option>
              ))}
            </select>
          )}
          <label className="secondary bw-upload">
            <Upload size={14} />
            导入规则
            <input
              hidden
              type="file"
              accept=".csv"
              onChange={async (e) => {
                const f = e.target.files?.[0]
                e.target.value = ''
                if (!f) return
                if (f.size > 500000) return fail('规则 CSV 最大 500 KB')
                try {
                  apply(await f.text())
                } catch {
                  fail('未能读取规则文件')
                }
              }}
            />
          </label>
          <button className="secondary" onClick={add} disabled={cfg.rules.length >= 50}>
            <Plus size={14} />
            添加规则
          </button>
        </div>
      </div>
      <small>
        按本次文件执行。CSV 需有 id、field、check、arg、message 五列，可追加 reference 和 severity。
      </small>
      {error && <div className="bw-error">{error}</div>}
      {cfg.rules.map((r, i) => {
        function patch(v: Partial<Rule>) {
          set({ rules: cfg.rules.map((a, j) => (j === i ? { ...a, ...v } : a)) })
        }
        return (
          <div className="bw-rule" key={i}>
            <label>
              规则编号
              <input maxLength={50} value={r.id} onChange={(e) => patch({ id: e.target.value })} />
            </label>
            <label>
              字段
              <Col
                title={'规则字段' + (i + 1)}
                headers={headers}
                value={r.field}
                onChange={(field) => patch({ field })}
              />
            </label>
            <label>
              检查方式
              <select
                value={r.check}
                onChange={(e) =>
                  patch({ check: e.target.value, arg: '', message: ops[e.target.value][0] + '检查' })
                }
              >
                {Object.entries(ops).map(([k, [v]]) => (
                  <option value={k} key={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <div className="te-arg">
              <label>
                参数
                {bound(r.check) ? (
                  <BoundField
                    name="参数"
                    target={r.field}
                    kind={r.check}
                    fields={headers}
                    value={r.arg}
                    change={(arg) => patch({ arg })}
                  />
                ) : (
                  <input
                    maxLength={compound(r.check) ? 256 : 400}
                    value={r.arg}
                    placeholder={ops[r.check]?.[1] || '无需填写'}
                    disabled={!ops[r.check]?.[1]}
                    onChange={(e) => patch({ arg: e.target.value })}
                  />
                )}
              </label>
              {compound(r.check) && (
                <TriggerEditor
                  prohibited={r.check === 'blank_when'}
                  target={r.field}
                  headers={headers}
                  value={r.arg}
                  change={(arg) => patch({ arg })}
                />
              )}
            </div>
            <label>
              规则说明
              <input maxLength={250} value={r.message} onChange={(e) => patch({ message: e.target.value })} />
            </label>
            <button
              className="icon-btn"
              aria-label={'删除规则' + (i + 1)}
              onClick={() => set({ rules: cfg.rules.filter((_, j) => i !== j) })}
            >
              <Trash2 size={15} />
            </button>
            {r.reference && <small>依据 · {r.reference}</small>}
          </div>
        )
      })}
    </div>
  )
}

function verify(cfg: Config, samples: Samples) {
  if (!samples.left || !samples.right) throw Error('请先确认两侧材料预览')
  if (!cfg.name.trim() || !cfg.date) throw Error('请填写批次名称和报送日期')
  if (cfg.mode === 'detail' && !cfg.keys.length) throw Error('明细核对至少需要一组业务主键')
  if (cfg.mode === 'total' && !cfg.groups.length) throw Error('汇总核对至少需要一组汇总维度')
  const conflict =
    repeated(cfg.keys, '业务主键') || repeated(cfg.groups, '汇总维度') || repeated(cfg.fields, '比对属性')
  if (conflict) throw Error(conflict)
  for (const side of sides) {
    const headers = samples[side]!.headers
    if (
      [cfg.value, ...cfg.keys, ...cfg.groups, ...cfg.fields].some((p) => !headers.includes(p[side])) ||
      (cfg.dates[side] && !headers.includes(cfg.dates[side]))
    )
      throw Error('请补全' + label(side) + '字段，或删除不需要的空白配对')
  }
}
export function BatchWizard({ project, actor, parent, copy, files, preset, close, started }: StartProps) {
  const access = useAccess()
  const [step, next] = useState(0)
  const [cfg, update] = useState<Config>(
    parent
      ? { ...parent.config, left: preset ? sourceFor(preset.left) : blankSource() }
      : copy
        ? { ...copy.config, name: copy.name + ' · 副本' }
        : preset
          ? {
              ...blankConfig(),
              date: preset.date,
              name: preset.name,
              left: sourceFor(preset.left),
              right: preset.right ? sourceFor(preset.right) : blankSource(),
            }
          : blankConfig(),
  )
  const [docs, setDocs] = useState<Material[]>(
    copy || parent
      ? [...Object.values((copy || parent)!.docs), ...(preset ? [preset.left] : [])]
      : preset
        ? [preset.left, ...(preset.right ? [preset.right] : [])]
        : [],
  )
  const [samples, setSamples] = useState<Samples>({})
  const [loading, track] = useState<Partial<Record<Side, boolean>>>({})
  const [busy, wait] = useState(false)
  const [user, who] = useState(actor)
  const [error, fail] = useState('')
  const [confirmed, ack] = useState(false)
  const [guessed, flag] = useState(!!copy || !!parent)
  const locked = busy || !!loading.left || !!loading.right
  useEffect(() => {
    let active = true
    batchApi<{ items: Material[] }>(project, 'materials')
      .then((r) => {
        if (active) setDocs((v) => [...v.filter((x) => !r.items.some((d) => d.id === x.id)), ...r.items])
      })
      .catch((e) => fail(e.message))
    return () => {
      active = false
    }
  }, [project])
  const set = (v: Partial<Config>) => {
    fail('')
    ack(false)
    update((old) => ({ ...old, ...v }))
  }
  const doc = (s: Side) => docs.find((d) => d.id === cfg[s].id)
  const title = parent ? '导入复测' : copy ? '复用批次口径' : '新建交付批次'
  const fromEtl =
    cfg.mode === 'detail' && cfg.left.header === 1 && cfg.left.delimiter === ','
      ? doc('left')?.etlKeys
      : undefined
  const etlKeys = fromEtl?.length ? fromEtl : undefined
  const differentKeys =
    !!etlKeys && (cfg.keys.length !== etlKeys.length || cfg.keys.some((k, i) => k.left !== etlKeys[i]))
  function identify() {
    if (!samples.left || !samples.right) return
    const inferred = infer(samples.left, samples.right, cfg.mode)
    if (etlKeys) {
      const right = samples.right.headers
      inferred.keys =
        etlKeys.length <= 10
          ? etlKeys.map((left) => ({
              left,
              right: right.find((h) => h.toLowerCase() === left.toLowerCase()) || '',
            }))
          : [{ left: '', right: '' }]
      const day = doc('left')?.etlDate
      if (day) inferred.date = day
    }
    set(inferred)
    flag(true)
  }
  function advance() {
    try {
      if (!step) {
        if (!samples.left || !samples.right) throw Error('请先上传或选择两份材料，检查表头与预览')
        if (cfg.left.id === cfg.right.id && cfg.left.sheet === cfg.right.sheet)
          throw Error('请使用独立的两份数据或两张工作表')
        if (!cfg.name.trim())
          set({
            name:
              doc('left')!
                .name.replace(/\.[^.]+$/, '')
                .slice(0, 80) +
              ' · ' +
              cfg.scheme +
              '核对',
          })
        if (!guessed) identify()
        if (parent) {
          verify(cfg, samples)
          next(2)
        } else next(1)
      } else if (step === 1) {
        verify(cfg, samples)
        next(2)
      } else return void submit()
      fail('')
    } catch (e) {
      fail((e as Error).message)
    }
  }
  async function submit() {
    if (!confirmed) return fail('请先确认核对范围、金额单位和日期')
    if (!user.trim()) return fail('请填写经办人')
    if (!parent) {
      const missing = filingReady(cfg)
      if (missing) return fail(missing)
    }
    if (cfg.rules.some((r) => !samples.left?.headers.includes(r.field)))
      return fail('部分规则字段不存在，请重新选择本次字段')
    wait(true)
    fail('')
    try {
      const res = await batchApi<{ id: string }>(
        project,
        'submit',
        parent ? { parent: parent.id, left: cfg.left, actor: user } : { config: cfg, actor: user },
      )
      started(res.id)
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  const names = parent ? ['更换本次材料', '确认复测'] : ['导入材料', '配置口径', '规则与确认']
  return (
    <Overlay
      size="bw-dialog"
      title={
        <>
          <Layers3 size={20} />
          {title}
        </>
      }
      onClose={() => {
        if (!locked) close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="bw-error">
              {error}
            </div>
          )}
          <button
            className="secondary"
            disabled={locked}
            onClick={() => {
              fail('')
              step ? next(parent ? 0 : step - 1) : close()
            }}
          >
            {step > 0 && <ArrowLeft size={15} />}
            {step ? '上一步' : '取消'}
          </button>
          <button className="primary" disabled={locked} onClick={advance}>
            {busy ? <Spinner /> : step === 2 ? <ScanText size={16} /> : null}
            {step === 2 ? '开始核对' : '下一步'}
            {step !== 2 && <ArrowRight size={15} />}
          </button>
        </>
      }
    >
      <div className="bw">
        <div className="bw-steps">
          {names.map((s, i) => {
            const n = parent && i === 1 ? 2 : i
            return (
              <div key={s} className={step === n ? 'active' : step > n ? 'done' : ''}>
                <b>{step > n ? <Check size={14} /> : i + 1}</b>
                {s}
              </div>
            )
          })}
        </div>
        {step === 0 && (
          <>
            {parent ? (
              <div className="bw-note">
                <LockKeyhole size={16} />
                复测沿用 {parent.name} V{parent.revision}{' '}
                的报送日、基准、字段、单位和规则。请提交修复后的本次数据。
              </div>
            ) : (
              <div className="bw-basics">
                <label>
                  批次名称
                  <input
                    maxLength={96}
                    value={cfg.name}
                    placeholder="留空时按文件名生成"
                    onChange={(e) => set({ name: e.target.value })}
                  />
                </label>
                <label>
                  核对场景
                  <select value={cfg.scheme} onChange={(e) => set({ scheme: e.target.value })}>
                    {['历史报送', '跨制度', '双轨并行'].map((v) => (
                      <option key={v}>{v}</option>
                    ))}
                  </select>
                </label>
                <label>
                  数据粒度
                  <select
                    value={cfg.mode}
                    onChange={(e) => {
                      const mode = e.target.value as Config['mode']
                      set({ mode, keys: mode === 'detail' ? [blankPair()] : [], fields: [] })
                      flag(false)
                    }}
                  >
                    <option value="detail">逐笔明细 + 汇总</option>
                    <option value="total">汇总对汇总 / 明细</option>
                  </select>
                </label>
              </div>
            )}
            {!parent && <BatchFiling project={project} value={cfg} onChange={(filing) => set(filing)} />}
            <div className="bw-sides">
              {sides.map((side) => (
                <MaterialSide
                  key={side}
                  project={project}
                  side={side}
                  docs={docs}
                  locked={!!parent && side === 'right'}
                  selected={cfg[side]}
                  initial={files?.[side === 'left' ? 0 : 1]}
                  pick={(source) => {
                    if (JSON.stringify(source) === JSON.stringify(cfg[side])) return
                    setSamples((v) => ({ ...v, [side]: undefined }))
                    set({ [side]: source })
                    if (!copy && !parent) flag(false)
                  }}
                  ready={(v) => setSamples((old) => ({ ...old, [side]: v }))}
                  sample={samples[side]}
                  uploaded={(m) => setDocs((old) => [m, ...old.filter((d) => d.id !== m.id)])}
                  loading={(v) => track((old) => ({ ...old, [side]: v }))}
                />
              ))}
            </div>
            {!parent && samples.left && samples.right && (
              <button
                className="link bw-swap"
                onClick={() => {
                  set({ left: cfg.right, right: cfg.left })
                  setSamples({ left: samples.right, right: samples.left })
                  flag(false)
                }}
              >
                <ArrowRightLeft size={14} />
                交换两侧文件
              </button>
            )}
            <div className="bw-footnote">
              <Info size={14} />
              上传即保存在本项目材料库。未使用的文件可移除，已引用的材料保留用于复核。每侧文本最多 100
              万条，Excel 每表最多 25,000 行。
            </div>
          </>
        )}
        {step === 1 && (
          <>
            <div className="bw-actions">
              <div>
                <h3>字段配对</h3>
                <small>按中英文字段名自动匹配，请确认主键粒度和金额单位。</small>
              </div>
              <button className="secondary" onClick={identify}>
                <Sparkles size={15} />
                重新匹配
              </button>
            </div>
            {etlKeys && (
              <div className="bw-footnote em-pairs">
                <Info size={14} />
                <span>
                  联调主键　{etlKeys.join(' + ')}。
                  {etlKeys.length > 10
                    ? '超过 10 列上限，请另行确认可唯一定位的配对。'
                    : differentKeys
                      ? '当前配对已偏离联调主键，请复核粒度。'
                      : '已按原顺序带入，仅匹配同名列。请核实基准对应关系。'}
                </span>
              </div>
            )}
            <div className="bw-fields">
              <div className="bw-pair bw-captions">
                <span>核对口径</span>
                {sides.map((s) => (
                  <b title={doc(s)?.name} key={s}>
                    {label(s)} · {doc(s)?.name}
                  </b>
                ))}
              </div>
              {(['value', 'units', 'dates'] as const).map((kind, i) => (
                <div key={kind} className="bw-pair">
                  <span>{['金额字段', '原始单位', '报送日列'][i]}</span>
                  {sides.map((s, j) => (
                    <div className="bw-pair-col" key={s}>
                      {j === 1 && <ArrowRight size={14} />}
                      {kind === 'units' ? (
                        <select
                          aria-label={label(s) + '原始单位'}
                          value={cfg.units[s]}
                          onChange={(e) => set({ units: { ...cfg.units, [s]: e.target.value } })}
                        >
                          {['分', '元', '千元', '万元', '亿元'].map((v) => (
                            <option key={v}>{v}</option>
                          ))}
                        </select>
                      ) : (
                        <Col
                          title={label(s) + (kind === 'dates' ? '报送日列' : '金额字段')}
                          value={cfg[kind][s]}
                          headers={samples[s]?.headers || []}
                          placeholder={kind === 'dates' ? '无日期列，人工确认报送日' : '选择金额列'}
                          onChange={(v) => set({ [kind]: { ...cfg[kind], [s]: v } })}
                        />
                      )}
                    </div>
                  ))}
                </div>
              ))}
              {cfg.mode === 'detail' && (
                <PairEditor kind="keys" title="业务主键" cfg={cfg} set={set} samples={samples} />
              )}
              <PairEditor kind="groups" title="汇总维度" cfg={cfg} set={set} samples={samples} />
              {cfg.mode === 'detail' && (
                <PairEditor kind="fields" title="比对属性" cfg={cfg} set={set} samples={samples} />
              )}
            </div>
            <div className="bw-basics">
              <label>
                报送日期
                <input type="date" value={cfg.date} onChange={(e) => set({ date: e.target.value })} />
              </label>
              {cfg.mode === 'detail' && (
                <label>
                  逐笔容差（元）
                  <input
                    inputMode="decimal"
                    value={cfg.tolerance}
                    onChange={(e) => set({ tolerance: e.target.value })}
                  />
                </label>
              )}
              <label>
                汇总容差（元）
                <input
                  inputMode="decimal"
                  value={cfg.groupTolerance}
                  onChange={(e) => set({ groupTolerance: e.target.value })}
                />
              </label>
            </div>
            <div className="bw-footnote">
              <Info size={14} />
              业务主键按文本精确匹配并保留前导零。多币种需按币种分组。金额统一换算到元，差额为本次减基准。
            </div>
          </>
        )}
        {step === 2 && (
          <>
            <div className="bw-actions">
              <div>
                <h3>{cfg.name}</h3>
                <small>
                  {cfg.scheme} · {cfg.mode === 'detail' ? '逐笔明细 + 汇总' : '汇总核对'} · 报送日 {cfg.date}
                </small>
              </div>
              <label>
                经办人
                <input
                  disabled={access.team}
                  maxLength={40}
                  value={user}
                  onChange={(e) => who(e.target.value)}
                />
              </label>
            </div>
            <div className="bw-config-view">
              {sides.map((s) => (
                <div key={s}>
                  <b>
                    {label(s)} · {doc(s)?.name}
                  </b>
                  <small>
                    {cfg.value[s]}（{cfg.units[s]}） · {cfg.dates[s] || '人工指定报送日'}
                  </small>
                </div>
              ))}
              <p>
                业务主键 <b>{cfg.keys.map((x) => x.left).join(' + ') || '按汇总维度'}</b>　汇总维度{' '}
                <b>{cfg.groups.map((x) => x.left).join(' + ') || '全部记录'}</b>
              </p>
              <p>
                容差（元）　逐笔 {cfg.tolerance}　汇总 {cfg.groupTolerance}　比对属性 {cfg.fields.length} 对
              </p>
            </div>
            {parent ? (
              <div className="bw-note">
                <RefreshCw size={16} />
                已锁定 {cfg.rules.length} 条附加规则。复测会保留原有问题与历史记录，待人工确认后关闭。
              </div>
            ) : (
              <Rules project={project} cfg={cfg} headers={samples.left?.headers || []} set={set} />
            )}
            <div className="bw-footnote">
              <CircleAlert size={15} />
              系统会对全部记录执行检查，并在问题台账按主要差异、汇总及规则归类登记。
            </div>
            <label className="bw-check">
              <input type="checkbox" checked={confirmed} onChange={(e) => ack(e.target.checked)} />
              我已核实两侧材料的报送日期、取数范围、主键和金额单位
            </label>
          </>
        )}
      </div>
    </Overlay>
  )
}
