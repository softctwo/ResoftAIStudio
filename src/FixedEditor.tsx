import { useState } from 'react'
import { ArrowLeft, Check, FileSearch, Rows3, Copy } from 'lucide-react'
import { batchApi, label, type Side, type Material } from './batch'
import { Overlay, Spinner } from './common'
import { layout, where, pads, readSlots, units, type Codec, type Layout, type Spec } from './fixed'
import type { WireSource, Peek } from './wire'
import './fixed.css'

const sample =
  '字段名\t宽度\t空格处理\n机构号\t3\t原样\n借据号\t8\t右\n客户名\t10\t右\n本金分\t6\t左\n币种\t3\t原样\n报告日\t8\t原样'
export default function FixedEditor({
  project,
  side,
  doc,
  source,
  other,
  close,
  apply,
}: {
  project: string
  side: Side
  doc: Material
  source: WireSource
  other?: WireSource
  close: () => void
  apply: (result: WireSource) => void
}) {
  const [text, write] = useState(source.fixed ? layout(source.fixed) : '')
  const [first, begin] = useState(source.header || 1)
  const [fixed, edit] = useState<Layout>(source.fixed || { encoding: 'auto', unit: 'bytes', fields: [] })
  const [peek, preview] = useState<Peek>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [i, pick] = useState(0)
  const { fields, width, error: issue } = readSlots(text)
  function reset() {
    preview(undefined)
    fail('')
    pick(0)
  }
  function change(p: Partial<Layout>) {
    edit({ ...fixed, ...p })
    reset()
  }
  function reuse() {
    const v = other?.fixed
    if (!v) return
    write(layout(v))
    begin(other!.header)
    edit(v)
    reset()
  }
  function control(k: 'head' | 'tail', spec?: Spec) {
    change({ [k]: spec })
    if (k === 'head' && spec && first === 1) begin(2)
  }
  async function check() {
    if (busy) return
    wait(true)
    reset()
    try {
      const config = {
        ...source,
        header: first,
        method: 'fixed',
        fixed: { ...fixed, fields },
        names: [],
        sep: '',
        terminated: false,
      }
      preview(await batchApi<Peek>(project, 'wireInspect', { source: config }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const row = peek?.sample[i]
  return (
    <Overlay
      size="gs-window wf-pop"
      title={
        <>
          <Rows3 size={18} />
          {label(side)}报文 · 定长布局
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
          <small>
            {fields.length} 个字段　共 {width} {units[fixed.unit]} / 笔
          </small>
          <span className="wf-gap" />
          <button className="secondary" disabled={busy} onClick={close}>
            <ArrowLeft size={14} />
            取消
          </button>
          {!peek ? (
            <button disabled={busy || !!issue || !first} className="primary" onClick={() => void check()}>
              {busy ? <Spinner /> : <FileSearch size={14} />}试读定长报文
            </button>
          ) : (
            <button className="primary" onClick={() => apply(peek.source)}>
              <Check size={15} />
              采用定长布局
            </button>
          )}
        </>
      }
    >
      <div className="wf-form">
        <div className="wf-heading">
          <b>{doc.name}</b>
          <small>文件识别为 {doc.encoding.toUpperCase()}　·　列号从 1 开始，不含 BOM 和换行符</small>
          <span className="wf-gap" />
          {other?.method === 'fixed' && other.fixed && (
            <button disabled={busy} className="link" onClick={reuse}>
              <Copy size={14} />
              复制另一侧布局
            </button>
          )}
        </div>
        <fieldset disabled={busy} className="wf-split">
          <div className="wf-setup">
            <div className="wf-line">
              <label>
                宽度单位
                <select
                  value={fixed.unit}
                  onChange={(e) => change({ unit: e.target.value as Layout['unit'] })}
                >
                  <option value="bytes">字节</option>
                  <option value="chars">字符</option>
                </select>
              </label>
              <label>
                解码方式
                <select
                  value={fixed.encoding}
                  onChange={(e) => change({ encoding: e.target.value as Codec })}
                >
                  <option value="auto">自动识别</option>
                  <option value="utf-8">UTF-8</option>
                  <option value="gb18030">GB18030</option>
                  <option value="utf-16">UTF-16</option>
                </select>
              </label>
              <label>
                首笔所在行
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={first || ''}
                  onChange={(e) => {
                    begin(Number(e.target.value))
                    reset()
                  }}
                />
              </label>
            </div>
            <label>
              字段清单 · 从 Excel 粘贴两到三列
              <textarea
                spellCheck={false}
                rows={8}
                aria-label="定长字段清单"
                value={text}
                onChange={(e) => {
                  write(e.target.value)
                  reset()
                }}
                placeholder={sample}
              />
            </label>
            {text && issue && <div className="wm-warn">{issue}</div>}
            <small>
              每行填字段名、宽度和可选的空格处理方式，列间用制表符或逗号。填「左」或「右」只移除该侧半角空格。默认原样，保留前导零。
            </small>
            <div className="wf-rule">
              <b>文件控制记录</b>
              <small>可选 · 声明笔数只计明细</small>
            </div>
            {(['head', 'tail'] as const).map((k) => {
              const v = fixed[k]
              return (
                <div key={k} className="wf-control">
                  <label className="bw-check">
                    <input
                      type="checkbox"
                      checked={!!v}
                      onChange={(e) =>
                        control(
                          k,
                          e.target.checked
                            ? { prefix: k === 'head' ? 'H' : 'T', start: 10, width: 6, day: 2 }
                            : undefined,
                        )
                      }
                    />
                    校验{where[k]}
                    {k === 'head' ? '（第一行）' : '（最后一行）'}
                  </label>
                  {v && (
                    <div className="wf-line">
                      <label>
                        {where[k]}标记
                        <input
                          value={v.prefix}
                          maxLength={32}
                          onChange={(e) => control(k, { ...v, prefix: e.target.value })}
                        />
                      </label>
                      {(['start', 'width', 'day'] as const).map((n, i) => (
                        <label key={n}>
                          {['笔数起位', '笔数宽度', '日期起位'][i]}
                          <input
                            type="number"
                            aria-label={where[k] + ['笔数起位', '笔数宽度', '日期起位'][i]}
                            value={v[n] || ''}
                            placeholder={n === 'day' ? '可留空' : ''}
                            min={n === 'day' ? 0 : 1}
                            onChange={(e) => control(k, { ...v, [n]: Number(e.target.value) })}
                          />
                        </label>
                      ))}
                    </div>
                  )}
                </div>
              )
            })}
            {(fixed.head || fixed.tail) && (
              <small>
                例如 H20261130000002，H 为标记，日期从第 2 位起占 8 位，笔数从第 10 位起占 6
                位。不校验日期可清空起位。
              </small>
            )}
          </div>
          <div className="wf-slots">
            <div className="wf-heading">
              <b>字段位置</b>
              <small>{units[fixed.unit]} · 含首尾位</small>
              <span className="wf-gap" />
              {peek && (
                <select aria-label="试读样本" value={i} onChange={(e) => pick(Number(e.target.value))}>
                  {peek.sample.map((r, n) => (
                    <option key={n} value={n}>
                      原始行 {r.line}
                    </option>
                  ))}
                </select>
              )}
            </div>
            <div className="wf-list">
              <div>
                <div>
                  {['字段', '起止位', '宽度', '处理', '试读值'].map((x) => (
                    <span key={x}>{x}</span>
                  ))}
                </div>
                {fields.map((f, n) => (
                  <div key={n}>
                    <b>{f.name}</b>
                    <span>
                      {f.start} – {f.end}
                    </span>
                    <span>{f.width}</span>
                    <span>{pads[f.pad]}</span>
                    <code>{row ? JSON.stringify(row.values[n]) : '—'}</code>
                  </div>
                ))}
              </div>
              {!fields.length && (
                <p>录入字段清单后自动计算起止位置。试读可核对是否从错误的位置截取了汉字或标识。</p>
              )}
            </div>
            <div className="wf-tip">
              {peek
                ? '按 ' +
                  peek.source.fixed!.encoding.toUpperCase() +
                  ' 读取前 ' +
                  peek.sample.length +
                  ' 笔。显示处理后取值，单格预览最多 240 字。'
                : '请对照采集规范确认字段顺序、补齐方向和每笔宽度。'}{' '}
              正式运行将校验全部明细和已配置的控制记录。
            </div>
          </div>
        </fieldset>
      </div>
    </Overlay>
  )
}
