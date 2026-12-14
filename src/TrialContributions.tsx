import { useState } from 'react'
import { FlaskConical, Link2Off } from 'lucide-react'
import { amount, keyLabel, count } from './batch'

export type TrialPin = {
  selected: string
  part?: number
  unit?: string
  candidate: string
  basis: string
  token: string
  result: string
}

export type TrialLeg = {
  row: number
  alias: string
  unit: string
  targetUnit: string
  source: string
  trial: string
  priorDirection: string
  trialDirection: string
  memberCount: number
  offsetGroups: number
  otherMembersChanged: number
  action: 'column' | 'direction'
}
type Member = {
  line: number
  keys: string[]
  priorRaw: string
  trialRaw: string
  prior: string
  trial: string
  movement: string
}
type Totals = {
  anchor: number | null
  prior: string
  trial: string
  movement: string
  offset: string
  changed: number
}
type Common = {
  ref: string
  currency: string
  line: number
  status: string
  current: string
  trial: string
  movement: string
  expected: string | null
  priorGap: string | null
  trialGap: string | null
  reason: string
}
export type TrialRow = Common & {
  key: string[]
  origin: number
  raw: string | null
  receipt: string
  contribution?: Totals & { members: Member[] }
}
export type TrialTrace = {
  config: TrialPin
  scene: string
  name: string
  table: string
  target: string
  system: string
  source: string
  owner: string
  version: number
  line: number
  date: string
  where: string
  rule: string
  advice: string
  skipped: number
  tolerance: string
  counts: Record<string, number>
  component?: TrialLeg
  rows: (Common & { contribution?: Totals & { count: number } })[]
}

export function Contributions({ rows, c }: { rows: TrialRow[]; c: TrialLeg }) {
  const [focus, pick] = useState('')
  const [page, move] = useState(0)
  const row = rows.find((r) => r.ref === focus) || rows[0]
  const t = row?.contribution
  const pageSize = 60
  const end = Math.max(1, Math.ceil((t?.members.length || 0) / pageSize))
  if (!t) return null
  return (
    <div className="st-members">
      <div className="dl-row st-tools">
        <strong>
          {c.alias} · 原值按{c.unit}，带方向的贡献按{c.targetUnit}
        </strong>
        <select
          aria-label="核对贡献的业务键"
          value={row.ref}
          onChange={(e) => {
            pick(e.target.value)
            move(0)
          }}
        >
          {rows.map((r) => (
            <option key={r.ref} value={r.ref}>
              {keyLabel(r.key)} · 第 {r.line} 行 · {r.status}
            </option>
          ))}
        </select>
      </div>
      <div className="st-part-stats">
        <span>
          原贡献 <b>{amount(t.prior)}</b>
        </span>
        <span>
          试算贡献 <b>{amount(t.trial)}</b>
        </span>
        <span>
          净变动 <b>{amount(t.movement)}</b>
        </span>
        <span className={t.offset !== '0' ? 'st-risk' : ''}>
          正负相抵 <b>{amount(t.offset)}</b>
        </span>
        <span>
          变动{' '}
          <b>
            {count(t.changed)} / {count(t.members.length)}
          </b>{' '}
          行
        </span>
      </div>
      {t.anchor === null ? (
        <p>该路没有匹配行。原方案按零处理，试算保持相同缺行策略。</p>
      ) : (
        <div className="mt-scroll st-compare st-detail">
          <table className="mt-table">
            <thead>
              <tr>
                {[
                  '流水键 / 原行',
                  '原列值 · ' + c.unit,
                  '试算原值 · ' + c.unit,
                  c.priorDirection + ' · 原贡献',
                  c.trialDirection + ' · 试算贡献',
                  '变动',
                ].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {t.members.slice(page * pageSize, pageSize * (page + 1)).map((m) => (
                <tr key={m.line}>
                  <td>
                    {m.keys.length ? keyLabel(m.keys) : '单值来源'}
                    <small>
                      {c.alias} · 第 {m.line} 行
                    </small>
                  </td>
                  <td>{m.priorRaw}</td>
                  <td>{m.trialRaw}</td>
                  <td>{amount(m.prior)}</td>
                  <td>{amount(m.trial)}</td>
                  <td>
                    <b>{amount(m.movement)}</b>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {end > 1 && (
        <div className="dl-row">
          <button className="secondary" disabled={!page} onClick={() => move(page - 1)}>
            上一页
          </button>{' '}
          {page + 1} / {end}
          <button className="secondary" disabled={page >= end - 1} onClick={() => move(page + 1)}>
            下一页
          </button>
        </div>
      )}
      <small>正负相抵是同组调增与调减互相抵去的金额。同一来源行可对应多个输出，请按业务键逐组核实。</small>
    </div>
  )
}

export function trialFinding(t: TrialTrace) {
  const c = t.counts,
    l = t.component
  return [
    '按 ' +
      t.date +
      ' 的 Mapping V' +
      t.version +
      '（' +
      t.scene +
      '）原快照试算 ' +
      t.target +
      '。' +
      (l
        ? l.alias +
          ' 组成第 ' +
          l.row +
          ' 行，' +
          l.priorDirection +
          ' ' +
          l.source +
          ' → ' +
          l.trialDirection +
          ' ' +
          l.trial +
          '。'
        : t.source + ' → ' + t.config.candidate + '。'),
    '重跑 ' +
      c.total +
      ' 笔，对照独立复算 ' +
      c.verified +
      ' 笔，消除偏离 ' +
      c.fixed +
      '，保持相符 ' +
      c.held +
      '，新增偏离 ' +
      c.regressed +
      '，仍有偏离 ' +
      c.still +
      '。',
    '选外变动 ' +
      c.outsideChanged +
      ' 笔，选中缺证变动 ' +
      c.unverifiedChanged +
      ' 笔。另有 ' +
      t.skipped +
      ' 项未在此场景试算。',
    l ? '存在正负抵消的输出 ' + l.offsetGroups + ' 笔，其他原行变动 ' + l.otherMembersChanged + ' 笔。' : '',
    t.advice + '。需另行确认实际取数及责任。',
  ]
    .join('')
    .slice(0, 1100)
}

export function TrialEvidence({ t, remove }: { t?: TrialTrace; remove?: () => void }) {
  const [open, show] = useState(false)
  const [confirm, ask] = useState(false)
  if (!t) return null
  const c = t.counts
  return (
    <section className="dml-saved st-evidence">
      <div className="dml-title">
        <FlaskConical size={16} />
        <b>
          取数试算 · V{t.version} · {t.target}
        </b>
        <span>已核 {c.verified} 笔</span>
        <small>
          消除 {c.fixed} · 新增 {c.regressed} · 选外变动 {c.outsideChanged}
        </small>
        <span className="dl-gap" />
        <button className="link" onClick={() => show(!open)} aria-expanded={open}>
          {open ? '收起试算' : '查看试算依据'}
        </button>
        {remove && (
          <button className="link" onClick={() => ask(!confirm)}>
            <Link2Off size={14} />
            {confirm ? '取消' : '解除试算引用'}
          </button>
        )}
      </div>
      {remove && confirm && (
        <div className="dml-title">
          <span>仅从编辑中的调查解除，已保存的版本继续保留。</span>
          <button className="link" onClick={remove}>
            确认解除试算引用
          </button>
        </div>
      )}
      {open && (
        <>
          <p>{trialFinding(t)}</p>
          <p>
            {t.system} / {t.table} · 字段映射第 {t.line} 行 · {t.rule} · {t.where || '未设筛选'} · 容差{' '}
            {amount(t.tolerance)} 元
          </p>
          <small>
            {t.config.basis}　·　{t.owner}　·　核实标识 {t.config.result.slice(0, 12)}
          </small>
          <div className="mt-scroll st-compare">
            <table className="mt-table">
              <thead>
                <tr>
                  {[
                    '核查编号 / 送测行',
                    '币种',
                    '本次 · 元',
                    '试算 · 元',
                    '独立复算 · 元',
                    '原偏离 → 试算偏离',
                    '抵消 · ' + (t.component?.targetUnit || '元'),
                    '核验',
                  ].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {t.rows.map((r) => (
                  <tr key={r.ref}>
                    <td>
                      {r.ref}
                      <small>第 {r.line} 行</small>
                    </td>
                    <td>{r.currency || '未标币种'}</td>
                    <td>{amount(r.current)}</td>
                    <td>{amount(r.trial)}</td>
                    <td>{r.reason ? '—' : amount(r.expected)}</td>
                    <td>{r.reason ? '—' : amount(r.priorGap) + ' → ' + amount(r.trialGap)}</td>
                    <td>{r.contribution ? amount(r.contribution.offset) : '—'}</td>
                    <td>
                      {r.status}
                      <small>{r.reason}</small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
