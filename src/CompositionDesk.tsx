import { useMemo, useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  ChevronRight,
  Database,
  Download,
  GitMerge,
  KeyRound,
  ListPlus,
  PencilLine,
  Plus,
  ShieldCheck,
  Sigma,
  Trash2,
  TriangleAlert,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import type { Book } from './Mapping'
import { exportFile, type Plan } from './extract'
import './composition.css'

type Props = {
  book: Book
  project: string
  current: string
  date: string
  setDate: (v: string) => void
  work: (sheet: number, n?: number) => void
  update: (b: Book) => void
  select: (id: string) => void
  target: string
  scope?: Plan
  layout?: Record<string, string>
  error: string
  dirty: boolean
  version: number
  sample?: () => void
  navigate: (tab: string) => void
  archive: () => void
}
const LANES = '取数来源',
  TERMS = '字段组成'
type Kind = typeof LANES | typeof TERMS
type Row = { line: number; v: string[] }
type Edit = { kind: Kind; line: number; v: string[] }
type Physical = { system: string; table: string; columns: string[][] }
const units = ['分', '元', '千元', '万元', '亿元']
function rows(book: Book, kind: string) {
  return (book.sheets.find((s) => s.name === kind)?.rows.slice(1) || [])
    .map((v, i) => ({ line: i + 2, v: v.map((c) => c.trim()) }))
    .filter((r) => r.v.some(Boolean))
}
function lookup(items: Row[], alias: string) {
  return items.find((r) => r.v[1]?.toLowerCase() === alias?.toLowerCase())
}
function routes(source: Row[]) {
  const channels = new Map<string, Physical>()
  for (const { v } of source) {
    if (!v[0] || !v[1] || !v[2]) continue
    const key = v[0].toLowerCase() + '\0' + v[1].toLowerCase()
    if (!channels.has(key)) channels.set(key, { system: v[0], table: v[1], columns: [] })
    channels.get(key)!.columns.push(v)
  }
  return [...channels.values()]
}
const address = (sources: Physical[], source?: string[]) =>
  sources.find(
    (s) =>
      s.system.toLowerCase() === source?.[2]?.toLowerCase() &&
      s.table.toLowerCase() === source?.[3]?.toLowerCase(),
  )
function KeyInput({
  label,
  v,
  change,
  source,
}: {
  label: string
  v: string
  change: (v: string) => void
  source?: Physical
}) {
  const values = (v || '')
    .split(',')
    .map((a) => a.trim())
    .filter(Boolean)
  return (
    <div className="cp-key">
      <label>
        {label}
        <input
          aria-label={label}
          value={v || ''}
          placeholder="多列用英文逗号分隔"
          maxLength={1040}
          onChange={(e) => change(e.target.value)}
        />
      </label>
      <select
        value=""
        aria-label={'追加' + label}
        onChange={(e) => {
          if (e.target.value) change([...values, e.target.value].join(','))
        }}
      >
        <option value="">＋ 从字段目录追加</option>
        {source?.columns.map((c, i) => (
          <option
            key={i}
            value={c[2]}
            disabled={values.some((k) => k.toLowerCase() === c[2].toLowerCase()) || values.length >= 8}
          >
            {c[2]}　{c[3]}
          </option>
        ))}
      </select>
      {values.length > 0 && <small>{values.map((v, i) => String(i + 1) + ' · ' + v).join('　')}</small>}
    </div>
  )
}

function EditDialog({
  entry,
  sources,
  lanes,
  terms,
  fields,
  mappings,
  close,
  apply,
}: {
  entry: Edit
  sources: Physical[]
  lanes: Row[]
  terms: Row[]
  fields: Row[]
  mappings: Row[]
  close: () => void
  apply: (row: Edit, reset?: number) => void
}) {
  const { kind, line } = entry
  const [v, write] = useState(entry.v)
  const [confirm, agree] = useState(false)
  const lane = kind === LANES,
    alias = lane ? v[1] : v[2]
  const selected = lane ? v : lookup(lanes, alias)?.v
  const source = address(sources, selected)
  const master = address(sources, lanes.find((r) => r.v[4] === '主表')?.v)
  const main = selected?.[4] === '主表',
    detail = selected?.[4] === '明细',
    counting = !lane && v[4] === '计数'
  const duplicate =
    lane &&
    lanes.some(
      (r) =>
        r.line !== line &&
        (r.v[1].toLowerCase() === alias.trim().toLowerCase() || address(sources, r.v) === source),
    )
  const bound = lane && line > 0 && terms.some((t) => t.v[2]?.toLowerCase() === entry.v[1]?.toLowerCase())
  const refs = mappings.filter((m) => m.v[1] === v[1])
  const mapping = !lane && refs.length === 1 ? refs[0] : undefined
  const replaces = mapping?.v.slice(2, 12).some((s, i) => s && (i !== 3 || s !== '组合取值'))
  const evidence = lane ? 12 : 8
  const invalid =
    !source ||
    !v[evidence]?.trim() ||
    (lane
      ? !/^[a-z][a-z0-9_]{0,39}$/i.test(alias.trim()) ||
        duplicate ||
        !v[4] ||
        (!main && (!v[5] || !v[6] || !v[9] || !v[10])) ||
        (detail && !v[7])
      : !mapping || (!!replaces && !confirm) || (!counting && !v[3]) || !v[4] || !v[5] || !v[6] || !v[7])
  const patch = (values: Record<number, string>) => {
    write(Object.assign(v.slice(), values))
    agree(false)
  }
  const select = (i: number, label: string, values: string[], change = (s: string) => patch({ [i]: s })) => (
    <label>
      {label}
      <select aria-label={label} value={v[i] || ''} onChange={(e) => change(e.target.value)}>
        <option value="">请选择</option>
        {v[i] && !values.includes(v[i]) && (
          <option disabled value={v[i]}>
            {v[i]} · 需核实
          </option>
        )}
        {values.map((k, j) => (
          <option key={j} value={k}>
            {k}
          </option>
        ))}
      </select>
    </label>
  )
  return (
    <Overlay
      title={(line ? '编辑' : '新增') + (lane ? LANES : '组成项')}
      onClose={close}
      size="wide cp-dialog"
      footer={
        <>
          <button className="secondary" onClick={close}>
            取消
          </button>
          <button
            disabled={invalid}
            className="primary"
            onClick={() => apply({ kind, line, v: v.map((x) => x.trim()) }, mapping?.line)}
          >
            写入工作稿
          </button>
        </>
      }
    >
      <section className="cp-editor">
        {lane ? (
          <>
            <label>
              来源代号
              <input
                aria-label="来源代号"
                placeholder="如 CREDIT"
                maxLength={40}
                disabled={!!bound}
                value={v[1]}
                onChange={(e) => patch({ 1: e.target.value })}
              />
              {bound && <small>代号已被组成项引用</small>}
            </label>
            <label>
              源系统与物理表
              <select
                aria-label="源系统与物理表"
                value={source ? sources.indexOf(source) : ''}
                onChange={(e) => {
                  const s = e.target.value ? sources[Number(e.target.value)] : undefined
                  patch({ 2: s?.system || '', 3: s?.table || '', 5: '', 6: '', 7: '', 8: '', 11: '' })
                }}
              >
                <option value="">从源字段目录选择</option>
                {sources.map((s, i) => (
                  <option value={i} key={i}>
                    {s.system} / {s.table}（{s.columns.length} 列）
                  </option>
                ))}
              </select>
            </label>
            {duplicate && source && (
              <small className="cp-wide cp-warn">本场已有相同来源代号或系统和物理表。请修改后写入。</small>
            )}
            {select(4, '取数角色', ['主表', '属性', '明细'], (s) =>
              patch({
                4: s,
                7: '',
                9: s === '主表' ? '' : '拒绝',
                10: s === '主表' ? '' : '拒绝',
                11: '',
                5: s === '主表' ? '' : v[5],
                6: s === '主表' ? '' : v[6],
                8: s === '主表' ? '' : v[8],
              }),
            )}
            <div className="cp-explain">
              {main
                ? '每行确定一条应报记录。主键取自目标字段，过滤条件在取数场景登记。'
                : detail
                  ? '每笔流水须有唯一业务键。先按所有主键分组，再与主表关联。'
                  : '每个来源关联键只能命中一行，适合补充客户类型等属性。'}
            </div>
            {!main && (
              <>
                <KeyInput label="主表关联键" v={v[5]} change={(s) => patch({ 5: s })} source={master} />
                <KeyInput label="来源关联键" v={v[6]} change={(s) => patch({ 6: s })} source={source} />
                {detail && (
                  <>
                    <KeyInput label="流水唯一键" v={v[7]} change={(s) => patch({ 7: s })} source={source} />
                    <label>
                      跨源防重组
                      <input
                        value={v[11]}
                        maxLength={64}
                        placeholder="仅在多路共用业务编号时填写"
                        onChange={(e) => patch({ 11: e.target.value })}
                      />
                      <small>组内流水键需有相同语义与列顺序。空白仅做本路查重。</small>
                    </label>
                  </>
                )}
                <label className="cp-wide">
                  来源过滤条件
                  <input
                    value={v[8]}
                    placeholder="如 as_of = :date　留空表示全量"
                    onChange={(e) => patch({ 8: e.target.value })}
                  />
                </label>
                {select(9, '未命中处理', detail ? ['拒绝', '留空', '按零'] : ['拒绝', '留空'])}
                {select(10, '选外处理', ['拒绝', '登记'])}
                {v[9] === '按零' && (
                  <small className="cp-wide cp-warn">
                    只有经确认该渠道没有流水时可按零。实际流水金额为空、非法值或整份文件缺失都不能置零。
                  </small>
                )}
              </>
            )}
          </>
        ) : (
          <>
            <label>
              目标字段
              <select
                aria-label="目标字段"
                value={v[1]}
                disabled={!!line}
                onChange={(e) => patch({ 1: e.target.value })}
              >
                <option value="">请选择</option>
                {fields.map((f) => (
                  <option
                    key={f.line}
                    value={f.v[1]}
                    disabled={['1', 'Y', '主键'].includes(f.v[5]?.toUpperCase())}
                  >
                    {f.v[3]} · {f.v[2]}　{f.v[4]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              参与来源
              <select
                aria-label="参与来源"
                value={v[2]}
                onChange={(e) => {
                  const s = lookup(lanes, e.target.value)?.v
                  patch({ 2: e.target.value, 3: '', 4: s?.[4] === '明细' ? '求和' : '单值', 6: '', 7: '' })
                }}
              >
                <option value="">选择本场来源</option>
                {lanes.map((r) => (
                  <option key={r.line} value={r.v[1]}>
                    {r.v[1]} · {r.v[2]} / {r.v[3]}
                  </option>
                ))}
              </select>
            </label>
            {select(4, '计算方式', detail ? ['求和', '计数'] : ['单值'], (s) =>
              patch({ 4: s, 3: '', 6: s === '计数' ? '笔' : '', 7: s === '计数' ? '笔' : '' }),
            )}
            <label>
              源字段
              <select
                aria-label="源字段"
                value={v[3]}
                disabled={counting}
                onChange={(e) => patch({ 3: e.target.value })}
              >
                <option value="">{counting ? '按流水唯一键计数' : '请选择数值字段'}</option>
                {source?.columns.map((c, i) => (
                  <option key={i} value={c[2]}>
                    {c[2]} · {c[3]}　{c[4]}
                  </option>
                ))}
              </select>
            </label>
            <div className="cp-wide cp-trio">
              {select(5, '加减方向', ['加', '减'])}
              {select(6, '来源单位', counting ? ['笔'] : units)}
              {select(7, '目标单位', counting ? ['笔'] : units)}
            </div>
            {!mapping && v[1] && (
              <small className="cp-wide cp-warn">需在字段映射中保留一行对应的目标字段。</small>
            )}
            {mapping && (
              <div className="cp-wide cp-explain">
                同步将字段映射第 {mapping.line} 行的加工逻辑设为“组合取值”，保留访谈纪要与原表定位。
                {replaces && (
                  <label className="cp-ack">
                    <input type="checkbox" checked={confirm} onChange={(e) => agree(e.target.checked)} />
                    确认清除原来源、默认值、码表和行内关联（
                    {mapping.v.slice(2, 12).filter(Boolean).join(' / ')}）
                  </label>
                )}
              </div>
            )}
          </>
        )}
        <label className="cp-wide">
          核实依据
          <textarea
            rows={2}
            maxLength={600}
            placeholder={
              lane ? '填明范围、键、一对多关系和缺失处理的访谈依据' : '填明指标定义、单位、加减口径和访谈依据'
            }
            value={v[evidence]}
            onChange={(e) => patch({ [evidence]: e.target.value })}
          />
        </label>
      </section>
    </Overlay>
  )
}

export default function CompositionDesk({
  book,
  current,
  date,
  setDate,
  project,
  update,
  work,
  select,
  target,
  scope,
  layout,
  error,
  dirty,
  version,
  sample,
  navigate,
  archive,
}: Props) {
  const access = useAccess()
  const can = access.can('mapping')
  const [field, choose] = useState(target)
  const [editor, edit] = useState<Edit>()
  const [pending, remove] = useState<Edit>()
  const [warning, fail] = useState('')
  const [busy, wait] = useState(false)
  const scene = current.trim()
  const data = useMemo(() => {
    const scenes = rows(book, '取数场景')
    const tables = rows(book, '目标表目录')
    const active = scenes.find((s) => s.v[0] === scene)
    const table = tables.find((r) => r.v[0] === active?.v[1])
    const fields = rows(book, '目标字段').filter((r) => r.v[0] === active?.v[1])
    const from = (tab: string) => rows(book, tab).filter((r) => r.v[0] === scene)
    const lanes = from(LANES),
      terms = from(TERMS),
      mappings = from('字段映射')
    const combined = new Set([
      ...terms.map((r) => r.v[1]),
      ...mappings.filter((m) => m.v[5] === '组合取值').map((m) => m.v[1]),
    ])
    const targets = fields.filter((f) => combined.has(f.v[1]))
    const sources = routes(rows(book, '源字段目录'))
    return { scenes, active, table, fields, lanes, terms, mappings, targets, sources }
  }, [book, scene])
  const { scenes, active, table, fields, lanes, terms, mappings, targets, sources } = data
  const focused = targets.find((r) => r.v[1] === field) || targets[0]
  const entries = terms.filter((t) => t.v[1] === focused?.v[1])
  const mapping = mappings.find((r) => r.v[1] === focused?.v[1])
  const detail = lanes.filter((r) => r.v[4] === '明细')
  const ok = scope?.ready && scope.combined && !error
  const invalid = scope?.issues.filter((i) => i.severity === 'error') || []
  const locked = !!error && !scope
  const missingPair = (term: Row) => !targets.some((t) => t.v[1] === term.v[1])
  const feedback = error || warning
  function modify(kind: Kind, row?: Row) {
    if (!layout) return
    const v = Array<string>(layout[kind].split(' ').length).fill('')
    v[0] = scene
    if (row) row.v.slice(0, v.length).forEach((x, i) => (v[i] = x))
    else if (kind === LANES) {
      const main = !lanes.some((l) => l.v[4] === '主表')
      v[4] = main ? '主表' : '明细'
      if (!main) v[9] = v[10] = '拒绝'
    } else {
      v[1] = focused?.v[1] || ''
      v[5] = '加'
    }
    edit({ kind, line: row?.line || 0, v })
  }
  function apply(item: Edit, change?: number, cut = false) {
    if (!layout || !can) return
    const sheets = book.sheets.slice()
    for (const name of [LANES, TERMS]) {
      if (!sheets.some((s) => s.name === name))
        sheets.push({ name, headerRow: 1, rows: [layout[name].split(' ')] })
    }
    function put(name: string, line: number, values: string[]) {
      const index = sheets.findIndex((s) => s.name === name)
      const s = sheets[index],
        grid = s.rows.slice()
      if (line) grid[line - 1] = values
      else grid.push(values)
      sheets[index] = { ...s, rows: grid }
    }
    if (change) {
      const v = book.sheets[3].rows[change - 1].slice()
      for (let i = 2; i < 12; i++) v[i] = i === 5 ? '组合取值' : ''
      put('字段映射', change, v)
    }
    put(item.kind, item.line, cut ? Array<string>(layout[item.kind].split(' ').length).fill('') : item.v)
    if (!cut && item.kind === TERMS) choose(item.v[1])
    update({ ...book, sheets })
    edit(undefined)
    remove(undefined)
    fail('')
  }
  const at = (name: string, n = 1) => {
    const idx = book.sheets.findIndex((s) => s.name === name)
    if (idx >= 0) work(idx, n)
  }
  const controls = (kind: Kind, row: Row) => (
    <div className="cp-controls">
      <button title={kind + '第 ' + row.line + ' 行'} onClick={() => at(kind, row.line)}>
        {row.line}
        <ArrowUpRight size={13} />
      </button>
      {can && (
        <>
          <button title={'编辑' + kind + row.line} disabled={!layout} onClick={() => modify(kind, row)}>
            <PencilLine size={14} />
          </button>
          <button
            title={'移除' + kind + row.line}
            disabled={!layout}
            onClick={() => remove({ kind, ...row })}
          >
            <Trash2 size={14} />
          </button>
        </>
      )}
    </div>
  )
  async function download(which: 'composeLab' | 'composeTrialLab') {
    wait(true)
    fail('')
    try {
      await exportFile(project, which, {})
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const more =
    pending?.kind === LANES && terms.some((r) => r.v[2]?.toLowerCase() === pending.v[1]?.toLowerCase())
  const activeBook = !!(lanes.length || terms.length || targets.length)
  return (
    <section className="cp-layout">
      <div className="cp-head">
        <div className="cp-options">
          <select aria-label="组合取数场景" value={current} onChange={(ev) => select(ev.target.value)}>
            {scenes.length ? (
              scenes.map((s) => (
                <option key={s.line} value={s.v[0]}>
                  {s.v[0]} · {s.v[2]}
                </option>
              ))
            ) : (
              <option value="">暂无场景</option>
            )}
          </select>
          <label>
            数据日 <input type="date" value={date} onChange={(ev) => setDate(ev.target.value)} />
          </label>
        </div>
        <div className="cp-options">
          {sample && can && (
            <button className="link" onClick={sample}>
              <GitMerge size={14} />
              载入三路演练
            </button>
          )}
          <button
            className="secondary"
            disabled={busy}
            onClick={() => download('composeTrialLab')}
            title="含独立凭据、三路快照和历史本金"
          >
            <Download size={15} />
            下载试算练习
          </button>
          <button className="secondary" disabled={busy} onClick={() => download('composeLab')}>
            {busy ? <Spinner /> : <Download size={15} />}下载三路练习
          </button>
        </div>
      </div>
      <div className="cp-body">
        {feedback && (
          <div className="bw-error" role="alert">
            {feedback}　
            {locked &&
              ['取数来源', '字段组成']
                .filter((n) => book.sheets.some((s) => s.name === n))
                .map((n) => (
                  <button key={n} className="link" onClick={() => at(n)}>
                    检查{n}
                  </button>
                ))}
          </div>
        )}
        {!active ? (
          <div className="cp-start">
            <GitMerge size={29} />
            <h3>从一张目标表开始</h3>
            <p>
              先在字段设计建立报送接口，或导入已包含字段和场景的
              Mapping。三路演练包含客户清单、客户属性及三家系统的借据数据。
            </p>
            <button className="primary" onClick={() => navigate('字段设计')}>
              打开字段设计 <ArrowRight size={14} />
            </button>
          </div>
        ) : (
          <>
            <div className="cp-title">
              <div>
                <h3>
                  {table?.v[2] || active.v[1]} <span>{table?.v[1]}</span>
                </h3>
                <div className="cp-grain">
                  <KeyRound size={13} />
                  目标主键　
                  {fields
                    .filter((f) => /^(Y|1|主键)$/i.test(f.v[5]))
                    .map((f) => f.v[2])
                    .join(' · ') || '未指定'}{' '}
                  <button className="link" onClick={() => at('取数场景', active.line)}>
                    主表条件　{active.v[3] || '全量'}
                    <ArrowUpRight size={13} />
                  </button>
                </div>
              </div>
              <div className="cp-status">
                <span>{dirty ? '当前工作稿' : version ? 'V' + version : '初始模板'}</span>
                {activeBook &&
                  (ok ? (
                    <b>
                      <ShieldCheck size={15} />
                      结构检查通过
                    </b>
                  ) : scope ? (
                    <b className="cp-warn">
                      <TriangleAlert size={15} />
                      需核实 {scope.errors} 项
                    </b>
                  ) : (
                    !error && <Spinner />
                  ))}
              </div>
            </div>
            {!activeBook && (
              <div className="cp-intro">
                <b>多路明细如何汇成一行</b>
                <p>
                  以客户贷款余额为例，先指定应报客户清单，按需补充客户属性。再让信贷、小微贷和网贷各自按机构、客户、日期和币种汇总，核对借据是否重叠，最后换算并相加。
                </p>
                <small>
                  本场当前沿用普通映射。写入首个来源后，场内关联改由取数来源统一管理。已有行内关联需核实并手动迁移。单路直取或按业务范围分行的场景可沿用字段设计和多场景矩阵。
                </small>
              </div>
            )}
            <div className="cp-section-head">
              <h4>
                <Database size={16} />
                取数来源{' '}
                <span>
                  {lanes.length} 路 · {detail.length} 路明细
                </span>
              </h4>
              <div className="cp-controls">
                <button className="link" onClick={() => work(4)}>
                  源字段目录 <ArrowUpRight size={13} />
                </button>
                {can && (
                  <button
                    className="secondary"
                    disabled={!layout || !sources.length || lanes.length >= 24}
                    onClick={() => modify(LANES)}
                  >
                    <Plus size={14} />
                    新增来源
                  </button>
                )}
              </div>
            </div>
            {!lanes.length ? (
              <div className="cp-hint">
                {sources.length
                  ? '先新增唯一的主表，再登记属性或明细。'
                  : '请在源字段目录中登记系统、物理表、字段和类型。'}
              </div>
            ) : (
              <div className="cp-scroll">
                <table className="cp-route">
                  <thead>
                    <tr>
                      {[
                        '系统与物理表',
                        '角色',
                        '关联口径 / 流水唯一键',
                        '来源条件',
                        '未命中 / 选外',
                        '工作表行',
                      ].map((h) => (
                        <th key={h}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {lanes.map((r) => {
                      const v = r.v,
                        main = v[4] === '主表',
                        fact = v[4] === '明细'
                      return (
                        <tr key={r.line}>
                          <td>
                            <b>{v[2]}</b>
                            <small>
                              {v[1]} · {v[3]}
                            </small>
                          </td>
                          <td>
                            <span className={'cp-role ' + (main ? 'primary-source' : fact ? 'fact' : '')}>
                              {v[4]}
                            </span>
                          </td>
                          <td>
                            {main ? (
                              '每个目标主键一行'
                            ) : (
                              <>
                                {v[5]} <ArrowRight size={12} /> {v[6]}
                              </>
                            )}
                            {fact && (
                              <small>
                                流水　{v[7]} {v[11] ? ' · 防重组 ' + v[11] : ' · 仅本路查重'}
                              </small>
                            )}
                          </td>
                          <td>{(main ? active.v[3] : v[8]) || '全量'}</td>
                          <td>{main ? '—' : (v[9] || '待核') + ' / ' + (v[10] || '待核')}</td>
                          <td>{controls(LANES, r)}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <div className="cp-section-head">
              <h4>
                <Sigma size={17} />
                字段组成{' '}
                <span>
                  {targets.length} 个字段 · {terms.length} 项
                </span>
              </h4>
              {can && (
                <button
                  className="secondary"
                  disabled={!layout || !lanes.length || !fields.length || terms.length >= 256}
                  onClick={() => modify(TERMS)}
                >
                  <ListPlus size={15} />
                  新增组成项
                </button>
              )}
            </div>
            {!targets.length ? (
              <div className="cp-hint">
                需要加减、单位换算或按笔计数的字段在这里分项维护。主表和属性表的直取列继续由字段设计管理。
              </div>
            ) : (
              <div className="cp-split">
                <div className="cp-targets">
                  {targets.map((f) => (
                    <button
                      key={f.line}
                      aria-pressed={focused?.line === f.line}
                      onClick={() => choose(f.v[1])}
                    >
                      <div>
                        <b>{f.v[3] || f.v[1]}</b>
                        <small>
                          {f.v[2]} · {f.v[4]}
                        </small>
                      </div>
                      <ChevronRight size={15} />
                    </button>
                  ))}
                </div>
                <div className="cp-scene">
                  <div className="cp-equation">
                    <b>{focused?.v[2]}</b>
                    <span>=</span>
                    {entries.length ? (
                      entries.map(({ v, line }, i) => (
                        <span key={line}>
                          <em>{v[5] === '减' ? '−' : i ? '+' : ''}</em>
                          {v[2]} · {v[4]}
                          {v[3] && '(' + v[3] + ')'}
                        </span>
                      ))
                    ) : (
                      <span>请新增组成项</span>
                    )}
                    {mapping && (
                      <button className="link" onClick={() => work(3, mapping.line)}>
                        映射第 {mapping.line} 行 <ArrowUpRight size={13} />
                      </button>
                    )}
                  </div>
                  {!!entries.length && (
                    <div className="cp-scroll">
                      <table className="cp-parts">
                        <thead>
                          <tr>
                            {['取数口径', '加减', '单位换算', '核实依据', '工作表行'].map((h) => (
                              <th key={h}>{h}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {entries.map((r) => {
                            const v = r.v,
                              s = lookup(lanes, v[2])?.v
                            return (
                              <tr key={r.line}>
                                <td>
                                  <b>{s?.[2] || v[2]}</b>
                                  <small>{v[3] || v[4]}</small>
                                </td>
                                <td>{v[5]}</td>
                                <td>
                                  {v[6]} → {v[7]}
                                </td>
                                <td>{v[8]}</td>
                                <td>{controls(TERMS, r)}</td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>
            )}
            {terms.filter(missingPair).map((t) => (
              <div key={t.line} className="cp-issue">
                字段 {t.v[1]} 未在当前目标表登记。{controls(TERMS, t)}
              </div>
            ))}
            {activeBook &&
              invalid.map((i, n) => (
                <button key={n} className="cp-issue" onClick={() => at(i.sheet, i.rowNo)}>
                  <TriangleAlert size={15} />
                  <b>
                    {i.sheet} · 第 {i.rowNo} 行
                  </b>{' '}
                  {i.message} <ArrowUpRight size={14} />
                </button>
              ))}
          </>
        )}
      </div>
      {active && (
        <div className="cp-bottom">
          <span>
            {ok ? (
              <>
                <CheckCircle2 size={15} />
                整场 {scope?.total} 列可联调。数据及访谈口径仍需独立核实。
              </>
            ) : (
              '写入工作稿后可撤销。保存版本后才能在沙箱执行。'
            )}
          </span>
          <button className="link" onClick={() => navigate('字段设计')}>
            字段设计
          </button>
          {activeBook && (
            <button className="link" onClick={() => navigate('SQL 预览')}>
              查看 SQL
            </button>
          )}
          {dirty || !version ? (
            <button className="primary" disabled={!can} onClick={archive}>
              保存版本
            </button>
          ) : (
            <button className="primary" disabled={!ok} onClick={() => navigate('源表联调')}>
              源表联调
              <ArrowRight size={14} />
            </button>
          )}
        </div>
      )}
      {editor && (
        <EditDialog
          {...{ entry: editor, sources, lanes, terms, fields, mappings, close: () => edit(undefined), apply }}
        />
      )}
      {pending && (
        <Overlay
          title={'移除' + pending.kind + '第 ' + pending.line + ' 行'}
          onClose={() => remove(undefined)}
          footer={
            <>
              <button className="secondary" onClick={() => remove(undefined)}>
                取消
              </button>
              <button className="primary" disabled={more} onClick={() => apply(pending, undefined, true)}>
                确认移除
              </button>
            </>
          }
        >
          {more
            ? '仍有组成项引用此来源。请先调整引用。'
            : '将清空这条记录并保留原行位置。不会同时移除其他组成项或恢复单一来源，请重新核对字段映射。'}
        </Overlay>
      )}
    </section>
  )
}
