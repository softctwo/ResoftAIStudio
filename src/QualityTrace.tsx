import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { ArrowDown, ArrowRight, Download, FileSearch, GitBranch, Layers3, ShieldCheck } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { CompositionProof } from './CompositionProof'
import { checks, downloadQa, qa, type CheckRule, type EvidenceSelection } from './quality'
import { QualityMoves } from './QualityMoves'
import './quality-trace.css'

type Bound = {
  table: string
  physical: string
  system: string
  field: string
  column: string
  role: string
  line: number | null
  value: string | null
  file: string
  sheet: string
  sha: string
  unused?: boolean
  length?: number
}
type Part = {
  alias: string
  system: string
  physical: string
  op: string
  columnHeader: string
  sign: number
  unit: string
  targetUnit: string
  movement?: string
  count: number
  subtotal: string | null
  status: string
  name: string
  sha: string
  row: number
}
type Path = {
  output: string
  name?: string
  note?: string
  sheet?: string
  row?: number
  rule?: string
  length?: number
  inputs?: Bound[]
  parts?: Part[]
}
type Round = {
  revision: number
  qualitySha: string
  qualityId: string
  file: string
  fileSha: string
  line: number
  origin: string
  outcome: string
  run: string
  etlSha: string
  seq: number
  pos: number
  table: string
  scene: string
  sceneName: string
  digest: string
  version: number
  where: string
  date: string
  keys: string[]
  key: string[]
  merge?: { id: string; sha: string; review: { actor: string; note: string } }
  assessment?: Record<string, string>
  fields: Record<string, Path>
}
type Field = { field: string; role: string; changes: string[] }
type Proof = {
  pairing: Record<string, string>
  rule: CheckRule
  keys: string[]
  key: string[]
  alerts: string[]
  stamp: string
  demo: boolean
  fields: Field[]
  previous: Round | null
  current: Round | null
  book?: {
    title: string
    revision: number
    day: string
    reference: string
    link: { ref: string; line: number; text: string; basis: string; page?: number; article?: string }
  }
}
type Props = { project: string; id: string; target: string; selection: EvidenceSelection }

function literal(value: string | null) {
  if (value === null) return '未匹配'
  if (!value) return '∅ 空串'
  return value.trim() !== value || /[\u0000-\u001f\u200b-\u200f\ufeff]/.test(value)
    ? JSON.stringify(value).replace(/[\u200b-\u200f\ufeff]/g, (c) => '\\u' + c.charCodeAt(0).toString(16))
    : value
}

function Value({ value, length }: { value: string | null; length?: number }) {
  return (
    <strong className="qt-literal">
      {literal(value)}
      {length && <small>共 {length} 字，当前只列前 600 字</small>}
    </strong>
  )
}
function BoundValue({ v }: { v: Bound }) {
  return (
    <div className="qt-source">
      <div>
        <b>{v.role}</b>{' '}
        <code>
          {v.table}.{v.field}
        </code>{' '}
        {v.column !== v.field && <span>绑定 {v.column}</span>}
      </div>
      {v.unused ? <span>本笔未使用备用值</span> : <Value value={v.value} length={v.length} />}
      <small>
        {[v.system, v.physical, v.file, v.sheet, v.line ? '原行 ' + v.line : '无匹配行']
          .filter(Boolean)
          .join(' · ')}
      </small>
    </div>
  )
}
function RoundPanel({
  project,
  title,
  s,
  field,
}: {
  project: string
  title: string
  s: Round
  field: string
}) {
  const m = s.fields[field]
  return (
    <article className="qt-round">
      <div className="qt-row qt-round-head">
        <b>
          {title} R{s.revision}
        </b>
        <span className={s.outcome === '命中' ? 'bad' : s.outcome.includes('未检查') ? 'held' : 'good'}>
          {s.outcome}
        </span>
        <small>{s.origin || '外部送测材料'}</small>
      </div>
      {s.origin && (
        <header>
          <span>
            {s.table} · V{s.version}
          </span>
          <strong>
            {s.scene} · {s.sceneName}
          </strong>
          <small>
            {s.date} · 场内第 {s.seq} 笔{s.merge ? ' · 合并第 ' + s.pos + ' 笔' : ''}
          </small>
        </header>
      )}
      {m.inputs?.map((v) => (
        <BoundValue v={v} key={v.role} />
      ))}
      {!!m.parts?.length && (
        <div className="qt-parts">
          <div className="qt-row">
            <b>分路核算</b>
            <CompositionProof project={project} run={s.run} record={s.seq} field={field} />
          </div>
          {m.parts.map((v) => (
            <div key={v.row} className={'qt-part' + (v.movement ? ' moved' : '')}>
              <span>
                <b>{v.system}</b> · {v.alias}
                <small>
                  {v.physical} {v.columnHeader} · 组成行 {v.row}
                </small>
              </span>
              <span>
                {v.count} 笔<small>{v.status}</small>
              </span>
              <strong>
                {v.subtotal ?? '∅'} {v.targetUnit}
                <small>
                  {v.sign === 1 ? '加' : '减'} · {v.op} {v.unit}
                </small>
              </strong>
              {v.movement && <em>{v.movement}</em>}
            </div>
          ))}
        </div>
      )}
      {s.origin ? (
        <div className="qt-step">
          <ArrowDown size={16} />
          <span>
            <b>{m.rule}</b> · {m.sheet} 第 {m.row} 行{m.note && <small>{m.note}</small>}
          </span>
        </div>
      ) : (
        <p className="qt-muted">只有质量底稿中的送测值，未关联联调来源。</p>
      )}
      <div className="qt-output">
        <span>
          {m.name || '送测值'} <code>{field}</code>
        </span>
        <Value value={m.output} length={m.length} />
        <small>
          {s.file} · 第 {s.line} 行
        </small>
        {s.assessment && Object.hasOwn(s.assessment, field) && (
          <b className="qt-verdict">{s.assessment[field]}</b>
        )}
      </div>
      <details className="qt-proof">
        <summary>定位依据与摘要</summary>
        <p>测试　{s.qualityId}</p>
        <code>{s.qualitySha}</code>
        <p>送测文件</p>
        <code>{s.fileSha}</code>
        {s.origin && (
          <>
            <p>联调　{s.run}</p>
            <code>{s.etlSha}</code>
            <p>联调键　{s.keys.map((k, i) => k + ' = ' + s.key[i]).join(' / ')}</p>
            <p>取数条件　{s.where || '主表全量'}</p>
            <p>Mapping V{s.version}</p>
            <code>{s.digest}</code>
            {s.merge && (
              <>
                <p>
                  合并复核　{s.merge.review.actor} · {s.merge.review.note}
                </p>
                <code>{s.merge.sha}</code>
              </>
            )}
            {m.inputs?.map((v) => (
              <div key={v.role}>
                <p>{v.file}</p>
                <code>{v.sha}</code>
              </div>
            ))}
            {m.parts?.map((v) => (
              <div key={v.row}>
                <p>{v.name}</p>
                <code>{v.sha}</code>
              </div>
            ))}
          </>
        )}
      </details>
    </article>
  )
}

function TraceView({ project, id, target, selection, exit }: Props & { exit: () => void }) {
  const [proof, update] = useState<Proof>()
  const [error, fail] = useState('')
  const [attempt, retry] = useState(0)
  const [selected, choose] = useState(target)
  const [busy, wait] = useState(false)
  const [consent, accept] = useState(false)
  const { can } = useAccess()
  const token = JSON.stringify(selection)
  useEffect(() => {
    let active = true
    fail('')
    update(undefined)
    accept(false)
    choose(target)
    qa<Proof>(project, 'traceRow', { id, ...JSON.parse(token) })
      .then((r) => {
        if (active) update(r)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project, id, token, target, attempt])
  const r = proof?.rule
  const field = proof?.fields.find((f) => f.field === selected)
  const layout = proof?.previous && proof?.current ? 'both' : 'one'
  async function download() {
    if (!proof || !consent || busy) return
    wait(true)
    fail('')
    try {
      await downloadQa(project, 'traceFile', id, false, { ...selection, stamp: proof.stamp })
    } catch (e) {
      fail((e as Error).message)
      accept(false)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={
        <>
          <GitBranch size={19} />
          质量核验 · 取数追溯
        </>
      }
      size="qt-overlay"
      onClose={exit}
      footer={
        <>
          {proof && can('internal') && (
            <>
              <label className="qa-consent">
                <input
                  type="checkbox"
                  disabled={busy}
                  checked={consent}
                  onChange={(e) => accept(e.target.checked)}
                />
                仅用于项目内部核验
              </label>
              <button className="secondary" onClick={download} disabled={!consent || busy}>
                <Download size={15} />
                导出核验表
              </button>
            </>
          )}
          <button className="primary" onClick={exit}>
            {'composition' in selection ? '返回组成变化' : '返回原行'}
          </button>
        </>
      }
    >
      {error && (
        <div className="form-error" role="alert">
          {error}　
          <button className="link" onClick={() => retry(attempt + 1)}>
            重新核实
          </button>
        </div>
      )}
      {!proof && !error && (
        <div className="qt-row">
          <Spinner />
          正在核对原件、送测行和联调版本…
        </div>
      )}
      {proof && r && field && (
        <div className="qt-content">
          <div className="qt-context">
            <div className="qt-row">
              <b>
                {r.id} · {checks[r.check]?.[0] || r.check}
              </b>
              <span>{r.message}</span>
              <small>{proof.demo ? '合成演练' : '项目内部'}</small>
            </div>
            {r.arg && (
              <code>
                {r.field}　{r.arg}
              </code>
            )}
            <div className="qt-row qt-keys">
              {proof.key.length ? (
                proof.keys.map((k, i) => (
                  <span key={k}>
                    {k} <b>{literal(proof.key[i])}</b>
                  </span>
                ))
              ) : (
                <span>按原行核实</span>
              )}
            </div>
            {proof.book && (
              <details>
                <summary>
                  原文 · {proof.book.reference} · {proof.book.link.ref} · 原文第 {proof.book.link.line} 行
                  {proof.book.link.page ? ' · 第 ' + proof.book.link.page + ' 页' : ''}
                </summary>
                <p>
                  {proof.book.title} · R{proof.book.revision} · 报告日 {proof.book.day}
                </p>
                <p>
                  {proof.book.link.article}　{proof.book.link.text}
                </p>
                <p>{proof.book.link.basis}</p>
              </details>
            )}
          </div>
          {proof.alerts.length > 0 && (
            <div className="qt-notes">
              {proof.alerts.map((v) => (
                <p key={v}>{v}</p>
              ))}
            </div>
          )}
          <div className="qt-body">
            <nav aria-label="规则涉及字段">
              <h3>
                <Layers3 size={15} />
                取数字段 · {proof.fields.length}
              </h3>
              {proof.fields.map((f) => (
                <button key={f.field} aria-pressed={selected === f.field} onClick={() => choose(f.field)}>
                  <span>{f.role}</span>
                  <b>{f.field}</b>
                  {f.changes.map((c) => (
                    <small key={c}>{c}</small>
                  ))}
                </button>
              ))}
            </nav>
            <div className="qt-paths">
              <div className="qt-row qt-current" aria-live="polite">
                <b>
                  {field.role} · {selected}
                </b>
                {field.changes.length ? field.changes.map((t) => <span key={t}>{t}</span>) : null}
                {Object.hasOwn(proof.pairing, selected) && (
                  <QualityMoves
                    key={selected}
                    project={project}
                    id={id}
                    stamp={proof.stamp}
                    selection={selection}
                    target={selected}
                    rule={proof.rule.id}
                    names={proof.keys}
                    values={proof.key}
                    reason={proof.pairing[selected]}
                    demo={proof.demo}
                  />
                )}
              </div>
              <div className={'qt-rounds ' + layout}>
                {proof.previous && (
                  <RoundPanel
                    key={'old' + selected}
                    project={project}
                    s={proof.previous}
                    title="上轮"
                    field={selected}
                  />
                )}
                {proof.previous && proof.current && <ArrowRight className="qt-between" size={18} />}
                {proof.current && (
                  <RoundPanel
                    key={'new' + selected}
                    project={project}
                    s={proof.current}
                    title="本轮"
                    field={selected}
                  />
                )}
              </div>
            </div>
          </div>
          <small className="qt-caption">
            <ShieldCheck size={15} />
            按完整值比较。分路小计和笔数相同仍可能存在逐笔差异。实际原因需核查业务凭据。
          </small>
        </div>
      )}
    </Overlay>
  )
}

export function QualityTrace(props: Props) {
  const [open, show] = useState(false)
  return (
    <>
      <button className="link" onClick={() => show(true)}>
        <FileSearch size={15} />
        {'composition' in props.selection ? '查看变动' : '追溯取数与条件'}
      </button>
      {open && createPortal(<TraceView {...props} exit={() => show(false)} />, document.body)}
    </>
  )
}
