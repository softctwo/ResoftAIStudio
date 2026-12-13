import { useState } from 'react'
import { Download, FileSpreadsheet, Filter, Plus, RefreshCw, Trash2, Workflow } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { amount, batchApi, running, sides, label, type Batch } from './batch'
import {
  colLabel,
  download,
  type Source,
  type Options,
  type OriginProps,
  type Result,
} from './grid-breakdown'
import Contributions from './GridContributions'
import GridAxis from './GridAxis'
import './grid-breakdown.css'

type Clause = { id: string; raw: string }
function suggestion(s: Source, role: 'org' | 'currency') {
  const known = s.columns.filter((c) => c[role])
  return known.length === 1 ? known[0].id : ''
}
export default function GridBreakdown({ row, run, project, investigate, actor }: OriginProps) {
  const { can } = useAccess()
  const [visible, show] = useState(false)
  const [list, fill] = useState<Options>()
  const [detail, select] = useState('')
  const [org, assign] = useState('')
  const [currency, denominate] = useState('')
  const [conditions, edit] = useState<Clause[]>([])
  const [note, write] = useState('')
  const [agreed, ack] = useState(false)
  const [error, warn] = useState('')
  const [progress, wait] = useState('')
  const [out, result] = useState<Result>()
  const [axis, bulk] = useState(false)
  const sample = list?.example && row.key[2] === '02' && row.key[3] === 'A'
  const source = list?.items.find((v) => v.id === detail)
  const base = { id: run.id, k: row.k, actor }
  const args = {
    ...base,
    detail,
    note,
    org,
    currency,
    filters: conditions.map((x) => ({ id: x.id, values: x.raw.split('\n').filter((v) => v.trim()) })),
  }
  const busy = !!progress
  function choose(item?: Source, example = false) {
    select(item?.id || '')
    assign(item ? suggestion(item, 'org') : '')
    denominate(item ? suggestion(item, 'currency') : '')
    edit(example ? [{ id: 'g2', raw: '个人' }] : [])
    write(example ? '合成 EX01 个人贷款期末，按贷款类别筛选本机构人民币本金。' : '')
    ack(false)
    warn('')
    result(undefined)
  }
  async function attempt(text: string, fn: () => Promise<void>) {
    if (busy) return
    wait(text)
    warn('')
    try {
      await fn()
    } catch (e) {
      warn((e as Error).message)
    } finally {
      wait('')
    }
  }
  const load =
    (focus = detail, example = false) =>
    async () => {
      const options = await batchApi<Options>(project, 'gridMembers', base)
      fill(options)
      choose(
        options.items.find((x) => x.id === focus) ||
          (options.items.length === 1 ? options.items[0] : undefined),
        example,
      )
    }
  const demo = async () => {
    const { id } = await batchApi<{ id: string }>(project, 'gridSample', { ...base, confirmed: true })
    for (let n = 0; n < 50; n++) {
      const r = await batchApi<Batch>(project, 'detail', { id })
      if (!running(r)) {
        if (r.state !== 'ready') throw Error('配套明细核对未完成，请查看批次记录')
        return load(id, true)()
      }
      await new Promise((resolve) => setTimeout(resolve, 300))
    }
    throw Error('明细批次仍在处理，可稍后刷新列表')
  }
  if (!can('batch')) return null
  const leave = () => {
    if (!busy) show(false)
  }
  function field(
    role: 'org' | 'currency',
    title: string,
    match: string,
    value: string,
    update: (v: string) => void,
  ) {
    if (!source) return null
    const known = source.columns.filter((c) => c[role])
    return (
      <label>
        {title} · {match}
        <select value={value} onChange={(e) => update(e.target.value)}>
          <option value="">选择明细字段</option>
          {(known.length ? known : source.columns.filter((c) => !c.org && !c.currency)).map((c) => (
            <option key={c.id} value={c.id}>
              {colLabel(c)}
            </option>
          ))}
          {!known.length && <option value="file">两份文件全部属于 {match}</option>}
        </select>
      </label>
    )
  }
  const more =
    source?.columns.filter(
      (c) => ![org, currency, ...conditions.map((x) => x.id)].includes(c.id) && !c.currency,
    ) || []
  const invalid =
    !org || !currency || note.trim().length < 8 || conditions.some((c) => !c.id || !c.raw.trim()) || !agreed
  function change(i: number, x: Partial<Clause>) {
    edit(conditions.map((v, n) => (n === i ? { ...v, ...x } : v)))
  }
  return (
    <>
      <button
        className="secondary gi-open"
        onClick={() => {
          show(true)
          if (!list) void attempt('核实可用明细', load())
        }}
      >
        <Workflow size={15} />
        按明细复算指标
      </button>
      {visible && (
        <Overlay
          size="gi-modal"
          onClose={leave}
          title={
            <>
              <Workflow size={19} />
              指标复算
              <small>
                {run.name} · V{run.revision}
              </small>
            </>
          }
          footer={
            <>
              {error && (
                <div role="alert" className="gi-error">
                  {error}
                </div>
              )}
              {busy ? (
                <span>
                  <Spinner /> {progress}
                </span>
              ) : (
                <small>
                  {out ? '分解用于定位差异，结论需原始凭据核实' : '只读取所选版本，金额统一换算为元'}
                </small>
              )}
              <button className="secondary" disabled={busy} onClick={leave}>
                关闭
              </button>
              {!out && source && (
                <button className="secondary" disabled={busy || !org || !currency} onClick={() => bulk(true)}>
                  批量复算同列
                </button>
              )}
              {out ? (
                <>
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => {
                      result(undefined)
                      ack(false)
                      warn('')
                    }}
                  >
                    调整范围
                  </button>
                  {can('internal') && (
                    <button
                      className="primary"
                      disabled={busy}
                      onClick={() => attempt('逐笔复算并生成底稿', () => download(project, args, out.token))}
                    >
                      <Download size={15} />
                      导出内部底稿
                    </button>
                  )}
                </>
              ) : (
                source && (
                  <button
                    className="primary"
                    disabled={busy || invalid}
                    onClick={() =>
                      attempt('正在校验原件和复算明细', async () =>
                        result(await batchApi<Result>(project, 'gridExplain', args)),
                      )
                    }
                  >
                    开始复算
                  </button>
                )
              )}
            </>
          }
        >
          <div className="gi-title">
            <div>
              <b>{row.leftTitle || row.rightTitle || row.key[1]}</b>
              <small>
                {run.date}　{row.key.join(' / ')}　·　{run.scheme}
                {!!run.demo ? ' · 演练' : ''}
              </small>
            </div>
            <div>
              <small>本次 · {row.leftAddr}</small>
              <b>{amount(row.lv)}</b>
            </div>
            <div>
              <small>基准 · {row.rightAddr}</small>
              <b>{amount(row.rv)}</b>
            </div>
          </div>
          {out ? (
            <Contributions
              result={out}
              investigate={
                investigate
                  ? (ref) => {
                      show(false)
                      investigate(ref)
                    }
                  : undefined
              }
            />
          ) : (
            <fieldset className="gi-form" disabled={busy} onChange={() => ack(false)}>
              <div className="gi-caption">
                <b>选择明细或报文比对批次</b>
                <button className="link" onClick={() => attempt('刷新明细批次', load())}>
                  <RefreshCw size={14} />
                  刷新列表
                </button>
                {sample && (
                  <button className="secondary" onClick={() => attempt('创建并核对演练明细', demo)}>
                    <FileSpreadsheet size={15} />
                    创建配套明细演练
                  </button>
                )}
              </div>
              {list && !list.items.length && (
                <div className="gi-none">
                  暂无可用明细。请在「交付批次」完成同项目、同报送日、同核对场景的明细或报文比对。两侧需指定金额列，演练与项目数据分开核算。
                </div>
              )}
              {!!list?.items.length && (
                <select
                  value={detail}
                  aria-label="明细核对批次"
                  onChange={(e) => choose(list.items.find((s) => s.id === e.target.value))}
                >
                  <option value="">请选择一份已完成的明细核对</option>
                  {list.items.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} · V{s.revision} · {s.wire ? '报文' : '明细'} · {s.id.slice(0, 8)}
                    </option>
                  ))}
                </select>
              )}
              {source && (
                <>
                  <div className="gi-two">
                    {sides.map((s) => (
                      <div className="gi-source" key={s}>
                        <small>
                          {label(s)} · {source.materials[s]}
                        </small>
                        <b>
                          {source.value[s]}（{source.units[s]}）
                        </b>
                        <small>日期依据　{source.dates[s] || '请核对原件及期间声明'}</small>
                      </div>
                    ))}
                  </div>
                  <div className="gi-caption">
                    <b>界定可纳入该指标的记录</b>
                    <small>同列任一值，跨列全部满足</small>
                  </div>
                  <div className="gi-two">
                    {field('org', '机构', row.key[0], org, assign)}
                    {field('currency', '币种', row.key[4], currency, denominate)}
                  </div>
                  {conditions.map((c, i) => (
                    <div className="gi-clause" key={i}>
                      <select
                        aria-label={'筛选字段 ' + (i + 1)}
                        value={c.id}
                        onChange={(e) => change(i, { id: e.target.value, raw: '' })}
                      >
                        <option value="">选择业务字段</option>
                        {source.columns
                          .filter((x) => x.id === c.id || more.some((y) => y.id === x.id))
                          .map((x) => (
                            <option key={x.id} value={x.id}>
                              {colLabel(x)}
                            </option>
                          ))}
                      </select>
                      <textarea
                        aria-label={'纳入值 ' + (i + 1)}
                        rows={2}
                        placeholder="每行一个原值，保留前导零"
                        value={c.raw}
                        onChange={(e) => change(i, { raw: e.target.value })}
                      />
                      <button
                        aria-label="移除本列"
                        className="icon-btn"
                        onClick={() => {
                          edit(conditions.filter((_, n) => n !== i))
                          ack(false)
                        }}
                      >
                        <Trash2 size={16} />
                      </button>
                    </div>
                  ))}
                  <div className="gi-caption">
                    <button
                      className="link"
                      disabled={!more.length || conditions.length >= 8}
                      onClick={() => {
                        edit([...conditions, { id: '', raw: '' }])
                        ack(false)
                      }}
                    >
                      <Plus size={14} />
                      增加筛选列
                    </button>
                    <small>
                      <Filter size={13} />{' '}
                      {conditions.length
                        ? '按原批次存储的文本精确比对，每列最多 100 项'
                        : '未加其他条件，机构与币种范围内的全部记录将纳入'}
                    </small>
                  </div>
                  <label>
                    口径与范围依据
                    <input
                      maxLength={500}
                      value={note}
                      onChange={(e) => write(e.target.value)}
                      placeholder="填写期间、币种、机构范围和明细取数依据，至少 8 字"
                    />
                  </label>
                  <label className="gi-ack" onChange={(e) => e.stopPropagation()}>
                    <input type="checkbox" checked={agreed} onChange={(e) => ack(e.target.checked)} />
                    已核对报送期间、机构、币种、取数方向和可加总的业务粒度
                  </label>
                </>
              )}
            </fieldset>
          )}
        </Overlay>
      )}
      {axis && source && (
        <GridAxis
          project={project}
          row={row}
          source={source}
          base={args}
          close={() => bulk(false)}
          investigate={
            investigate
              ? (ref) => {
                  bulk(false)
                  show(false)
                  investigate(ref)
                }
              : undefined
          }
        />
      )}
    </>
  )
}
