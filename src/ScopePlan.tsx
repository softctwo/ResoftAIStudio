import { useState, useRef } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Copy,
  Download,
  FileSpreadsheet,
  History,
  Plus,
  Trash2,
  Upload,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { toFile } from './meeting'
import {
  type Desk,
  type Preview,
  type Plan,
  scopeDownload,
  scopeAPI,
  changeSummary,
  spec,
  empty,
} from './reportScope'

const fields = [
  ['regime', '制度', 40],
  ['code', '报表或接口编号', 60],
  ['title', '报表或接口名称', 120],
  ['unit', '机构或口径', 90],
  ['owner', '负责人', 40],
  ['due', '计划完成日', 10],
] as const

function Changes({ value, labels }: { value: Pick<Preview, 'changes'>; labels: Record<string, string> }) {
  const [q, filter] = useState('')
  const found = value.changes.filter((c) =>
    [c.kind, c.row.regime, c.row.title, c.row.owner, c.row.code, c.row.unit]
      .join(' ')
      .toLowerCase()
      .includes(q.toLowerCase()),
  )
  return (
    <>
      <div className="sr-line">
        <b>版本差异 · {found.length}</b>
        <input placeholder="筛选报表或变更类型" value={q} onChange={(e) => filter(e.target.value)} />
      </div>
      <div className="sr-changes">
        {found.length === 0 ? (
          <p>没有匹配的变更</p>
        ) : (
          found.map((c, i) => (
            <article key={i}>
              <div className="sr-line">
                <span
                  className={
                    'sr-tag ' + (c.kind === '移出' ? 'bad' : c.kind === '口径调整' ? 'warn' : 'wait')
                  }
                >
                  {c.kind}
                </span>
                <b>
                  {c.row.regime}　{c.row.code} · {c.row.title}
                </b>
                <small>{c.row.unit}</small>
              </div>
              {c.before && c.fields.length ? (
                <>
                  {fields
                    .filter(([, k]) => c.fields.includes(k))
                    .map(([k, name]) => (
                      <p key={k}>
                        {name}　{c.before![k]} → <b>{c.row[k]}</b>
                      </p>
                    ))}
                  {c.fields.includes('适用环节') && (
                    <p>
                      适用环节　{c.before.stages.map((s) => labels[s]).join('、')} →{' '}
                      <b>{c.row.stages.map((s) => labels[s]).join('、')}</b>
                    </p>
                  )}
                  {c.fields.includes('不适用说明') && (
                    <p>
                      不适用说明　{c.before.note || '无'} → <b>{c.row.note || '无'}</b>
                    </p>
                  )}
                </>
              ) : (
                <>
                  <p>
                    {c.row.owner}　{c.row.due}　{c.row.stages.map((s) => labels[s]).join('、')}
                  </p>
                  {c.row.note && <p>不适用说明　{c.row.note}</p>}
                </>
              )}
            </article>
          ))
        )}
      </div>
    </>
  )
}

export function PlanVersions({ desk: d }: { desk: Desk }) {
  const [prev, set] = useState<Preview & { number: number }>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  async function open(number: number) {
    try {
      fail('')
      wait(true)
      set(await scopeAPI<Preview & { number: number }>(d, 'Archived', { number }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay title={'清单版本 · ' + d.data.date} size="sr-modal" onClose={d.close}>
      <div className="bw sr-editor">
        {d.data.versions.map((v) => (
          <div className="sr-history" key={v.version}>
            <div className="sr-line">
              <History size={15} />
              <b>
                V{v.version} · {v.n} 张
              </b>
              <span>{changeSummary(v.summary)}</span>
              <small>
                {v.actor} · {formatTime(v.created)}
              </small>
              <button
                className="link"
                disabled={busy}
                onClick={() => (prev?.number === v.version ? set(undefined) : open(v.version))}
              >
                {prev?.number === v.version ? '收起变更' : '查看变更'}
              </button>
            </div>
            <p>{v.note}</p>
            <small className="sr-hash">SHA-256　{v.digest}</small>
            {prev?.number === v.version && <Changes value={prev} labels={d.data.labels} />}
          </div>
        ))}
        {error && (
          <div className="bw-error" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}

export default function ScopePlan({ desk: d, edit }: { desk: Desk; edit?: number }) {
  const a = useAccess()
  const { data } = d
  const source = useRef<HTMLInputElement>(null)
  const [rows, list] = useState<Plan[]>(() => (data.rows.length ? data.rows.map(spec) : [empty(data)]))
  const [at, pick] = useState(edit || 0)
  const [q, filter] = useState('')
  const [from, copyFrom] = useState(data.periods.find((p) => p.period !== data.date)?.period || '')
  const [busy, wait] = useState('')
  const [error, fail] = useState('')
  const [prev, set] = useState<Preview>()
  const [note, write] = useState('')
  const [who, name] = useState(d.actor)
  const [confirmed, agree] = useState(false)
  const [remove, omit] = useState(false)
  const [mode, method] = useState<'manual' | 'import' | 'reuse'>('manual')
  const current = rows[at]
  const matches = rows
    .map((r, i) => ({ r, i }))
    .filter(({ r }) =>
      [r.code, r.title, r.unit, r.owner].join(' ').toLowerCase().includes(q.trim().toLowerCase()),
    )
  function change(v: Partial<Plan>) {
    list((old) => old.map((r, i) => (i === at ? { ...r, ...v } : r)))
    fail('')
  }
  function add(clone = false) {
    filter('')
    pick(rows.length)
    list([...rows, clone ? { ...current, code: '', title: '' } : empty(data)])
  }
  function drop() {
    list(rows.filter((_, i) => i !== at))
    pick(Math.max(0, at - 1))
    filter('')
  }
  async function execute(t: string, f: () => Promise<void>) {
    wait(t)
    fail('')
    try {
      await f()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  function preview(body?: object, f?: File) {
    void execute('核实变更', async () => {
      const result = await scopeAPI<Preview>(d, 'Preview', f ? { source: await toFile(f) } : body || { rows })
      if (!result.changes.length) throw Error('与当前清单一致，没有要发布的变更')
      list(result.rows.map(spec))
      pick(0)
      filter('')
      set(result)
      agree(false)
      omit(false)
    })
  }
  function publish() {
    if (!prev) return
    void execute('保存版本', async () => {
      const r = await scopeAPI<{ version: number }>(d, 'Publish', {
        rows,
        stamp: prev.digest,
        note,
        actor: who,
        confirmed,
        remove,
      })
      d.refresh('已发布报表范围 V' + r.version)
    })
  }
  const back = () => {
    method('manual')
    set(undefined)
    fail('')
  }
  return (
    <Overlay
      title={(prev ? '核对范围变更' : '维护报表范围') + ' · ' + data.date}
      size="sr-modal"
      onClose={() => {
        if (!busy) d.close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="sr-error">
              {error}
            </div>
          )}
          <button disabled={!!busy} className="secondary" onClick={prev ? back : d.close}>
            {prev ? (
              <>
                <ArrowLeft size={14} />
                继续编辑
              </>
            ) : (
              '取消'
            )}
          </button>
          {prev ? (
            <button
              disabled={
                !!busy || !confirmed || !who.trim() || !note.trim() || (!!prev.summary['移出'] && !remove)
              }
              className="primary"
              onClick={publish}
            >
              <Check size={15} />
              发布范围 V{data.version + 1}
            </button>
          ) : mode === 'manual' ? (
            <button disabled={!!busy} className="primary" onClick={() => preview()}>
              预览范围变更
              <ArrowRight size={15} />
            </button>
          ) : null}
          {busy && <Spinner />}
        </>
      }
    >
      <div className="bw sr-editor">
        {prev ? (
          <>
            <div className="sr-banner">
              <b>
                V{data.version} → V{data.version + 1}　共 {rows.length} 张
              </b>
              <span>{changeSummary(prev.summary)}</span>
            </div>
            <Changes value={prev} labels={data.labels} />
            <p>只改负责人或计划日可保留核验。更改口径或重新加入已移出的报表，需要重新关联与复核。</p>
            <div className="sr-publish">
              <label>
                经办人
                <input value={who} maxLength={40} disabled={a.team} onChange={(e) => name(e.target.value)} />
              </label>
              <label>
                清单来源和调整依据
                <input
                  placeholder="填写确认范围的纪要编号或变更记录"
                  value={note}
                  maxLength={400}
                  onChange={(e) => write(e.target.value)}
                />
              </label>
            </div>
            {!!prev.summary['移出'] && (
              <label className="bw-check sr-alert">
                <input type="checkbox" checked={remove} onChange={(e) => omit(e.target.checked)} />
                已单独确认移出 {prev.summary['移出']} 张表，历史记录仍保留。
              </label>
            )}
            <label className="bw-check">
              <input type="checkbox" checked={confirmed} onChange={(e) => agree(e.target.checked)} />
              已核实本期完整清单、各环节适用性及负责人。
            </label>
          </>
        ) : (
          <>
            <div className="sr-tabs">
              {(['manual', 'import', 'reuse'] as const).map((k, i) => (
                <button
                  key={k}
                  aria-pressed={mode === k}
                  onClick={() => {
                    method(k)
                    fail('')
                  }}
                  disabled={!!busy}
                >
                  {['在线维护', '导入清单', '复用往期'][i]}
                </button>
              ))}
            </div>
            {mode === 'manual' ? (
              <div className="sr-split">
                <div className="sr-catalog">
                  <input
                    value={q}
                    placeholder={'筛选 ' + rows.length + ' 张报表'}
                    onChange={(e) => filter(e.target.value)}
                  />
                  <div>
                    {matches.map(({ r, i }) => (
                      <button key={i} aria-pressed={i === at} onClick={() => pick(i)}>
                        <b>
                          {r.code || '新增报表'}　{r.title}
                        </b>
                        <small>{[r.regime, r.unit, r.owner].filter(Boolean).join(' · ') || '待填写'}</small>
                      </button>
                    ))}
                  </div>
                  <button className="secondary" disabled={rows.length >= 2000} onClick={() => add()}>
                    <Plus size={14} />
                    新增报表
                  </button>
                </div>
                <div className="sr-config">
                  <div className="sr-line">
                    <b>第 {at + 1} 张</b>
                    <small>制度、编号和机构口径共同定位</small>
                    <button disabled={rows.length >= 2000} className="link" onClick={() => add(true)}>
                      <Copy size={14} />
                      复制
                    </button>
                    <button className="link" disabled={rows.length === 1} onClick={drop}>
                      <Trash2 size={13} />
                      移出
                    </button>
                  </div>
                  <div className="sr-fields">
                    {fields.map(([k, label, max]) => (
                      <label key={k}>
                        {label}
                        <input
                          type={k === 'due' ? 'date' : 'text'}
                          value={current[k]}
                          maxLength={max}
                          onChange={(e) => change({ [k]: e.target.value })}
                          placeholder={
                            {
                              regime: '填写制度名称',
                              unit: '机构号或汇总口径',
                              owner: '牵头人',
                              code: '保留原编号',
                              title: '填报对象名称',
                              due: '',
                            }[k]
                          }
                        />
                      </label>
                    ))}
                  </div>
                  <div className="sr-line">
                    <b>适用环节 · {current.stages.length}</b>
                    <button className="link" onClick={() => change({ stages: Object.keys(data.labels) })}>
                      全选
                    </button>
                    <button className="link" onClick={() => change({ stages: [] })}>
                      清空
                    </button>
                  </div>
                  <div className="sr-stages">
                    {Object.entries(data.labels).map(([k, v]) => (
                      <label key={k} className="bw-check">
                        <input
                          type="checkbox"
                          checked={current.stages.includes(k)}
                          onChange={(e) =>
                            change({
                              stages: e.target.checked
                                ? [...current.stages, k]
                                : current.stages.filter((i) => i !== k),
                            })
                          }
                        />
                        {v}
                      </label>
                    ))}
                  </div>
                  <label>
                    不适用说明{current.stages.length < Object.keys(data.labels).length ? ' · 必填' : ''}
                    <textarea
                      rows={2}
                      value={current.note}
                      maxLength={320}
                      onChange={(e) => change({ note: e.target.value })}
                      placeholder="说明未勾选环节的依据，不能用来跳过尚未完成的工作"
                    />
                  </label>
                </div>
              </div>
            ) : mode === 'import' ? (
              <div className="sr-load">
                <FileSpreadsheet size={28} />
                <b>按制度、报表和机构导入当期完整清单</b>
                <p>
                  使用模板的「报表范围」页或同表头 CSV。每个环节明确填适用或不适用，最多 2,000
                  行。导入后先核对差异，未包含的原有报表会列为移出。
                </p>
                <div className="sr-line">
                  <button
                    className="secondary"
                    disabled={!!busy}
                    onClick={() => execute('生成模板', () => scopeDownload(d.project, data, true, d.actor))}
                  >
                    <Download size={15} />
                    下载 Excel 模板
                  </button>
                  <button className="primary" disabled={!!busy} onClick={() => source.current?.click()}>
                    <Upload size={15} />
                    选择 Excel 或 CSV
                  </button>
                  <input
                    type="file"
                    hidden
                    aria-label="导入报表范围文件"
                    accept=".xlsx,.csv"
                    ref={source}
                    onChange={(e) => {
                      const f = e.target.files?.[0]
                      e.target.value = ''
                      if (f) preview(undefined, f)
                    }}
                  />
                </div>
              </div>
            ) : (
              <div className="sr-load">
                <Copy size={25} />
                <b>沿用范围与责任人，重新收集本期证据</b>
                <p>
                  计划日按两个报告日的天数差平移。预览后可继续编辑。往期的关联、核验结论和签认不随清单复制。
                </p>
                {from ? (
                  <div className="sr-line">
                    <select
                      aria-label="选择复用报告日"
                      value={from}
                      onChange={(e) => copyFrom(e.target.value)}
                    >
                      {data.periods
                        .filter((p) => p.period !== data.date)
                        .map((v) => (
                          <option value={v.period} key={v.period}>
                            {v.period} · V{v.version} · {v.n} 张
                          </option>
                        ))}
                    </select>
                    <button className="primary" disabled={!!busy} onClick={() => preview({ copy: from })}>
                      检查复用范围
                    </button>
                  </div>
                ) : (
                  <small>项目还没有其他报告期</small>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
