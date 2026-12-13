import { useMemo, useState } from 'react'
import {
  Check,
  ChevronLeft,
  ChevronRight,
  FileSpreadsheet,
  FileUp,
  GitBranch,
  Plus,
  RefreshCw,
  Search,
  Trash2,
} from 'lucide-react'
import { Overlay } from './common'
import { useAccess } from './Access'
import { amount, keyLabel } from './batch'
import { toFile } from './meeting'
import { file, source, type Study, type Snapshot, type Edit, type Call, type Act } from './deltas'
import type { Allocations, Coverage, Import, Piece, Segment } from './delta-parts'
import './delta-parts.css'

type Props = {
  x: Study
  edit: Edit
  project: string
  check: (updates?: Allocations) => void
  act: Act
  call: Call
}
type Focus = { name: string; part: Segment; key: string; currency: string }
const pendingLabel = (slot: Segment) => (slot.ready ? '已填齐' : slot.stale ? '依据变化' : '待核实')
const table = (d: Snapshot) => {
  const rows = new Map(d.facts.items.map((v) => [v.ref, v]))
  return (d.proof.coverage?.items || []).map((part) => {
    const r = rows.get(part.ref)!
    const key = keyLabel(r.key)
    return {
      key,
      currency: r.currency,
      name: [key, r.leftAddr, r.rightAddr, r.leftTitle, r.rightTitle, r.currency, r.ref, part.label]
        .filter(Boolean)
        .join(' · '),
      part,
    }
  })
}

function Overview({ cov }: { cov: Coverage }) {
  return (
    <>
      <div className="dap-stats">
        <span>
          分段核对{' '}
          <b>
            {cov.ready} / {cov.count}
          </b>
        </span>
        <i>
          <span style={{ width: (100 * cov.ready) / Math.max(1, cov.count) + '%' }} />
        </i>
        <span>
          待核 <b className={cov.remaining ? 'dt-difference' : ''}>{cov.remaining}</b>
        </span>
        <span>
          同段抵消 <b>{cov.offset}</b>
        </span>
        <span>
          已登记 <b>{cov.lines}</b> 条
        </span>
      </div>
      <div className="mt-scroll dap-by">
        <table className="mt-table">
          <thead>
            <tr>
              {[
                '币种',
                '已填齐 / 总段数',
                '各段净额',
                '各段绝对额',
                '已填齐净额',
                '待核段绝对额',
                '未填平绝对额',
              ].map((k) => (
                <th key={k}>{k}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {cov.groups.map((v) => (
              <tr key={v.currency}>
                <td>{v.currency || '未标注'}</td>
                <td>
                  {v.counts.ready} / {v.counts.segments}
                </td>
                <td>{amount(v.amounts.net)}</td>
                <td>{amount(v.amounts.gross)}</td>
                <td>{amount(v.amounts.explained)}</td>
                <td className={v.amounts.openAbs && v.amounts.openAbs !== '0' ? 'dt-difference' : ''}>
                  {amount(v.amounts.openAbs)}
                </td>
                <td>{amount(v.amounts.gap)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="dap-caption">
        按元核对。待核段按整段绝对额计，未填平按段内余额取绝对值。正负抵消时分段绝对额可能高于原差额绝对值。齐备性检查不代替凭据复核。
      </p>
      {cov.groups.some((v) => v.causes.length > 0) && (
        <details className="dap-causes">
          <summary>按原因归集 · 仅含已填齐分段</summary>
          <div className="mt-scroll">
            <table className="mt-table">
              <thead>
                <tr>
                  {['币种', '原因', '拆分条数', '非金额条数', '净影响', '绝对额'].map((t) => (
                    <th key={t}>{t}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {cov.groups.flatMap((v) =>
                  v.causes.map((c) => (
                    <tr key={v.currency + ':' + c.name}>
                      <td>{v.currency || '未标注'}</td>
                      <td>{c.name}</td>
                      <td>{c.count}</td>
                      <td>{c.other}</td>
                      <td>{amount(c.net)}</td>
                      <td>{amount(c.gross)}</td>
                    </tr>
                  )),
                )}
              </tbody>
            </table>
          </div>
        </details>
      )}
      {cov.unused.length > 0 && <p className="mt-caution">尚未关联分段的原因　{cov.unused.join('、')}</p>}
    </>
  )
}

function Row({ piece }: { piece: Piece }) {
  return (
    <div className="dap-line">
      <b>
        {piece.cause || '原因待核'}　{piece.value ? amount(piece.value) + ' 元' : ''}
      </b>
      <span>
        {piece.owner || '待指派'} · {piece.receipt || '缺凭据'}
      </span>
      <p>{piece.note || '待补充事实说明'}</p>
    </div>
  )
}

function Split({
  slot,
  lines,
  update,
  dirty,
  defaultOwner,
}: {
  slot: Segment
  lines: Piece[]
  update?: (lines: Piece[]) => void
  dirty?: boolean
  defaultOwner?: string
}) {
  const number = slot.target !== null
  const patch = (idx: number, data: Partial<Piece>) =>
    update?.(lines.map((v, i) => (i === idx ? { ...v, ...data } : v)))
  return (
    <div className="dap-segment">
      <div className="dap-top">
        <b>{slot.label}</b>
        {number && (
          <>
            <span>
              应核 <b>{amount(slot.target)}</b>
            </span>
            <span>
              未填平 <b>{dirty ? '待重算' : amount(slot.remaining)}</b>
            </span>
          </>
        )}
        {slot.offset && <span className="dt-difference">有正负抵消</span>}
      </div>
      <p>{slot.hint}</p>
      {!dirty && slot.issues.length > 0 && <small className="dt-difference">{slot.issues.join(' · ')}</small>}
      {lines.map((line, i) =>
        !update ? (
          <Row key={i} piece={line} />
        ) : (
          <section key={i} className="dap-editor">
            <div>
              <label>
                分段原因
                <select value={line.cause} onChange={(e) => patch(i, { cause: e.target.value })}>
                  <option value="">请核实原因</option>
                  {slot.choices.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              </label>
              {number && (
                <label>
                  归因金额（元）
                  <input
                    aria-label="归因金额"
                    inputMode="decimal"
                    maxLength={80}
                    value={line.value}
                    onChange={(e) => patch(i, { value: e.target.value })}
                  />
                </label>
              )}
              <label>
                分段责任人
                <input
                  maxLength={64}
                  value={line.owner}
                  onChange={(e) => patch(i, { owner: e.target.value })}
                />
              </label>
              <button
                className="icon-btn"
                aria-label={'移除本段原因 ' + (i + 1)}
                onClick={() => update(lines.filter((_, n) => i !== n))}
              >
                <Trash2 size={15} />
              </button>
            </div>
            <label>
              凭据定位
              <input
                placeholder="底稿编号、工作表、记录行或审批单号"
                maxLength={200}
                value={line.receipt}
                onChange={(e) => patch(i, { receipt: e.target.value })}
              />
            </label>
            <label>
              事实与拆分依据
              <input
                placeholder="写明该段由此原因产生的依据，正负抵消时逐条解释"
                maxLength={300}
                value={line.note}
                onChange={(e) => patch(i, { note: e.target.value })}
              />
            </label>
            {line.anchor !== slot.anchor && (
              <button className="link dt-difference" onClick={() => patch(i, { anchor: slot.anchor })}>
                已逐项复核本条，采用新依据
              </button>
            )}
          </section>
        ),
      )}
      {update && slot.choices.length > 0 && (
        <button
          className="secondary"
          disabled={lines.length >= 12}
          onClick={() =>
            update([
              ...lines,
              {
                cause: '',
                value: !lines.length ? slot.target || '' : '',
                owner: defaultOwner || '',
                receipt: '',
                note: '',
                anchor: slot.anchor,
              },
            ])
          }
        >
          <Plus size={14} />
          {lines.length ? '拆出另一原因' : '登记本段原因'}
        </button>
      )}
    </div>
  )
}

function Ledger({ x, edit }: { x: Study | Snapshot; edit?: Edit }) {
  const [query, search] = useState('')
  const [selected, select] = useState('')
  const [mode, filter] = useState('')
  const cov = x.proof.coverage!
  const form = 'form' in x ? x.form : x.proof.form
  const raw = form.allocations || {}
  const dirty =
    'form' in x &&
    (!x.fresh || x.form.allocations !== x.proof.form.allocations || x.form.causes !== x.proof.form.causes)
  const all = useMemo(() => table(x), [x.facts, x.proof])
  const rows = all.filter(({ name, part: p }) => {
    if (
      (mode === 'open' && p.ready) ||
      (mode === 'offset' && !p.offset) ||
      (mode === 'other' && p.leg !== 'other')
    )
      return false
    const q = query.trim().toLowerCase()
    return (
      !q ||
      name.toLowerCase().includes(q) ||
      (raw[p.id] || []).some((v) => [v.cause, v.receipt, v.owner, v.note].join(' ').toLowerCase().includes(q))
    )
  })
  const idx = Math.max(
    0,
    rows.findIndex((v) => v.part.id === selected),
  )
  const focus: Focus | undefined = rows[idx]
  const part = focus?.part
  const discard = (id: string, lines: Piece[]) => {
    const next = { ...raw }
    if (!lines.length) delete next[id]
    else next[id] = lines
    edit?.({ allocations: next })
  }
  const pick = (n: number) => select(rows[n].part.id)
  return (
    <>
      {cov.orphaned.map((k) => (
        <div className="dap-orphan" key={k}>
          <b>分段已失效 · {k}</b>
          {raw[k]?.map((v, i) => (
            <Row key={i} piece={v} />
          ))}
          {edit && raw[k] && (
            <button className="link" onClick={() => discard(k, [])}>
              移除失效分段
            </button>
          )}
        </div>
      ))}
      <div className="dap-top">
        <label className="dap-search">
          <Search size={14} />
          <input
            placeholder="业务键、编号、责任人或凭据"
            aria-label="搜索分段"
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </label>
        <select aria-label="归因分段范围" value={mode} onChange={(e) => filter(e.target.value)}>
          <option value="">全部分段</option>
          <option value="open">待核实</option>
          <option value="offset">正负抵消</option>
          <option value="other">非金额核查</option>
        </select>
        <span className="dap-grow" />
        <button className="icon-btn" aria-label="上一分段" disabled={idx === 0} onClick={() => pick(idx - 1)}>
          <ChevronLeft size={15} />
        </button>
        {focus ? idx + 1 : 0} / {rows.length}
        <button
          className="icon-btn"
          aria-label="下一分段"
          disabled={idx + 1 >= rows.length}
          onClick={() => pick(idx + 1)}
        >
          <ChevronRight size={15} />
        </button>
      </div>
      {focus ? (
        <div className="dap-split">
          <div className="dap-list" key={Math.floor(idx / 8)}>
            {rows.slice(idx - (idx % 8), idx - (idx % 8) + 8).map(({ key, currency, part: p }) => (
              <button key={p.id} aria-pressed={p.id === part.id} onClick={() => select(p.id)}>
                <span>{key}</span>
                <small>
                  {p.label}　{currency} {p.target !== null ? amount(p.target) : ''}
                </small>
                <small>
                  {dirty && form.allocations?.[p.id] !== x.proof.form.allocations?.[p.id]
                    ? '待重算'
                    : pendingLabel(p)}
                </small>
              </button>
            ))}
          </div>
          <div className="dap-selected">
            <b>{focus.name}</b>
            <Split
              slot={part}
              lines={raw[part.id] || []}
              dirty={dirty}
              defaultOwner={form.owner}
              update={edit ? (values) => discard(part.id, values) : undefined}
            />
          </div>
        </div>
      ) : (
        <small>没有符合当前条件的分段</small>
      )}
    </>
  )
}

export function PartsView({ d }: { d: Snapshot }) {
  if (!d.proof.coverage) return null
  return (
    <div className="dap-block dap-read">
      <h3>
        <GitBranch size={15} />
        逐笔归因与核对结果
      </h3>
      <Overview cov={d.proof.coverage} />
      <details>
        <summary>查阅分段原因、责任人和依据</summary>
        <Ledger x={d} />
      </details>
    </div>
  )
}

function Changes({
  x,
  result,
  close,
  apply,
}: {
  x: Study
  result: Import
  close: () => void
  apply: () => void
}) {
  const lookup = new Map(table(x).map((v) => [v.part.id, v]))
  const [index, move] = useState(0)
  const keys = result.changed.slice(index, index + 6)
  return (
    <Overlay
      title="核对归因回填"
      size="bf-window dap-pop"
      onClose={close}
      footer={
        <>
          <button className="secondary" onClick={close}>
            取消
          </button>
          <button className="primary" disabled={!keys.length} onClick={apply}>
            <Check size={15} />
            带入 {result.changed.length} 段
          </button>
        </>
      }
    >
      <div className="dap-block">
        <p>按分段标识与复算依据核对。只更新编制区，请逐项核实并勾选相应调查原因后重新核对。</p>
        {!keys.length ? (
          <strong>没有需要更新的分段</strong>
        ) : (
          keys.map((id) => (
            <div key={id} className="dap-import">
              <b>{lookup.get(id)?.name}</b>
              <div>
                <section>
                  <small>当前内容</small>
                  {x.form.allocations?.[id]?.map((r, i) => <Row key={i} piece={r} />) || <p>尚未登记</p>}
                </section>
                <section>
                  <small>回填内容</small>
                  {result.allocations[id].map((r, i) => (
                    <Row key={i} piece={r} />
                  ))}
                </section>
              </div>
            </div>
          ))
        )}
        {result.changed.length > 6 && (
          <div className="dap-top">
            <button className="link" disabled={!index} onClick={() => move(index - 6)}>
              上一页
            </button>
            {index + 1}–{index + keys.length} / {result.changed.length}
            <button
              className="link"
              disabled={index + 6 >= result.changed.length}
              onClick={() => move(index + 6)}
            >
              下一页
            </button>
          </div>
        )}
      </div>
    </Overlay>
  )
}

export function Allocation({ x, edit, act, check, call, project }: Props) {
  const { can } = useAccess()
  const [incoming, propose] = useState<Import>()
  const cov = x.proof.coverage
  const dirty =
    x.form.allocations !== x.proof.form.allocations || x.form.causes !== x.proof.form.causes || !x.fresh
  const args = { ...source(x), form: x.form }
  const read = async (f: File) => {
    const data = (await toFile(f)).encoded
    propose(await call<Import>('partCheck', { ...args, data }))
  }
  if (!cov)
    return (
      <section className="mt-card dap-top dap-start">
        <GitBranch size={18} />
        <div>
          <b>逐笔归因</b>
          <p className="dap-caption">
            多种原因并存、正负抵消或需分派处理时，按本次、基准和调整分别登记。启用后每段都要填齐才能提报。
          </p>
        </div>
        <button className="secondary" onClick={() => check({})}>
          启用逐笔归因
        </button>
      </section>
    )
  return (
    <section className="mt-card dap-block">
      <div className="dap-top">
        <h3>
          <GitBranch size={16} />
          逐笔归因
        </h3>
        <span className="dap-grow" />
        {can('internal') && (
          <button className="secondary" onClick={() => act(() => file(project, 'partSheet', args))}>
            <FileSpreadsheet size={15} />
            分段底稿
          </button>
        )}
        <label className="mt-file secondary">
          <FileUp size={14} />
          回填分段
          <input
            type="file"
            accept=".xlsx"
            aria-label="导入分段归因表"
            onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (f) act(() => read(f))
            }}
          />
        </label>
        <button className="secondary" onClick={() => check()}>
          <RefreshCw size={15} />
          核对分段
        </button>
      </div>
      {dirty ? (
        <p className="mt-caution">
          归因内容有变，请重新核对分段。各行登记的原因还需在下方勾选，并补齐对应材料。
        </p>
      ) : (
        <Overview cov={cov} />
      )}
      <Ledger x={x} edit={edit} />
      {incoming && (
        <Changes
          x={x}
          result={incoming}
          close={() => propose(undefined)}
          apply={() => {
            edit({ allocations: incoming.allocations })
            propose(undefined)
          }}
        />
      )}
    </section>
  )
}
