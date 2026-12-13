import { createPortal } from 'react-dom'
import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  BookOpenCheck,
  CheckCheck,
  FileDiff,
  GitBranch,
  ListChecks,
  RotateCcw,
  Send,
  ShieldCheck,
} from 'lucide-react'
import { useAccess } from './Access'
import type { Call } from './meeting'
import {
  ref,
  type Alignment,
  type Brief,
  type Entry,
  type Identity,
  type NameEdit,
  type Transition,
  type TransitionResult,
} from './briefing'
import './brief-continuity.css'

const pending = '核名待复核'
type Frame = { brief: Brief; entry: Entry; live: boolean; bookDirty: boolean }
export function Changes({
  brief: b,
  entry: r,
  live,
  bookDirty,
  dirty,
  open,
}: Frame & { dirty: boolean; open: (view: Transition) => void }) {
  const { can } = useAccess()
  const f = b.latest
  const p = b.packet
  const current = live && !r.meeting
  const locked = r.kind === pending
  const changing = f?.stale && current
  const edit = !!p.defects && current && !locked && !changing && can('mapping')
  const review = locked && current
  const history = !!(p.change.alignment || p.change.identity)
  const count = Object.keys(p.holds || {}).length
  const carry = p.change.carry
  if (!carry && !history && !edit && !review && !changing && !count) return null
  return (
    <div className="bn-change">
      {changing && (
        <section>
          <GitBranch size={16} />
          <div>
            <b>访谈依据已更新</b>
            <small>
              {f.before !== f.after ? '工作簿 V' + f.before + ' → V' + f.after + '　' : ''}
              {f.sources.length ? f.sources.length + ' 张来源表字典有新版　' : ''}
              {locked
                ? '请先退回或撤回核名申请。'
                : '可在原版记录答复。逐份衔接后请重发 Excel。两版一致时可在分岗发放中批量衔接。'}
            </small>
          </div>
          {!locked && can('analysis') && (
            <button disabled={dirty} className="secondary" onClick={() => open('sync')}>
              <FileDiff size={15} />
              核对新版
            </button>
          )}
        </section>
      )}
      {carry && (
        <section>
          <CheckCheck size={16} />
          <div>
            <b>
              批量衔接 · V{carry.before} → V{carry.after} · {r.actor}
            </b>
            <small>
              批次 #{carry.batch.slice(0, 10)} 共 {carry.total} 份 · 原题与已发问卷保持有效
            </small>
            <small>{p.change.note}</small>
            <details>
              <summary>核对摘要</summary>
              <small>场景依据　{carry.scope}</small>
              <small>预检记录　{carry.snapshot}</small>
            </details>
          </div>
        </section>
      )}
      {review && (
        <section>
          <ShieldCheck size={16} />
          <div>
            <b>{r.actor} 已提交核名 · 待复核</b>
            <small>
              {b.team && b.own ? '请交由另一位成员独立复核。' : '复核期间暂停答复更新。'}
              {bookDirty ? 'ETL 工作区有未保存改动。' : ''}
            </small>
          </div>
          <button disabled={dirty} className="primary" onClick={() => open('record')}>
            查看核名申请
            <ArrowRight size={15} />
          </button>
        </section>
      )}
      {edit && (
        <section>
          <ListChecks size={17} />
          <div>
            <b>工作簿 V{r.version} · 目标列核定</b>
            <small>
              {bookDirty
                ? 'ETL 工作区有未保存的更改，请先处理。'
                : '核定缺失、重复或不合法的物理名，按字段 ID 追溯依据。'}
            </small>
          </div>
          <button className="secondary" disabled={dirty || bookDirty} onClick={() => open('names')}>
            核定目标字段
            <ArrowRight size={14} />
          </button>
        </section>
      )}
      {!review && (history || !!count) && (
        <section className="bn-last">
          <BookOpenCheck size={16} />
          <div>
            <b>{history ? r.kind + ' · ' + r.actor : '待复核答复'}</b>
            <small>
              {count ? count + ' 条答复需重新核实，原文和依据保留。 ' : ''}
              {p.change.note || p.change.identity?.reason}
            </small>
          </div>
          {history && (
            <button className="link" disabled={dirty} onClick={() => open('record')}>
              查看变更记录
            </button>
          )}
        </section>
      )}
    </div>
  )
}

function Spread({ a }: { a: Alignment }) {
  const [filter, show] = useState('')
  const [q, type] = useState('')
  const keys = ['需复核', '仅旧版', '新增', '未答', '保留'].filter((k) => a.counts[k] > 0)
  const visible = a.items.filter(
    (v) =>
      (!filter || filter === v.action) &&
      [v.before, v.after, v.name, v.fieldId, v.oldField, v.newField, ...v.reasons]
        .join(' ')
        .toLocaleLowerCase()
        .includes(q.trim().toLocaleLowerCase()),
  )
  return (
    <div className="bn-deltas">
      <div className="bn-heading">
        <GitBranch size={16} />
        <h3>答复去向</h3>
        <span>
          新版 {a.total} 题　{a.renumbered} 项题号变化
        </span>
      </div>
      <div className="bf-tabs">
        {['', ...keys].map((k) => (
          <button key={k} aria-pressed={filter === k} onClick={() => show(k)}>
            {k || '全部记录'} {k ? a.counts[k] : a.items.length}
          </button>
        ))}
        <div className="bf-gap" />
        <input
          aria-label="查找衔接记录"
          value={q}
          onChange={(e) => type(e.target.value)}
          placeholder="字段、原因或题号"
        />
      </div>
      {a.items.length ? (
        <div className="bn-history">
          {visible.map((v) => (
            <div className="bn-hrow" key={v.before + '~' + v.after}>
              <span
                className={
                  'bn-action ' +
                  (v.action === '保留'
                    ? 'done'
                    : v.action === '需复核' || v.action === '仅旧版'
                      ? 'risk'
                      : '')
                }
              >
                {v.action}
              </span>
              <b>
                {v.before || '—'} → {v.after || '—'}
              </b>
              <div>
                {v.name}
                <small>
                  {v.fieldId}
                  {v.fieldId ? ' · ' : ''}
                  {v.oldField === v.newField
                    ? v.oldField
                    : (v.oldField || '空') + ' → ' + (v.newField || '空')}
                </small>
              </div>
              <div>
                {v.reasons.join('、') || '定义未变'}
                {v.prior && <small>原答复状态 · {v.prior}</small>}
              </div>
            </div>
          ))}
          {!visible.length && <p>暂无匹配项</p>}
        </div>
      ) : (
        <small>本版没有已答复项或问题变化。</small>
      )}
      <small>
        按字段 ID
        和议题核对。仅旧版的内容仍可从历史版本查看，定义有变化的答复转为需补证，重新核实后再带入草稿。
        {a.priorText > 0 ? '既有 ' + a.priorText + ' 段纪要将保留，请检查原话中的旧字段名。' : ''}
      </small>
    </div>
  )
}

function Impact({ review: v }: { review: Identity }) {
  const { impact: s, alignment: a } = v
  return (
    <>
      <div className="bn-numbers">
        {[
          ['核定目标行', v.rows.length],
          ['改名列数', s.cells],
          ['共用场景', s.scenes],
          ['需复核答复', a.counts['需复核'] || 0],
        ].map(([k, n]) => (
          <span key={k}>
            {k}
            <b>{n}</b>
          </span>
        ))}
      </div>
      <details open className="bn-scopes">
        <summary>
          共用该表的取数场景 · 结构预检可联调 {s.before} → {s.after}
        </summary>
        <div>
          {v.scopes.map((x) => (
            <section key={x.id}>
              <b>{x.id}</b>
              <span>{x.label}</span>
              <span>
                {x.before ? '可联调' : '待补齐'} → {x.after ? '可联调' : '待补齐'}
              </span>
            </section>
          ))}
        </div>
        <small>仅检查结构。请另行复核引用该字段的历史 SQL、校验规则与下游产品接口。</small>
      </details>
    </>
  )
}

function NameRows({
  brief: b,
  detail,
  rows,
  update,
}: {
  brief: Brief
  detail?: Identity
  rows: NameEdit[]
  update?: (rows: NameEdit[]) => void
}) {
  const [query, search] = useState('')
  const [only, unfinished] = useState(false)
  const [focus, mark] = useState('')
  const p = b.packet
  const cards = new Map(p.cards.filter((c) => c.kind === '字段').map((c) => [c.fieldId, c]))
  const old = new Map(detail?.alignment.items.filter((v) => v.fieldId).map((v) => [v.fieldId, v.oldField]))
  const need = ({ name, basis }: NameEdit) => !name.trim() || basis.trim().length < 2
  const indexes = rows
    .map((r, i) => ({ i, r, c: cards.get(r.id)! }))
    .filter(
      ({ r, c }) =>
        (!only || !update || need(r) || focus === r.id) &&
        [r.id, r.name, c.label, c.field, c.row, c.keyId]
          .join(' ')
          .toLocaleLowerCase()
          .includes(query.trim().toLocaleLowerCase()),
    )
  const put = (i: number, a: Partial<NameEdit>) =>
    update?.(rows.map((r, n) => (n === i ? { ...r, ...a } : r)))
  return (
    <div className="bn-fields">
      <div className="bn-heading">
        <ListChecks size={15} />
        <h3>目标字段 · {rows.length} 行</h3>
        {update && (
          <label className="mt-check">
            <input
              type="checkbox"
              checked={only}
              onChange={(e) => {
                mark('')
                unfinished(e.target.checked)
              }}
            />
            仅看未填 {rows.filter(need).length}
          </label>
        )}
        <div className="bf-gap" />
        <input
          value={query}
          aria-label="查找核名行"
          onChange={(e) => search(e.target.value)}
          placeholder="按字段、题号或行号查找"
        />
      </div>
      <div className="bn-names">
        <div className="bn-frow hdr">
          <b>原表位置与 ID</b>
          <b>字段定义与原答复</b>
          <b>原名与核定名称</b>
          <b>依据编号</b>
        </div>
        {indexes.map(({ r, i, c }) => {
          const answer = p.answers[c.keyId]
          const original = old.get(r.id) ?? c.field
          return (
            <div key={r.id} className="bn-frow" onFocus={() => mark(r.id)}>
              <div>
                <b>
                  第 {c.row} 行 · {c.keyId}
                </b>
                <small>{r.id}</small>
              </div>
              <div>
                <b>{c.label}</b> <span>{c.dtype}</span>
                <small>{c.defect}</small>
                {answer ? (
                  <details>
                    <summary>
                      {answer.status} · {answer.author}
                    </summary>
                    <p>{answer.answer}</p>
                    <small>
                      {answer.day} · {answer.basis}
                    </small>
                  </details>
                ) : (
                  <small>尚无答复</small>
                )}
              </div>
              <div>
                <small>
                  {original || '空白'}
                  {original && original === r.name ? ' · 保留原名' : ''}
                </small>
                {update ? (
                  <div className="bn-input">
                    <input
                      aria-label={r.id + ' 核定名称'}
                      value={r.name}
                      onChange={(e) => put(i, { name: e.target.value })}
                      maxLength={64}
                      placeholder="物理名"
                    />
                    {c.defect === '目标物理名重复' && (
                      <button className="link" onClick={() => put(i, { name: original })}>
                        保留
                      </button>
                    )}
                  </div>
                ) : (
                  <b>{r.name}</b>
                )}
              </div>
              <div>
                {update ? (
                  <>
                    <input
                      value={r.basis}
                      aria-label={r.id + ' 核名依据'}
                      onChange={(e) => put(i, { basis: e.target.value })}
                      maxLength={120}
                      placeholder="接口版本、页码或签认单"
                    />
                    {answer && (
                      <button className="link" onClick={() => put(i, { basis: answer.basis })}>
                        引用本题依据
                      </button>
                    )}
                  </>
                ) : (
                  r.basis
                )}
              </div>
            </div>
          )
        })}
        {!indexes.length && <p>当前筛选没有匹配的行。</p>}
      </div>
    </div>
  )
}

type Props = Frame & {
  buttons: HTMLDivElement | null
  busy: boolean
  pane: TransitionResult
  act: (f: () => Promise<void>) => void
  call: Call
  edited: (changed: boolean) => void
  accept: (b: Brief) => Promise<void>
}
export function TransitionPanel({
  brief: b,
  entry: r,
  live,
  bookDirty,
  pane,
  act,
  call,
  edited,
  accept,
  buttons,
  busy,
}: Props) {
  const { can } = useAccess()
  const p = b.packet
  const record = p.change
  const prior = record.identity
  const [rows, set] = useState<NameEdit[]>(
    () =>
      prior?.rows || p.cards.filter((c) => c.defect).map((c) => ({ id: c.fieldId!, name: '', basis: '' })),
  )
  const [checked, tick] = useState(false)
  const [note, write] = useState('')
  const [result, preview] = useState<Identity>()
  const arrived = pane.mode === 'record'
  const fixing = pane.mode === 'names'
  const current = arrived && live && r.kind === pending
  const withdraw = current && (!b.team || b.own) && can('mapping')
  const sign = current && (!b.team || !b.own) && can('accept')
  const draft = fixing && !result
  const v = arrived ? prior : result
  const ready = checked && note.trim().length >= 2
  const alignment = pane.mode === 'sync' ? pane.sync : v?.alignment || record.alignment
  const showConfirm = (!arrived && !draft) || withdraw || sign
  function commit(op: string) {
    const token = pane.mode === 'sync' ? pane.sync.token : v?.token
    if (!ready || !token) return
    act(async () =>
      accept(
        await call<Brief>(op, { ...ref(r), rows: fixing ? rows : undefined, token, note, confirmed: true }),
      ),
    )
  }
  const elem = useRef<HTMLElement>(null)
  useEffect(() => {
    elem.current?.closest('.dialog-body')?.scrollTo({ top: 0 })
  }, [draft])
  const anchor = alignment || b.latest
  const title = fixing
    ? draft
      ? '核定目标字段'
      : '核对核名影响'
    : arrived
      ? current
        ? '复核目标字段'
        : r.kind
      : '核对新版工作簿与字典'
  return (
    <section ref={elem} className="bn-view">
      <div className="bn-heading">
        <GitBranch size={18} />
        <h3>{title}</h3>
        <span>
          {p.table} · R{r.revision}
        </span>
        <div className="bf-gap" />
        {anchor && (
          <b>
            工作簿 V{anchor.before}
            {anchor.before !== anchor.after ? ' → V' + anchor.after : ''}
          </b>
        )}
      </div>
      {draft && (
        <p className="bn-rule">
          以接口规范和业务确认单为准。逐行填写，保留名称的行也要核实。只能改「目标字段」中的物理名，类型与映射保持原状。
          {b.team ? '提交后须由另一位有权成员复核。' : '本机可自行复核，团队服务支持独立复核。'}
        </p>
      )}
      {v && <Impact review={v} />}
      {arrived && (prior || record.note) && (
        <p className="bn-rule">
          {prior && (
            <span>
              由 {prior.submittedBy} 根据 R{prior.version} 提交　{prior.reason}
            </span>
          )}
          {record.note && (
            <span>
              {r.actor} · {r.kind}　{record.note}
            </span>
          )}
        </p>
      )}
      {alignment && !!alignment.sources.length && (
        <div className="bn-rule">
          {alignment.sources.map((x) => (
            <span key={x.system + x.table}>
              {x.system} · {x.table}　字典 V{x.before} → V{x.after}
            </span>
          ))}
        </div>
      )}
      {(fixing || v) && (
        <NameRows
          brief={b}
          detail={v}
          rows={rows}
          update={
            draft
              ? (next) => {
                  set(next)
                  edited(true)
                  tick(false)
                }
              : undefined
          }
        />
      )}
      {alignment && <Spread a={alignment} />}
      {current && b.latest?.stale && (
        <p className="bf-caution">工作簿或字典有新版，请退回或撤回，核对新版后重新提交。</p>
      )}
      {current && bookDirty && <p className="bf-caution">ETL 工作区有未保存的内容，请先处理后再入版。</p>}
      {current && !withdraw && !sign && (
        <p className="bf-prior">请由有复核权限的其他成员处理，提交人可撤回。</p>
      )}
      {showConfirm && (
        <div className="bn-decision">
          <label>
            操作依据
            <input
              value={note}
              maxLength={280}
              placeholder={current ? '复核意见、退回原因或撤回依据' : '填写核对结论与可追溯的依据'}
              onChange={(e) => {
                write(e.target.value)
                edited(fixing || !!e.target.value)
                tick(false)
              }}
            />
          </label>
          <label className="mt-check">
            <input type="checkbox" checked={checked} onChange={(e) => tick(e.target.checked)} />
            {fixing
              ? '已核实每行名称与涉及的场景，提交复核后暂停更新答复'
              : current
                ? '已核对本版名称及影响，复核通过将生成新工作簿和提纲'
                : '已核对变化及答复去向，保存后按新提纲发放 Excel'}
          </label>
        </div>
      )}
      {buttons &&
        createPortal(
          <fieldset disabled={busy} className="bn-actions">
            {draft && (
              <button
                className="primary"
                disabled={rows.some((x) => !x.name.trim() || x.basis.trim().length < 2) || bookDirty}
                onClick={() =>
                  act(async () => {
                    preview(await call<Identity>('briefNamePreview', { ...ref(r), rows }))
                    tick(false)
                  })
                }
              >
                <FileDiff size={15} />
                检查重名和影响
              </button>
            )}
            {fixing && v && (
              <>
                <button
                  className="secondary"
                  onClick={() => {
                    preview(undefined)
                    tick(false)
                  }}
                >
                  返回修订
                </button>
                <button
                  className="primary"
                  disabled={!ready || bookDirty}
                  onClick={() => commit('briefNameSubmit')}
                >
                  <Send size={15} />
                  提交核名复核
                </button>
              </>
            )}
            {withdraw && (
              <button className="secondary" disabled={!ready} onClick={() => commit('briefNameWithdraw')}>
                <RotateCcw size={15} />
                撤回核名
              </button>
            )}
            {sign && (
              <>
                <button className="secondary" disabled={!ready} onClick={() => commit('briefNameReturn')}>
                  退回核名
                </button>
                <button
                  className="primary"
                  disabled={!ready || bookDirty || b.latest?.stale}
                  onClick={() => commit('briefNameApprove')}
                >
                  <ShieldCheck size={15} />
                  复核并生成 V{r.version + 1}
                </button>
              </>
            )}
            {pane.mode === 'sync' && (
              <button className="primary" disabled={!ready} onClick={() => commit('briefSync')}>
                <CheckCheck size={15} />
                按新版衔接答复
              </button>
            )}
          </fieldset>,
          buttons,
        )}
    </section>
  )
}
