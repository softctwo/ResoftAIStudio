import { Fragment, useState, useDeferredValue } from 'react'
import {
  ArrowLeft,
  ListFilter,
  MessagesSquare,
  ChevronDown,
  ChevronRight,
  FileDown,
  GitCompareArrows,
  ListChecks,
  ScanSearch,
  Sparkles,
} from 'lucide-react'
import { requireLogin, useAccess } from './Access'
import { Spinner } from './common'
import { saveBlob } from './domain'
import { askInterview } from './interview'
import type { Scan, Source } from './proposals'
import './blind-mapping.css'
import ScenarioDesk from './ScenarioDesk'
import type { Plan } from './ScenarioEditor'

type Column = { ref: string[]; label: string; name: string; type: string }
type Hypothesis = {
  checks?: { tag: string; ask: string }[]
  kind: string
  pick: Column | null
  why: string
  risks: string[]
  options: Column[]
}
type Branch = {
  main: string[]
  side: string[]
  label: string
  scope?: string
  reason: string
  rows: Record<string, Hypothesis>
}
type Field = { id: string; name: string; field: string; type: string; key: string }
export type FirstPass = {
  version: number
  stamp: string
  target: { fields: Field[] }
  truncated: number
  recommended: Source[]
  branches: Branch[]
}
type Evidence = {
  fid: string
  action: [string, string]
  error: string
  score: boolean
  hit: boolean
  top3: boolean
  exact: boolean
  source: boolean
  available: boolean
  ref: {
    refs: string[][]
    rawSource: string[]
    implicitAlias: boolean
    rule: string
    value: string
    status: string
    line: number
  }
}
type Group = {
  index: number
  name: string
  branch: number
  anchor: boolean
  focus: { kind: string; owner: string; ask: string }
  filter: boolean
  rows: Evidence[]
}
type Check = { stats: Record<string, number>; groups: Group[] }
type Result = { model: string; rows: Record<string, Hypothesis> }
type Props = {
  actor: string
  project: string
  scan: Scan
  model: boolean
  draft: FirstPass
  close: () => void
  select: (v: Source[]) => void
}
type Pair = { group?: Group; branch?: Branch; n: number }
export const blindInput = (v: Scan) => ({
  target: v.target,
  version: v.version,
  token: v.blindToken,
})

function ratio(n = 0, d = 0) {
  return d ? ((n * 100) / d).toFixed(1) + '%' : '—'
}
function chapters(draft: FirstPass, check?: Check): Pair[] {
  const predicted = draft.branches.map((branch, i) => ({ branch, n: i + 1 }))
  if (!check) return predicted.length ? predicted : [{ n: 0 }]
  const paired = check.groups.map((group) => ({
    group,
    n: group.branch,
    branch: draft.branches[group.branch - 1],
  }))
  return [...paired, ...predicted.filter((x) => !paired.some((p) => p.n === x.n))]
}
function summary(s: Record<string, number>) {
  const items = [
    ['直取来源', 'direct_hit', 'direct', '系统、物理表和字段全部命中'],
    ['严格一致', 'strict_hit', 'strict', '来源、取法和常量均相同。未给出取法或漏场景也计入分母'],
    ['整组一致', 'whole_hit', 'whole', '目标字段的所有场景取法集合相同，多出或漏掉场景均不算一致'],
  ]
  return (
    <div className="bm-summary">
      {items.map(([title, k, total, help]) => (
        <div key={k} title={help}>
          <span>{title}</span>
          <b>{ratio(s[k], s[total])}</b>
          <small>
            {s[k] || 0} / {s[total] || 0}
          </small>
        </div>
      ))}
      <div>
        <span>预测 / 原场景</span>
        <b>
          {s.pred} / {s.groups}
        </b>
        <small>
          漏 {s.missing} · 多 {s.extra}
        </small>
      </div>
      <div>
        <span>未计严格分</span>
        <b>{s.rows - s.strict}</b>
        <small>含空白 {s.rows - s.present} 项</small>
      </div>
    </div>
  )
}
function cell(p?: Column | null) {
  return p ? (
    <>
      <b>{p.ref.slice(1).join('.')}</b>
      <small>
        {p.ref[0]} · {p.name || '缺少注释'} {p.type}
      </small>
    </>
  ) : (
    <span className="pa-mute">—</span>
  )
}
function EvidencePanel({
  p,
  r,
  other,
  onReview,
  disabled,
  model,
}: {
  p?: Hypothesis
  r?: Evidence
  other?: Result
  onReview: () => void
  disabled: boolean
  model: boolean
}) {
  const proposal = other && Object.values(other.rows)[0]
  const disagree =
    proposal && (proposal.kind !== p?.kind || proposal.pick?.ref.join('/') !== p?.pick?.ref.join('/'))
  return (
    <div className="bm-evidence">
      <div>
        <strong>初判依据</strong>
        {p?.checks?.map((entry) => (
          <p className="bm-issue" key={entry.tag}>
            <b>{entry.tag}</b> · {entry.ask}
          </p>
        ))}
        <p>{p?.why || '未提出对应的出数场景'}</p>
        {p?.risks.length ? <p className="bm-risk">{p.risks.join(' · ')}</p> : null}
        {r && (
          <p>
            原表第 {r.ref.line || '—'} 行 · {r.ref.status}
            {r.ref.implicitAlias ? ' · 短限定符待确认' : ''}{' '}
            {r.source
              ? r.hit
                ? ' · 来源一致'
                : r.available
                  ? r.top3
                    ? ' · 原来源在前三候选中'
                    : ' · 来源不符'
                  : ' · 字典缺原来源'
              : ''}
          </p>
        )}
        {r && (
          <p>
            {r.action[0]} · {r.action[1]}
          </p>
        )}
      </div>
      <div>
        <strong>前三候选</strong>
        {p?.options.length ? (
          p.options.map((v) => (
            <div className="bm-alt" key={JSON.stringify(v.ref)}>
              {cell(v)}
              <small>{v.label}</small>
            </div>
          ))
        ) : (
          <p>未检索到可比来源，需补充字典或访谈。</p>
        )}
      </div>
      <div>
        <strong>独立复核</strong>
        {proposal ? (
          <>
            <p className={disagree ? 'bm-risk' : 'bm-good'}>
              {disagree ? '两种意见有分歧' : '两种意见相同'} · {proposal.kind || '待访谈'}
            </p>
            {cell(proposal.pick)}
            <small>{other?.model} · 不修改初稿或分数</small>
          </>
        ) : p && model ? (
          <>
            <p>仅向本机模型发送候选表和字段定义，隐藏原答案及初判结论。</p>
            <button className="secondary" disabled={disabled} onClick={onReview}>
              <Sparkles size={14} />
              本机复核此字段
            </button>
          </>
        ) : (
          <p>{p ? '本机模型未就绪。' : '漏场景需先确认取数范围。'}</p>
        )}
      </div>
    </div>
  )
}

export default function BlindMapping({ project, scan, model, draft, close, select, actor }: Props) {
  const { can } = useAccess()
  const [check, reveal] = useState<Check>()
  const [scenario, interview] = useState<Plan>()
  const [opened, markOpened] = useState(false)
  const [index, choose] = useState(0)
  const [query, search] = useState('')
  const [focus, filter] = useState('')
  const [open, expand] = useState('')
  const [peers, save] = useState<Record<string, Result>>({})
  const [busy, wait] = useState('')
  const [error, fail] = useState('')
  const pairs = chapters(draft, check)
  const { group, branch, n } = pairs[index]
  const original = new Map(group?.rows.map((r) => [r.fid, r]))
  const args = { ...blindInput(scan), stamp: draft.stamp }
  const fields = draft.target.fields.map((f) => ({ f, p: branch?.rows[f.id], r: original.get(f.id) }))
  const priority = fields.filter(({ p }) => p?.checks?.length)
  const known = priority.filter(({ p, r }) => p?.kind && r?.score)
  const needle = useDeferredValue(query.trim().toLowerCase())
  const visible = fields.filter(({ p, r, f }) => {
    if (focus === 'wrong' && (!r?.score || r.exact)) return false
    if (focus === 'priority' && !p?.checks?.length) return false
    if (focus === 'risk' && p?.kind && !p.risks.length && !p.checks?.length) return false
    if (focus === 'skip' && (!r || r.score)) return false
    if (focus === 'missing' && p?.kind) return false
    return (
      !needle ||
      [
        f.field,
        f.name,
        p?.kind,
        p?.why,
        p?.pick?.name,
        p?.pick?.ref.join('.'),
        r?.ref.rawSource.join('.'),
        r?.ref.rule,
        r?.ref.value,
        ...(p?.risks || []),
        ...(p?.checks?.flatMap((v) => [v.tag, v.ask]) || []),
        r?.error,
      ]
        .join(' ')
        .toLowerCase()
        .includes(needle)
    )
  })
  function go(i: number) {
    choose(i)
    expand('')
    search('')
    filter('')
    fail('')
  }
  async function run(op: 'compare' | 'file' | 'peer' | 'scenario', field = '') {
    fail('')
    wait(op)
    try {
      if (op === 'scenario') {
        interview(await askInterview<Plan>(project, 'scenarioPlan', args))
      } else if (op === 'compare') {
        const result = await askInterview<Check>(project, 'agentBlindCheck', args)
        reveal(result)
        go(
          Math.max(
            0,
            result.groups.findIndex((g) => g.branch === n),
          ),
        )
      } else if (op === 'peer') {
        const result = await askInterview<Result>(project, 'agentBlindPeer', {
          ...args,
          branch: n,
          fields: [field],
        })
        save((prev) => ({ ...prev, [n + '-' + field]: result }))
      } else {
        const res = await fetch('/api/interviews', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ op: 'agentBlindFile', project, ...args, compare: !!check }),
        })
        if (res.status === 401) requireLogin()
        if (!res.ok) throw Error((await res.json()).error || '生成失败')
        if (!res.headers.get('Content-Type')?.includes('spreadsheetml')) throw Error('未收到 Excel 文件')
        saveBlob(
          await res.blob(),
          'Mapping-' + (check ? '逐字段对照' : '元数据初稿') + '-' + draft.stamp.slice(0, 8) + '.xlsx',
        )
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }

  if (scenario)
    return (
      <ScenarioDesk
        {...{ project, args, actor, model }}
        fields={draft.target.fields}
        start={scenario}
        close={() => interview(undefined)}
        revealed={!!check || opened}
        onReveal={() => markOpened(true)}
      />
    )
  return (
    <section className="bm" aria-label="元数据盲测">
      <div className="bm-head">
        <button className="link" onClick={close}>
          <ArrowLeft size={15} />
          来源分析
        </button>
        <strong>元数据盲测</strong>
        <small>初稿 {draft.stamp.slice(0, 8)}</small>
        <div className="bm-actions">
          <button
            className={check ? 'secondary' : 'primary'}
            disabled={!!busy}
            onClick={() => run('scenario')}
          >
            <MessagesSquare size={15} />
            场景访谈
          </button>
          {!check && (
            <button className="secondary" disabled={!!busy} onClick={() => run('compare')}>
              <GitCompareArrows size={15} />
              对照已存 Mapping
            </button>
          )}
          {can('internal') && (
            <button className="secondary" disabled={!!busy} onClick={() => run('file')}>
              <FileDown size={15} />
              {check ? '导出逐字段对照' : '导出候选初稿'}
            </button>
          )}
          {can('mapping') && draft.recommended.length > 0 && (
            <button
              className={check ? 'primary' : 'secondary'}
              disabled={!!busy}
              onClick={() => select(draft.recommended)}
              title="以建议主表替换本轮手选项，清除本轮参考选择。仍须生成并评审正式初稿。"
            >
              <ListChecks size={15} />
              带入 {draft.recommended.length} 张主表及候选
            </button>
          )}
        </div>
      </div>
      {busy && (
        <div role="status" className="bm-notice">
          <Spinner />
          {busy === 'peer'
            ? '本机模型独立复核中…'
            : busy === 'file'
              ? '正在生成对照工作簿…'
              : '正在逐场景核对原答案…'}
        </div>
      )}
      {error && (
        <div className="pa-alert" role="alert">
          {error}
        </div>
      )}
      {check ? (
        summary(check.stats)
      ) : (
        <div className="bm-note">
          <b>仅看表和字段定义</b> · 已隐藏原 Mapping、访谈与历史案例。{draft.branches.length}{' '}
          个预测分支，尚未核对场景条件及取数逻辑。
        </div>
      )}
      <div className="bm-tools">
        <select
          disabled={!!busy}
          aria-label="切换盲测场景"
          value={index}
          onChange={(e) => go(+e.target.value)}
        >
          {pairs.map(({ branch: b, n: v, group: g }, i) => (
            <option key={i} value={i}>
              {g ? '原场景 ' + g.index + ' · ' + g.name + ' → ' : check ? '多出 · ' : ''}
              {b
                ? '分支 ' + v + ' · ' + b.main.join(' / ') + (b.side.length ? ' + ' + b.side[1] : '')
                : check
                  ? '未覆盖'
                  : '未识别主表'}
              {b && Object.values(b.rows).some((p) => p.checks?.length) ? ' · 有优先项' : ''}
            </option>
          ))}
        </select>
        <span className="bm-count">
          {visible.length} / {fields.length} 字段
        </span>
        <label className="bm-search">
          <ScanSearch size={14} />
          <input
            type="search"
            placeholder="查找字段、来源或诊断"
            aria-label="查找盲测字段"
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </label>
        <select aria-label="筛选盲测结果" value={focus} onChange={(e) => filter(e.target.value)}>
          <option value="">全部字段</option>
          {check && group && <option value="wrong">严格不一致</option>}
          <option value="missing">无取法建议</option>
          {priority.length > 0 && <option value="priority">优先复核</option>}
          <option value="risk">需要核实</option>
          {check && group && <option value="skip">未计严格分</option>}
        </select>
      </div>
      <div className="bm-explain">
        {check
          ? !group
            ? '多出预测分支，单列核对，不计原答案命中。'
            : !branch
              ? group.focus.kind +
                ' · ' +
                group.focus.owner +
                ' · ' +
                group.focus.ask +
                ' 明确答案均按未命中计。'
              : (group.anchor ? '主表在原来源中' : '缺少主表配对证据，按顺序对应') +
                ' · 原表 V' +
                draft.version +
                ' 仅供对照，未验证过滤条件及 SQL 等价性。'
          : branch
            ? branch.reason +
              ' · ' +
              branch.label +
              ' ' +
              branch.main.join(' / ') +
              (branch.side.length ? ' + ' + branch.side.join(' / ') : '')
            : '未识别可用主表，请核实业务名称和源端字典。'}
        {!!branch?.scope && <span className="bm-risk"> {branch.scope}</span>}
        {draft.truncated > 0 && (
          <span className="bm-risk"> 有 {draft.truncated} 个字段的检索结果被截断。</span>
        )}
      </div>
      {priority.length > 0 && (
        <div className="bm-priority">
          <button
            type="button"
            aria-pressed={focus === 'priority'}
            onClick={() => {
              filter(focus === 'priority' ? '' : 'priority')
              search('')
              expand('')
            }}
          >
            <ListFilter size={14} />
            {focus === 'priority' ? '显示全部字段' : '优先复核 ' + priority.length + ' 项'}
          </button>
          <span>
            {check && group
              ? '本分支优先项中，已给取法且可判定 ' +
                known.length +
                ' 项，与原表不符 ' +
                known.filter(({ r }) => !r?.exact).length +
                ' 项。'
              : '带入后取消优先项的预选，初稿和分数照常保留。'}
            展开字段查看核实问题。
          </span>
        </div>
      )}
      <div className="bm-scroll" key={index}>
        <table aria-label="初版 Mapping 逐字段核对">
          <thead>
            <tr>
              <th style={{ width: '21%' }}>目标字段</th>
              <th style={{ width: '25%' }}>首选来源</th>
              <th style={{ width: check ? '12%' : '16%' }}>建议取法</th>
              {check && <th style={{ width: '23%' }}>原 Mapping</th>}
              <th>{check ? '对照结论' : '候选依据及风险'}</th>
            </tr>
          </thead>
          <tbody>
            {visible.map(({ f, p, r }) => {
              const active = open === f.id
              return (
                <Fragment key={f.id}>
                  <tr className={active ? 'bm-active' : ''}>
                    <td>
                      <button
                        className="bm-field"
                        aria-expanded={active}
                        onClick={() => expand(active ? '' : f.id)}
                      >
                        {active ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                        <span>
                          <b>{f.name || f.field || f.id}</b>
                          <small>
                            {f.field} {f.key === 'Y' ? ' · PK' : ''}
                          </small>
                        </span>
                      </button>
                    </td>
                    <td>{cell(p?.pick)}</td>
                    <td>
                      <span className={p?.kind ? 'bm-rule' : 'bm-pending'}>{p?.kind || '待访谈'}</span>
                      {!!p?.checks?.length && (
                        <small className="bm-risk">{p.checks.map((c) => c.tag).join(' · ')}</small>
                      )}
                    </td>
                    {check && (
                      <td>
                        {r?.ref.rawSource.some(Boolean) && (
                          <div>
                            <b>{r.ref.rawSource.slice(1).filter(Boolean).join('.')}</b>
                            <small>{r.ref.rawSource[0]}</small>
                            {r.ref.implicitAlias && <small className="bm-risk">短限定符待确认</small>}
                          </div>
                        )}
                        <div className="bm-ref">
                          {r?.ref.rule || r?.ref.status || '无对应场景'} {r?.ref.value}
                        </div>
                      </td>
                    )}
                    <td>
                      {check ? (
                        <>
                          <span
                            className={'bm-verdict ' + (!r?.score ? 'bm-na' : r.exact ? 'bm-ok' : 'bm-off')}
                          >
                            {r?.error || '多出场景'}
                          </span>
                          {!r?.score && <small>{r?.hit ? '来源一致 · ' : ''}未计严格分</small>}
                        </>
                      ) : (
                        <>
                          {p?.why || '未覆盖'}
                          <small>{p?.risks.join(' · ')}</small>
                        </>
                      )}
                    </td>
                  </tr>
                  {active && (
                    <tr>
                      <td colSpan={check ? 5 : 4} className="bm-unfold">
                        <EvidencePanel
                          p={p}
                          r={r}
                          model={model}
                          disabled={!!busy}
                          other={peers[n + '-' + f.id]}
                          onReview={() => run('peer', f.id)}
                        />
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
        {!visible.length && (
          <div className="bm-empty">
            当前条件下没有字段。
            <button className="link" onClick={() => go(index)}>
              清除筛选
            </button>
          </div>
        )}
      </div>
      <div className="bm-foot">
        展开目标字段查看候选。带入会替换当前勾选与参考，候选仅作评审线索，生成初稿后仍需逐项核实。
      </div>
    </section>
  )
}
