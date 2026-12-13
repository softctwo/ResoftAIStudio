import { useState } from 'react'
import { Sparkles, FileDown, ArrowLeft, Rows3, Database, ListChecks, ChevronRight } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { payload, type Session, type Call } from './meeting'
import { workbook } from './trial'
import './trial-seed.css'

type Row = {
  id: string
  field: string
  title: string
  focus: string
  note: string
  links: string[]
  refs: number[]
  changes: string[]
}
type Options = { day: string; limit: number; target: string; first: string }
type Seed = {
  token: string
  mode: string
  options: Options
  amount: number
  targets: { name: string; label: string }[]
  choices: { focus: string; possible: number; selected: number }[]
  warnings: string[]
  sources: { table: string; name: string; fields: string[][] }[]
  rows: Row[]
  inputs: { id: string; values: (string | null)[] }[][]
}
type Props = { project: string; session: Session; call: Call; model: boolean }

export default function TrialSeed(props: Props) {
  const [show, toggle] = useState(false)
  const { can } = useAccess()
  if (!can('analysis')) return null
  return (
    <>
      <button className="secondary tv-seed" onClick={() => toggle(true)}>
        <Sparkles size={15} />
        按取数设计造样例
      </button>
      {show && <Design {...props} close={() => toggle(false)} />}
    </>
  )
}

function Design({ project, session, call, model, close }: Props & { close: () => void }) {
  const { can } = useAccess()
  const [day, date] = useState('')
  const [limit, size] = useState(12)
  const [target, mark] = useState('')
  const [first, prefer] = useState('')
  const [seed, store] = useState<Seed>()
  const [busy, wait] = useState('')
  const [error, fail] = useState('')
  const [i, pick] = useState(0)
  const [j, choose] = useState(0)
  const active = seed?.rows[i]
  const origin = seed?.sources[j]
  const key = active && (j ? active.links[j - 1] : active.id)
  const record = seed?.inputs[j]?.find((t) => t.id === key)
  const emphasis = new Set(active?.changes.map((v) => v.toLowerCase()))
  const previewFields = origin?.fields
    .map((entry, n) => ({ n, entry, focus: emphasis.has((origin.table + '.' + entry[0]).toLowerCase()) }))
    .sort((a, b) => Number(b.focus) - Number(a.focus))
  const current =
    seed &&
    seed.options.day === day &&
    seed.options.limit === limit &&
    seed.options.target === target &&
    seed.options.first === first
  const payloadBase = payload(session)
  async function work(title: string, fn: () => Promise<void>) {
    if (busy) return
    fail('')
    wait(title)
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  function produce(model: boolean) {
    void work(model ? '正在核对候选场景' : '正在生成样例', async () => {
      const next = await call<Seed>('trialSeed', { ...payloadBase, day, limit, target, first, model })
      prefer(next.options.first)
      pick(0)
      choose(0)
      store(next)
    })
  }
  function download() {
    if (!current || !seed) return
    void work('正在准备工作簿', () =>
      workbook(
        project,
        'trialSeedFile',
        { ...payloadBase, ...seed.options, token: seed.token },
        '验算输入-' + session.analysis.target.table + '-' + day,
      ),
    )
  }
  return (
    <Overlay
      title={
        <>
          <Sparkles size={17} />
          生成验算输入 · {session.analysis.target.table}
        </>
      }
      size="tv-window ts-window"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="ts-error">
              {error}
            </div>
          )}
          {busy ? (
            <>
              <Spinner />
              {busy}
            </>
          ) : (
            <small>
              {seed && !current
                ? '条件已变，请重新生成后再下载。'
                : '仅预填合成输入。业务判断和目标预期保持空白。'}
            </small>
          )}
          <span className="ts-space" />
          <button disabled={!!busy} className="secondary" onClick={close}>
            <ArrowLeft size={14} />
            返回验算
          </button>
          {can('internal') && (
            <button className="primary" disabled={!current || !!busy} onClick={download}>
              <FileDown size={15} />
              下载待确认样例
            </button>
          )}
        </>
      }
    >
      <div className="ts-content">
        <div className="ts-title">
          <b>{session.analysis.target.label}</b>
          <small>访谈日 {session.analysis.source.day}　·　请另行指定报告日</small>
          <span className="ts-space" />
          {seed && <small>{seed.mode}</small>}
        </div>
        <div className="ts-options">
          <label>
            样例报告日
            <input type="date" value={day} disabled={!!busy} onChange={(e) => date(e.target.value)} />
          </label>
          <label>
            样例上限
            <input
              type="number"
              value={limit || ''}
              min={2}
              max={20}
              disabled={!!busy}
              onChange={(e) => size(Number(e.target.value))}
            />
          </label>
          {seed && (
            <>
              <label>
                优先字段
                <select value={target} disabled={!!busy} onChange={(e) => mark(e.target.value)}>
                  <option value="">全部字段</option>
                  {seed.targets.map((f) => (
                    <option key={f.name} value={f.name}>
                      {f.name} · {f.label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                优先场景
                <select value={first} disabled={!!busy} onChange={(e) => prefer(e.target.value)}>
                  <option value="">均衡覆盖</option>
                  {seed.choices.map((v) => (
                    <option key={v.focus} value={v.focus}>
                      {v.focus} · {v.possible} 项
                    </option>
                  ))}
                </select>
              </label>
            </>
          )}
          <div className="ts-title">
            <button
              className={seed ? 'secondary' : 'primary'}
              disabled={!!busy || !day || limit < 2 || limit > 20}
              onClick={() => produce(false)}
            >
              <Rows3 size={15} />
              {seed ? '重新生成' : '生成输入样例'}
            </button>
            {model && (
              <button
                className="link"
                disabled={!!busy || !day || limit < 2 || limit > 20}
                onClick={() => produce(true)}
              >
                <Sparkles size={14} />
                AI 选择侧重
              </button>
            )}
          </div>
        </div>
        {!seed ? (
          <div className="ts-empty">
            <ListChecks size={21} />
            <div>
              <b>先准备试算用的源记录</b>
              <p>
                根据筛选范围、关联方式、主键和转换规则生成最多 20
                组输入。优先保留基准行和能区分取数范围的反例。相关字段带回访谈段落。
              </p>
            </div>
            <Database size={21} />
            <div>
              <b>业务方独立核实</b>
              <p>
                逐笔确认是否纳入、排除或拦截。请业务方按独立依据填预期和确认人，再回到验算页面导入。合成值仅用于构造测试情形，需核实业务可达性、码值及类型。
              </p>
            </div>
            {model && (
              <small>
                模型只根据场景数量与结构统计推荐侧重。不会接收业务原话、项目名、字段名或样例内容。
              </small>
            )}
          </div>
        ) : !current ? (
          <div className="ts-muted">请点击「重新生成」核对新的样例安排。</div>
        ) : (
          active &&
          origin && (
            <>
              <div className="ts-title ts-metrics">
                <b>{seed.rows.length} 个场景</b>
                <span>{seed.sources.length} 张输入表</span>
                <span>{seed.amount} 个预填格</span>
                <span className="ts-space" />
                <small>{seed.targets.length} 个目标字段需独立验算</small>
              </div>
              {!!seed.warnings.length && (
                <div className="ts-warning">
                  {seed.warnings.map((v, i) => (
                    <div key={i}>{v}</div>
                  ))}
                </div>
              )}
              <div className="ts-layout">
                <div className="ts-cases">
                  {seed.rows.map((v, n) => (
                    <button
                      key={v.id}
                      aria-pressed={n === i}
                      onClick={() => {
                        pick(n)
                        choose(
                          Math.max(
                            0,
                            seed.sources.findIndex((s) => v.changes.some((c) => c.startsWith(s.table + '.'))),
                          ),
                        )
                      }}
                    >
                      <span>
                        {v.id}　{v.focus}
                      </span>
                      <b>{v.title}</b>
                      <ChevronRight size={14} />
                    </button>
                  ))}
                </div>
                <div className="ts-review">
                  <div className="ts-title">
                    <b>
                      {active.id} · {active.title}
                    </b>
                    <span className="ts-space" />
                    <small>待独立确认</small>
                  </div>
                  <p>{active.note}</p>
                  {active.refs.length > 0 && (
                    <div className="ts-quotes">
                      {active.refs.map((n) => (
                        <div key={n}>
                          <b>P{n}</b>
                          <span>{session.analysis.lines[n - 1]}</span>
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="ts-title ts-tabs">
                    {seed.sources.map((v, n) => (
                      <button key={v.name} aria-pressed={j === n} onClick={() => choose(n)}>
                        {v.table}　{n ? active.links[n - 1] || '未命中' : active.id}
                      </button>
                    ))}
                  </div>
                  {record ? (
                    <div className="ts-values" key={active.id + '-' + j}>
                      <div>
                        <div>
                          {['Excel 行', '物理字段', '含义', '源类型', '合成输入'].map((s) => (
                            <span key={s}>{s}</span>
                          ))}
                        </div>
                        {previewFields?.map(({ entry: [k, label, type], n, focus }) => (
                          <div className={focus ? 'focus' : ''} key={n}>
                            <span>{n + 3}</span>
                            <span>{k}</span>
                            <span>{label}</span>
                            <small>{type}</small>
                            <code>
                              {record.values[n] === null ? 'SQL NULL' : JSON.stringify(record.values[n])}
                            </code>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : (
                    <div className="ts-muted">本笔不配关联行，请核实未命中时主记录与替代值的处理。</div>
                  )}
                </div>
              </div>
              <small>
                表内均为合成值，OTHER 等占位文本表示条件以外的取值。核实后可在 Excel
                中修改，再填写业务判断、独立复算依据和预期值。
              </small>
            </>
          )
        )}
      </div>
    </Overlay>
  )
}
