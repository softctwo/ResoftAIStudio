import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { ListTree, Download, ChevronLeft, ChevronRight, CheckCircle2, ArrowRight } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { count } from './batch'
import { extract, exportFile, type RunDetail } from './extract'
import './extract-groups.css'
import './composition.css'

type Part = {
  row: number
  alias: string
  sign: number
  unit: string
  targetUnit: string
  column: string
  op: string
  system: string
  physical: string
  role: string
  keys: string[]
  foreign: string[]
  identity: string[]
  group: string
  where: string
  missing: string
  basis: string
  evidence: string
  name: string
  sha: string
  columnHeader: string
  sheet: string
  count: number
  subtotal: string | null
  status: string
}
type Proof = {
  run: string
  version: number
  date: string
  scene: string
  digest: string
  table: string
  sha: string
  demo: boolean
  keyNames: string[]
  record: number
  line: number
  key: string[]
  cell: { target: string; row: number; unit: string; value: string | null; parts: Part[]; count: number }
  targets: string[]
  part: number
  page: number
  size: number
  rows: { line: number; keys: string[]; raw: string; amount: string }[]
}
type Props = { project: string; run: string; record: number; field?: string }

export function Coverage({ run }: { run: RunDetail }) {
  const sources = run.summary.sources
  return (
    <>
      <div className="ex-grid">
        <table>
          <thead>
            <tr>
              {[
                '系统 / 物理表',
                '取数角色',
                '原件行数',
                '过滤后',
                '分组后',
                '命中结果',
                '未命中处理',
                '选外原行',
              ].map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sources.map((s, i) => (
              <tr key={i}>
                <td>
                  <b>{s.system}</b>
                  <small>
                    {s.physical} · {s.table}
                  </small>
                </td>
                <td>{s.role}</td>
                <td>{count(s.rows)}</td>
                <td>{s.selected == null ? '—' : count(s.selected)}</td>
                <td>{s.groups == null ? '—' : count(s.groups)}</td>
                <td>{s.groups == null ? '—' : count(s.matched)}</td>
                <td>
                  {i ? s.missing : '—'}
                  {i > 0 && s.groups != null && (
                    <small>{count((s.missingKey || 0) + (s.noMatch || 0))} 行</small>
                  )}
                </td>
                <td>
                  {!i || s.groups == null ? (
                    '—'
                  ) : (
                    <>
                      {s.extra} · {count(s.extraRows)} 行
                      {!!s.extraExamples?.length && (
                        <small>
                          原行 {s.extraExamples.join('、')}
                          {(s.extraRows || 0) > s.extraExamples.length ? ' 等' : ''}
                        </small>
                      )}
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <small className="ex-note">
        各来源先按各自条件筛选。分组后列包含选外记录，命中结果按主表输出行计数。选外指筛选后未关联到主表的来源记录，最多列出前
        8 个原行号。未执行显示为 —。
      </small>
    </>
  )
}

function Details({ project, run, record, field, close }: Props & { close: () => void }) {
  const access = useAccess()
  const [where, go] = useState({ target: field, part: 0, page: 1 })
  const [e, load] = useState<Proof>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(true)
  const [exporting, save] = useState(false)
  const [ack, check] = useState(false)
  const [retry, again] = useState(0)
  useEffect(() => {
    let active = true
    wait(true)
    fail('')
    extract<Proof>(project, 'composeProof', { id: run, record, ...where })
      .then((v) => {
        if (active) load(v)
      })
      .catch((err) => {
        if (active) {
          fail(err.message)
          load(undefined)
        }
      })
      .finally(() => {
        if (active) wait(false)
      })
    return () => {
      active = false
    }
  }, [project, run, record, where, retry])
  async function receive() {
    if (!e || !ack || busy || exporting) return
    save(true)
    fail('')
    try {
      await exportFile(project, 'composeFile', { id: run, record, target: e.cell.target })
    } catch (err) {
      fail((err as Error).message)
    } finally {
      save(false)
      check(false)
    }
  }
  const c = e?.cell
  const t = e && c?.parts[e.part]
  const pages = t && e ? Math.max(1, Math.ceil(t.count / e.size)) : 1
  const pending = busy || exporting
  const leave = () => {
    if (!exporting) close()
  }
  return (
    <Overlay
      title="字段组成与原行复算"
      size="results eg-box cp-proof"
      onClose={leave}
      footer={
        <>
          {access.can('internal') &&
            c &&
            (c.count <= 12000 ? (
              <>
                <label className="bw-check">
                  <input
                    type="checkbox"
                    checked={ack}
                    disabled={pending}
                    onChange={(v) => check(v.target.checked)}
                  />
                  已获准导出当前字段的项目明细
                </label>
                <button className="secondary" disabled={!ack || pending} onClick={receive}>
                  {exporting ? <Spinner /> : <Download size={14} />}复算底稿
                </button>
              </>
            ) : (
              <small>超过 12,000 项贡献，请分页核实</small>
            ))}
          <button className="primary" disabled={exporting} onClick={leave}>
            返回
          </button>
        </>
      }
    >
      <section className="eg-review" aria-busy={pending}>
        {error && (
          <div className="bw-error" role="alert">
            {error}{' '}
            <button className="link" disabled={pending} onClick={() => again((v) => v + 1)}>
              重新核实
            </button>
          </div>
        )}
        {!e && busy && (
          <div className="eg-row">
            <Spinner />
            正在核对工作簿、各路原件和执行证据…
          </div>
        )}
        {e && c && t && (
          <>
            <div className="eg-row cp-meta">
              <strong>{e.table}</strong>
              <small>
                {e.date} · {e.scene} · Mapping V{e.version} · 主表原行 {e.line} ·{' '}
                {e.demo ? '合成演练' : '项目内部'}
              </small>
              {busy && <Spinner />}
              <div className="eg-end">
                {e.key.map((v, i) => (
                  <span key={i}>
                    {e.keyNames[i]} <b>{v}</b>
                  </span>
                ))}
              </div>
            </div>
            <div className="cp-sum">
              <div>
                <small>字段映射　·　第 {c.row} 行</small>
                <select
                  aria-label="复算目标字段"
                  value={c.target}
                  disabled={pending}
                  onChange={(ev) => {
                    go({ target: ev.target.value, part: 0, page: 1 })
                    check(false)
                  }}
                >
                  {e.targets.map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </div>
              <div className="cp-calculation">
                {c.parts.map((s, i) => (
                  <span className="cp-num" key={i}>
                    {i > 0 && s.subtotal?.[0] !== '-' && <em>+</em>}
                    {s.subtotal ?? '留空'}
                  </span>
                ))}
                <ArrowRight size={16} />
                <strong className="cp-num">
                  {c.value ?? '留空'} {c.unit}
                </strong>
              </div>
              <span className="cp-verified">
                <CheckCircle2 size={15} />
                分项复算一致
              </span>
            </div>
            <div className="eg-scroll cp-lines">
              <table>
                <thead>
                  <tr>
                    {[
                      '来源 / 代号',
                      '计算方式',
                      '折算',
                      '原行数',
                      '小计（' + c.unit + '）',
                      '处理结果',
                      '字段组成',
                    ].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {c.parts.map((s, i) => (
                    <tr
                      key={i}
                      className={e.part === i ? 'eg-on' : ''}
                      onClick={() => !pending && go({ target: c.target, part: i, page: 1 })}
                    >
                      <td>
                        <button className="link" disabled={pending} aria-pressed={e.part === i}>
                          {s.system}
                          <ChevronRight size={13} />
                        </button>
                        <small>
                          {s.alias} · {s.physical}
                        </small>
                      </td>
                      <td>
                        {s.sign < 0 ? '减' : '加'} · {s.op}
                        <small>{s.column || '按流水计数'}</small>
                      </td>
                      <td>
                        {s.unit} → {s.targetUnit}
                      </td>
                      <td>{count(s.count)}</td>
                      <td>
                        <b className="cp-num">{s.subtotal ?? '留空'}</b>
                      </td>
                      <td className={s.count ? '' : 'eg-warn'}>{s.status}</td>
                      <td>第 {s.row} 行</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="eg-row">
              <h3>{t.system} · 逐笔贡献</h3>
              <small>
                {t.name} {t.sheet}　{t.columnHeader && '绑定列 ' + t.columnHeader}
              </small>
              <div className="ex-pager eg-end">
                <small>共 {count(t.count)} 行</small>
                <button
                  title="上一页"
                  disabled={pending || e.page <= 1}
                  onClick={() => go({ ...where, page: e.page - 1 })}
                >
                  <ChevronLeft size={15} />
                </button>
                {e.page} / {pages}
                <button
                  title="下一页"
                  disabled={pending || e.page >= pages}
                  onClick={() => go({ ...where, page: e.page + 1 })}
                >
                  <ChevronRight size={15} />
                </button>
              </div>
            </div>
            {e.rows.length ? (
              <div className="eg-scroll cp-lines">
                <table>
                  <thead>
                    <tr>
                      <th>原件行号</th>
                      {(t.identity.length ? t.identity : t.foreign).map((k) => (
                        <th key={k}>{k}</th>
                      ))}
                      <th>
                        {t.op === '计数' ? '计数' : '原值'}（{t.unit}）
                      </th>
                      <th>折算及方向后（{t.targetUnit}）</th>
                    </tr>
                  </thead>
                  <tbody>
                    {e.rows.map((r) => (
                      <tr key={r.line}>
                        <td>{r.line}</td>
                        {r.keys.map((k, i) => (
                          <td key={i}>{k}</td>
                        ))}
                        <td className="cp-num">{r.raw}</td>
                        <td>
                          <b className="cp-num">{r.amount}</b>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="eg-note">
                {t.status}。本组没有匹配的源记录。
                {t.missing === '按零'
                  ? '按业务约定将缺行计作 0，空金额仍需拦截。'
                  : '缺失分项会令整个组合字段留空。'}
              </div>
            )}
            <div className="cp-notes">
              <div>
                <b>分项依据</b>　{t.evidence}
              </div>
              <div>
                <b>来源依据</b>　{t.basis}
              </div>
            </div>
            <details>
              <summary>查看筛选条件、关联键与证据摘要</summary>
              <small>
                来源条件　{t.where || '全量'}　·　
                {t.keys.length ? t.keys.join(', ') + ' → ' + t.foreign.join(', ') : '主表'}　·　跨源防重组{' '}
                {t.group || '未设'}
              </small>
              <small>原件　{t.sha}</small>
              <small>工作簿　{e.digest}</small>
              <small>联调　{e.sha}</small>
            </details>
          </>
        )}
      </section>
    </Overlay>
  )
}
export function CompositionProof(props: Props) {
  const [open, show] = useState(false)
  return (
    <>
      <button className="link cp-proof-link" onClick={() => show(true)}>
        <ListTree size={14} />
        查看组成
      </button>
      {open && createPortal(<Details {...props} close={() => show(false)} />, document.body)}
    </>
  )
}
