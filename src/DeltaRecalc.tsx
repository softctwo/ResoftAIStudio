import { TrialEvidence } from './TrialContributions'
import { TrialInterview } from './TrialResponse'
import SourceTrial from './SourceTrial'
import DeltaReplay from './DeltaReplay'
import { ReplayEvidence } from './ReplayEvidence'
import DeltaMapping from './DeltaMapping'
import { MappingEvidence } from './MappingEvidence'
import FieldWizard from './FieldWizard'
import FieldEvidence from './FieldEvidence'
import { display } from './delta-fields'
import { Lookup, UsedSources } from './DeltaLookup'
import { locked, roles } from './delta-lookup'
import GridOrigin from './GridOrigin'
import { useState, useEffect } from 'react'
import { ArrowLeft, ArrowRight, Calculator, Check, FileSpreadsheet, FileUp, Search } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { label, sides, batchApi, amount, keyLabel, type Evidence } from './batch'
import { Pager } from './BatchRecords'
import { toFile } from './meeting'
import {
  file,
  fields,
  source,
  type Proof,
  type Study,
  type Edit,
  type Act,
  type Call,
  type Import,
  type Item,
  type Meta,
  type Snapshot,
  type Later,
} from './deltas'

import { QualityRows } from './DeltaQuality'
export function Totals({ proof: p, dirty = false }: { proof: Proof; dirty?: boolean }) {
  const { totals: t, counts: c, groups } = p.math
  if (!c.matched && p.fieldTrace) {
    const trace = p.fieldTrace
    return (
      <div className="rb-metrics dt-metrics">
        {[
          ['调查项', c.rows],
          ['已核字段取值', trace.records.length],
          ...['本次偏离', '基准偏离', '两侧偏离'].map((s) => [s, trace.counts[s] || 0]),
          ...(trace.counts['两侧符合应报'] ? [['两侧符合应报', trace.counts['两侧符合应报']]] : []),
        ].map(([k, n]) => (
          <div key={k}>
            <b>{dirty ? '—' : n}</b>
            <span>{k}</span>
          </div>
        ))}
      </div>
    )
  }
  return (
    <>
      <div className="rb-metrics dt-metrics">
        <div>
          <b>{c.rows}</b>
          <span>调查项</span>
        </div>
        <div>
          <b>{c.matched}</b>
          <span>金额可比</span>
        </div>
        <div>
          <b>{dirty ? '—' : c.balanced}</b>
          <span>{dirty ? '待重算' : '有独立复算'}</span>
        </div>
        <div>
          <b className="dt-difference">{groups.length > 1 ? '多币种' : amount(t.net)}</b>
          <span>净差额 · 元</span>
        </div>
        <div>
          <b>{groups.length > 1 ? '分列' : amount(t.gross)}</b>
          <span>绝对差额合计 · 元</span>
        </div>
      </div>
      {p.math.nonAdditive && (
        <p className="mt-caution">表样可能同时含分项、小计、期初和期末。请逐格核实，本次不计算跨格合计。</p>
      )}
      {!p.math.nonAdditive && (groups.length > 1 || (!dirty && c.balanced > 1)) && (
        <details className="mt-card dt-currencies" open={groups.length > 1}>
          <summary>按币种核对 · {groups.length} 组</summary>
          <div className="mt-scroll">
            <table className="mt-table">
              <thead>
                <tr>
                  {[
                    '币种',
                    '可比 / 总数',
                    '净差额',
                    '绝对差额',
                    '已分解',
                    '本次偏离',
                    '基准偏离',
                    '调整影响',
                  ].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {groups.map(({ currency, counts: c, totals: v }) => (
                  <tr key={currency}>
                    <td>{currency || '未标注'}</td>
                    <td>
                      {c.matched} / {c.rows}
                    </td>
                    <td>{amount(v.net)}</td>
                    <td>{amount(v.gross)}</td>
                    {[v.covered, v.current, v.past, v.manual].map((n, i) => (
                      <td key={i}>{dirty ? '待重算' : amount(n)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </>
  )
}
function Sources({ project, row, run }: { project: string; row: Item; run: Meta }) {
  const [data, save] = useState<Evidence>(),
    [error, fail] = useState(''),
    [page, go] = useState(1)
  const pages = Math.ceil(Math.max(row.lc, row.rc, row.failures) / 5)
  useEffect(() => {
    let live = true
    save(undefined)
    fail('')
    batchApi<Evidence>(project, 'evidence', { id: run.id, view: run.view, k: row.k, page, size: 5 })
      .then((v) => {
        if (live) save(v)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, row.k, run.id, run.view, page])
  return (
    <details className="dt-raw">
      <summary>
        查看两侧原始记录 · {row.lc} / {row.rc} 笔
      </summary>
      {error && <p className="mt-alert">{error}</p>}
      {data ? (
        <>
          <div className="dt-pair">
            {sides.map((side) => (
              <div key={side}>
                <strong>
                  {label(side)}　{run.docs[side].name}
                </strong>
                <small>
                  {run.value[side]} · 原单位为{run.units[side]}
                </small>
                {data.sources[side].map((r) => (
                  <div className="dt-raw-line" key={r.line}>
                    <span>
                      {row.leftAddr || row.rightAddr
                        ? row[side === 'left' ? 'leftAddr' : 'rightAddr']
                        : '第 ' + r.line + ' 行'}
                      　<b>{r.raw || '空值'}</b>　→　{amount(r.amount)} 元
                    </span>
                    <small>
                      {keyLabel(r.key)}　{keyLabel(r.group)}
                    </small>
                    {r.fields.map((v, i) => (
                      <small key={i}>
                        {run.attributes[i]?.[side]}　{v || '空值'}
                      </small>
                    ))}
                  </div>
                ))}
                {!data.sources[side].length && <small>本页无记录</small>}
              </div>
            ))}
          </div>
          {data.checks.map((c, i) => (
            <p key={i} className="mt-caution">
              第 {c.line} 行 · {c.rule}　{c.actual || '空值'}　{c.expected}
            </p>
          ))}
          {pages > 1 && <Pager page={page} pages={pages} go={go} />}
        </>
      ) : (
        !error && <Spinner />
      )}
    </details>
  )
}

export function RowValues({
  data,
  index,
  fresh = true,
  project,
  after,
}: {
  data: Snapshot
  index: number
  fresh?: boolean
  project: string
  after?: Later | null
}) {
  const { facts, proof } = data,
    r = facts.items[index],
    v = proof.math.items[index],
    later = after?.items.find((k) => k.ref === r.ref)
  return (
    <>
      <div className="dt-origin">
        <span>
          <b>{r.reason}</b>
          {keyLabel(r.key)}
        </span>
        <small>
          {facts.run.value.left ? (r.currency || '币种未标注') + ' · 元' : '非金额核对'} · {r.change}
        </small>
      </div>
      {(r.leftAddr || r.rightAddr) && (
        <GridOrigin key={facts.run.id + r.k} project={project} id={facts.run.id} row={r} />
      )}
      {facts.run.value.left && (
        <div className="dt-amounts">
          {[
            ['本次', r.lv],
            ['基准', r.rv],
            ['本次 − 基准', r.delta],
            ['独立复算', fresh ? v.expected : null],
          ].map(([k, num]) => (
            <div key={k}>
              <small>{k}</small>
              <b>{amount(num)}</b>
            </div>
          ))}
        </div>
      )}
      <QualityRows info={facts.run.quality} item={r} />
      {!!r.changes.length && (
        <div className="mt-caution">
          {r.changes.map((m, i) => (
            <p key={i}>
              本次 {m.field}　{m.left || '空值'}　·　基准 {m.other}　{m.right || '空值'}
              {m.reason && '　· ' + m.reason}
            </p>
          ))}
        </div>
      )}
      <Sources key={r.ref} row={r} run={facts.run} project={project} />
      {later && (
        <div className="mt-preview">
          <strong>
            验证比对 V{after?.revision} · {later.state}
          </strong>
          　{later.reason}
          {facts.run.value.left && (
            <>
              　{amount(later.lv)} / {amount(later.rv)}　差额 {amount(later.delta)}
            </>
          )}
          {later.qualityChecks?.map((c) => (
            <p key={c.id}>
              {c.id} · 本次{c.left}　基准{c.right}
            </p>
          ))}
          {later.fieldChecks?.map((c) => (
            <p key={c.field}>
              {c.field} · 应报 {display(c.expected)}　复测本次 {display(c.left)} / 基准 {display(c.right)}　
              {c.ok ? '通过' : '偏离应报'}
            </p>
          ))}
        </div>
      )}
    </>
  )
}
export function Decomposition({ data, index }: { data: Snapshot; index: number }) {
  const v = data.proof.math.items[index],
    row = data.facts.items[index]
  return (
    <div className="dt-bridge">
      <div className="mt-subhead">
        <strong>{v.balanced ? '差额已分解' : v.comparable ? '尚缺复算依据' : '不计算两侧金额差'}</strong>
        <small>{v.balanced ? '按所填凭据计算，仍须业务核实' : '保留现象和原始记录'}</small>
      </div>
      {v.balanced && (
        <div className="dt-equation">
          {[
            [v.current, '本次 − 复算'],
            [v.past, v.manual === null ? '复算 − 基准' : '复算 − 调前'],
            ...(v.manual === null ? [] : [[v.manual, '调前 − 报送']]),
            [row.delta, '原始差额'],
          ].map(([num, title], i, array) => (
            <div key={title}>
              {i !== 0 && <i>{i === array.length - 1 ? '=' : '+'}</i>}
              <b>{amount(num)}</b>
              <small>{title}</small>
            </div>
          ))}
        </div>
      )}
      {!v.balanced && v.manual !== null && (
        <p>
          已知调整影响 {amount(v.manual)}　未分解 {amount(v.residual)}
        </p>
      )}
      {!v.balanced && v.expected !== null && (
        <p>
          独立复算 {amount(v.expected)}　·　本次偏离 {amount(v.current)}　·　基准偏离 {amount(v.past)}
        </p>
      )}
      {v.signals.map((s) => (
        <span key={s} className="rb-tag">
          {s}
        </span>
      ))}
      {v.manual === null && <small>未提供调前金额，不能单独判断人工调整影响。</small>}
    </div>
  )
}
type Revise = {
  x: Study
  edit: Edit
  act: Act
  call: Call
  project: string
  updateProof: (p: Proof) => void
  refresh: () => void
  idx: number
  select: (n: number) => void
}
export function Recalc({ x, edit, act, call, project, refresh, idx, select, updateProof }: Revise) {
  const [q, search] = useState(''),
    [incoming, propose] = useState<Import>()
  const { can } = useAccess(),
    { facts, form, fresh } = x
  const r = facts.items[idx],
    a = form.answers[r.ref] || {}
  const visible = facts.items
    .map((c, i) => ({ c, i }))
    .filter(({ c }) =>
      [c.k, c.reason, c.currency, c.ref, c.leftAddr, c.rightAddr, c.leftTitle, c.rightTitle]
        .join(' ')
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
    )
  async function read(input: File) {
    const data = (await toFile(input)).encoded
    const result = await call<Import>('import', { ...source(x), answers: form.answers, data })
    if (
      facts.items.some((row) =>
        roles.some(
          (k) => locked(form, row.ref, k) && result.answers[row.ref]?.[k] !== form.answers[row.ref]?.[k],
        ),
      )
    )
      throw Error('回填表改动了已匹配的底稿金额，请先解除引用')
    propose(result)
  }
  return (
    <>
      <section className="mt-card rb-module">
        <header className="mt-review-head mt-subhead">
          <h2>
            <Calculator size={17} />
            逐笔复算{' '}
            <small>
              {idx + 1} / {facts.items.length}
            </small>
          </h2>
          <div className="mt-opts">
            <DeltaMapping {...{ x, call, updateProof }} />
            <DeltaReplay {...{ project, x, call, updateProof }} />
            <FieldWizard {...{ x, call, project, updateProof }} />
            {facts.run.value.left && <Lookup {...{ x, call, project, updateProof }} />}
            {facts.trialSource && can('batch') && form.lookups?.base && (
              <SourceTrial {...{ x, call, project, updateProof }} />
            )}
            {can('internal') && (
              <button
                className="secondary"
                onClick={() => act(() => file(project, 'template', { ...source(x), answers: form.answers }))}
              >
                <FileSpreadsheet size={15} />
                核实表
              </button>
            )}
            <label className="secondary mt-file">
              <FileUp size={15} />
              回收 Excel
              <input
                type="file"
                aria-label="导入逐笔核实表"
                accept=".xlsx"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  e.target.value = ''
                  if (f) act(() => read(f))
                }}
              />
            </label>
            <button className="secondary" onClick={refresh}>
              <Calculator size={14} />
              {fresh ? '重新复算' : '复算全部'}
            </button>
          </div>
        </header>
        <MappingEvidence
          data={form.mappingRef ? x.proof.mapTrace : undefined}
          detach={
            form.replayRef
              ? undefined
              : () =>
                  act(async () =>
                    updateProof(await call<Proof>('mapDetach', { ...source(x), form, confirmed: true })),
                  )
          }
        />
        <TrialEvidence
          t={form.trialRef ? x.proof.trialTrace : undefined}
          remove={
            form.trialReply
              ? undefined
              : () =>
                  act(async () =>
                    updateProof(await call<Proof>('sourceDetach', { ...source(x), form, confirmed: true })),
                  )
          }
        />
        <TrialInterview key={form.trialRef?.result} {...{ x, call, project, act, updateProof }} />
        <ReplayEvidence
          t={form.replayRef ? x.proof.replayTrace : undefined}
          remove={() =>
            act(async () =>
              updateProof(await call<Proof>('replayDetach', { ...source(x), form, confirmed: true })),
            )
          }
        />
        <FieldEvidence
          trace={form.fieldProof ? x.proof.fieldTrace : undefined}
          facts={facts}
          remove={() =>
            act(async () =>
              updateProof(await call<Proof>('fieldDetach', { ...source(x), form, confirmed: true })),
            )
          }
        />
        <UsedSources
          facts={facts}
          entries={x.proof.matches?.filter((v) => form.lookups?.[v.config.kind])}
          edit={{ form, change: edit }}
        />
        <div className="rb-layout">
          <div className="mt-targets">
            <div className="mt-target-controls">
              <label className="mt-search">
                <Search size={14} />
                <input value={q} placeholder="键值、币种或现象" onChange={(e) => search(e.target.value)} />
              </label>
            </div>
            <div className="rb-list">
              {visible.map(({ c, i }) => (
                <button key={c.ref} onClick={() => select(i)} className={idx === i ? 'current' : ''}>
                  <span>
                    <strong>#{i + 1}</strong>
                    {c.reason}
                    <em>{form.answers[c.ref]?.receipt ? '有凭证' : ''}</em>
                  </span>
                  <b>{keyLabel(c.key)}</b>
                  <small>
                    {c.currency}　
                    {facts.run.value.left
                      ? '差额 ' + amount(c.delta)
                      : c.quality?.length
                        ? c.quality.length + ' 项质量命中'
                        : c.changes.length + ' 处字段异常'}
                  </small>
                </button>
              ))}
              {!visible.length && <p className="mt-empty">未匹配到记录</p>}
            </div>
          </div>
          <div className="rb-editor">
            <RowValues data={x} project={project} index={idx} fresh={fresh} />
            <div className="mt-subhead">
              <h3>{r.amountBlocked ? '核实非金额证据' : '核实输入 · 元'}</h3>
              <small>
                {r.amountBlocked
                  ? '本项不具备金额复算条件，请填写凭证定位与核实说明。'
                  : '独立复算 = 底数 + 账外净额 + 口径增减'}
              </small>
            </div>
            <div className="dt-entry">
              {fields.map(([key, title], i) =>
                r.amountBlocked && i < 4 ? null : (
                  <label key={key}>
                    {title}
                    <input
                      value={a[key] || ''}
                      disabled={
                        locked(form, r.ref, key) ||
                        (key === 'before' && (r.rv === null || facts.run.scheme !== '历史报送'))
                      }
                      maxLength={i < 4 ? 64 : i === 4 ? 180 : 300}
                      placeholder={
                        [
                          '独立来源已入账金额',
                          '另列未入账数据',
                          '扣减填负数',
                          '未知留空',
                          '单据或底稿行号',
                          '逐笔核实结果',
                        ][i]
                      }
                      onChange={(e) =>
                        edit({ answers: { ...form.answers, [r.ref]: { ...a, [key]: e.target.value } } })
                      }
                    />
                  </label>
                ),
              )}
            </div>
            {fresh ? (
              <Decomposition data={x} index={idx} />
            ) : (
              <div className="mt-caution">
                已修改输入。
                <button className="link" onClick={refresh}>
                  按新数据复算
                </button>
              </div>
            )}
            <div className="mt-subhead">
              <button className="link" disabled={idx === 0} onClick={() => select(idx - 1)}>
                <ArrowLeft size={14} />
                上一项
              </button>
              <small>{r.ref}</small>
              <button
                className="link"
                disabled={idx === facts.items.length - 1}
                onClick={() => select(idx + 1)}
              >
                下一项
                <ArrowRight size={14} />
              </button>
            </div>
          </div>
        </div>
      </section>
      {incoming && (
        <Overlay
          title="核对 Excel 回填"
          size="wide"
          onClose={() => propose(undefined)}
          footer={
            <>
              <button className="secondary" onClick={() => propose(undefined)}>
                取消
              </button>
              <button
                className="primary"
                disabled={!incoming.changed.length}
                onClick={() => {
                  edit({ answers: incoming.answers })
                  propose(undefined)
                }}
              >
                <Check size={14} />
                采用 {incoming.changed.length} 处变更
              </button>
            </>
          }
        >
          <div className="mt-work rb-desk rb-bulk">
            <p>
              仅更新当前调查的核实输入。原始比对值和报送文件保持不变。空白保留原值，清空请在表格中填【清空】。
            </p>
            {incoming.changed.length ? (
              <div className="mt-scroll">
                <table className="mt-table">
                  <thead>
                    <tr>
                      {['回填行', '核查编号', '项目', '旧值', '回填值'].map((k) => (
                        <th key={k}>{k}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {incoming.changed.map((v, i) => (
                      <tr key={i}>
                        <td>{v.line}</td>
                        <td>{v.ref}</td>
                        <td>{v.label}</td>
                        <td>{v.old || '未填'}</td>
                        <td>{v.value || '清空'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="mt-preview">没有检测到输入变化。</p>
            )}
          </div>
        </Overlay>
      )}
    </>
  )
}
