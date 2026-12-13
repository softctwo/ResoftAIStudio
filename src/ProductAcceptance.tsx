import { useEffect, useState } from 'react'
import { Check, ClipboardCheck, Download, FileCheck2, LockKeyhole, ShieldCheck, Table2 } from 'lucide-react'
import { useAccess } from './Access'
import { formatTime, saveBlob, today } from './domain'
import { Overlay, Spinner } from './common'
import { collab, memberName } from './Sharing'
import type { Item, FormProps } from './ProductDesk'
import './acceptance.css'

const modes = [
  {
    id: 'any',
    label: '代表项目回访',
    hint: '至少一个项目通过，且没有失败项。可在回访说明中填写外部验证依据。',
  },
  {
    id: 'all',
    label: '全项目回访',
    hint: '所有受影响项目均需回访通过，包含验收前新登记的项目。允许记录外部验证依据。',
  },
  {
    id: 'proof',
    label: '全项目逐项实测',
    hint: '每个项目对每项条件提交本轮新成果。演练、未完成、存在例外或早于本轮的结果无法作为通过依据。',
  },
]
type Criterion = { title: string; passed: number; failed: number; stale: number; untested: number }
export type Round = {
  scope: number
  passed: number
  failed: number
  stale: number
  pending: number
  ready: boolean
  criteria: Criterion[]
  policy: string
  label: string
  started: number
  closed: number
  decision: string
  stamp: string
  newProjects: number
}
type Outcome = { state: string; key?: string; digest?: string }
type Snapshot = Outcome & {
  criterion: string
  id?: string
  title?: string
  label?: string
  revision?: string
  summary?: string
  updated?: number
}
export type Trial = { build: string; environment: string; results: Snapshot[] }
type Candidate = {
  id: string
  key: string
  digest: string
  title: string
  revision: string
  summary: string
  label: string
  updated: number
  blocks: string[]
}
type Options = { items: Candidate[]; environments: string[] }

export function PolicyEditor({
  value,
  change,
  lines,
  set,
}: {
  value: string
  change: (v: string) => void
  lines: string
  set: (v: string) => void
}) {
  const count = lines.split('\n').filter((v) => v.trim()).length
  return (
    <div className="ac-policy">
      <label>
        验收方式
        <select value={value} onChange={(e) => change(e.target.value)}>
          {modes.map((m) => (
            <option key={m.id} value={m.id}>
              {m.label}
            </option>
          ))}
        </select>
      </label>
      <small>{modes.find((m) => m.id === value)?.hint} 提验后锁定方式与版本。</small>
      {value === 'proof' && (
        <label>
          验收条件 · {count} / 12 项
          <textarea
            value={lines}
            onChange={(e) => set(e.target.value)}
            rows={4}
            maxLength={4811}
            placeholder="每行一个可实测条件，勿填写客户名和原始数据"
          />
          <small>每行一项，单项最多 400 字。条件在公司内共享，实测说明只留在本项目。</small>
        </label>
      )}
    </div>
  )
}

function Meter({ data }: { data: Round }) {
  return (
    <div className="ac-meter" aria-hidden="true">
      {[data.passed, data.failed, data.stale, data.pending].map((num, i) => (
        <i key={i} style={{ flex: num }} />
      ))}
    </div>
  )
}

function decision(item: Item) {
  const r = item.round
  if (r.decision === '已验收') return '结论已归档'
  return (
    r.decision ||
    (item.status === '待验收'
      ? r.ready
        ? '可申请验收'
        : r.failed || r.stale
          ? '需复测'
          : '待回访'
      : '历史回访')
  )
}

export function Coverage({ item }: { item: Item }) {
  const [open, show] = useState(false)
  const r = item.round
  return (
    <div className="ac-box">
      <div className="pd-item-bar">
        <b>
          第 {item.cycle} 轮 · {r.label}
        </b>
        <span className={'bc-badge ' + (r.ready && r.decision !== '退回研发' ? 'ok' : 'warn')}>
          {decision(item)}
        </span>
      </div>
      <Meter data={r} />
      <div className="ac-legend">
        <span>通过 {r.passed}</span>
        <span>未通过 {r.failed}</span>
        <span>待重验 {r.stale}</span>
        <span>未反馈 {r.pending}</span>
      </div>
      {r.newProjects > 0 && <small>本轮结束后新增 {r.newProjects} 个项目，重新提验可纳入验证。</small>}
      {item.response === '待重验' && !r.closed && (
        <div className="pd-warning">本项目依据有变化，需更新回访。</div>
      )}
      {!!r.criteria.length && (
        <button className="link" onClick={() => show(true)}>
          <Table2 size={14} />
          查看逐项覆盖
        </button>
      )}
      {open && (
        <Overlay title="逐项覆盖" size="wide ac-report" onClose={() => show(false)}>
          <div className="ac-header">
            <ClipboardCheck size={22} />
            <div>
              <h3>{item.title}</h3>
              <small>
                第 {item.cycle} 轮 · {item.events.find((e) => e.state === '待验收')?.release || item.release}{' '}
                · {r.label} · {r.scope} 个项目
              </small>
            </div>
            <span className={'bc-badge ' + (r.ready ? 'ok' : 'warn')}>{decision(item)}</span>
          </div>
          <div className="ac-matrix">
            <table>
              <thead>
                <tr>
                  <th>验收条件</th>
                  <th>通过</th>
                  <th>未通过</th>
                  <th>待重验</th>
                  <th>未执行</th>
                  <th>本项目</th>
                </tr>
              </thead>
              <tbody>
                {r.criteria.map((c, i) => {
                  const local = item.comments.find((e) => e.cycle === item.cycle)?.trial?.results[i]?.state
                  return (
                    <tr key={i}>
                      <td>
                        <small>{String(i + 1).padStart(2, '0')}</small>
                        {c.title}
                      </td>
                      <td>
                        <b>
                          {c.passed} / {r.scope}
                        </b>
                      </td>
                      <td className={c.failed ? 'ac-red' : ''}>{c.failed}</td>
                      <td>{c.stale}</td>
                      <td>{c.untested}</td>
                      <td>
                        {item.response === '待重验' ? '请重核' : local || (item.involved ? '待反馈' : '—')}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <div className="ac-info">
            <LockKeyhole size={15} />
            {r.closed ? '结论已归档。' : '统计随最新执行结果更新，最终验收时复核材料完整性。'}
            未执行含未回访项目，其他项目只显示汇总数量。
          </div>
        </Overlay>
      )}
    </div>
  )
}

export function TrialRecord({ trial }: { trial: Trial }) {
  return (
    <details className="ac-log">
      <summary>
        {trial.build} · {trial.environment} · {trial.results.length} 项实测记录
      </summary>
      {trial.results.map((r, i) => (
        <div key={i}>
          <b>
            {r.state} · {r.criterion}
          </b>
          {r.digest && (
            <>
              <small>
                {r.label} · {r.title} · {r.revision}
              </small>
              <small>{r.summary}</small>
              <code>SHA-256 {r.digest}</code>
            </>
          )}
        </div>
      ))}
    </details>
  )
}

export function TrialDownload({ project, item }: { project: string; item: Item }) {
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  async function download() {
    try {
      wait(true)
      fail('')
      const file = await collab<{ encoded: string }>(project, 'trialRecord', {
        id: item.id,
        version: item.version,
      })
      saveBlob(
        new Blob([Uint8Array.from(atob(file.encoded), (c) => c.charCodeAt(0))], {
          type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        }),
        '本项目回访底稿-REQ-' + item.id.slice(0, 8).toUpperCase() + '-' + today() + '.xlsx',
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <>
      <button className="link" disabled={busy} onClick={download}>
        {busy ? <Spinner /> : <Download size={14} />}导出本项目回访底稿
      </button>
      {error && (
        <div role="alert" className="bw-error">
          {error}
        </div>
      )}
    </>
  )
}

export function TrialDialog({ item, state, cancel, saved }: FormProps) {
  const access = useAccess()
  const [actor, who] = useState(access.name || memberName())
  const [environment, where] = useState('')
  const [build, version] = useState('')
  const [verified, confirm] = useState(false)
  const [options, list] = useState<Options>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [note, write] = useState('')
  const [results, set] = useState<Outcome[]>(item.round.criteria.map(() => ({ state: '未执行' })))
  const passed = results.filter((x) => x.state === '通过' && !!x.key).length
  const failed = results.filter((x) => x.state === '未通过').length
  const verdict = passed === results.length ? '通过' : failed ? '未通过' : ''
  const ready =
    !!options &&
    !!actor.trim() &&
    !!note.trim() &&
    !!environment &&
    !!verdict &&
    verified &&
    build.trim() === item.release &&
    results.every((x) => x.state !== '通过' || !!x.key)
  const choices = options?.items.filter((x) => !x.blocks.length) || []
  const blocked = options?.items.filter((x) => !!x.blocks.length) || []
  useEffect(() => {
    let live = true
    collab<Options>(state.project, 'trialOptions', { id: item.id, version: item.version })
      .then((data) => {
        if (live) list(data)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [state.project, item.id, item.version])
  function update(i: number, r: Outcome) {
    set((prev) => prev.map((e, n) => (n === i ? r : e)))
  }
  async function save() {
    wait(true)
    fail('')
    try {
      await collab(state.project, 'feedback', {
        id: item.id,
        version: item.version,
        feedbackVersion: item.feedbackVersion,
        state: verdict,
        actor,
        note,
        trial: { build, verified, environment, results },
      })
      saved()
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  return (
    <Overlay
      title="登记逐项实测"
      size="wide ac-trial"
      onClose={() => {
        if (!busy) cancel()
      }}
      footer={
        <>
          <span className="ac-feedback">
            {verdict ? '本轮' + verdict : '待补结论'} · 通过 {passed} / {results.length}
          </span>
          <button className="secondary" disabled={busy} onClick={cancel}>
            取消
          </button>
          <button className="primary" disabled={busy || !ready} onClick={save}>
            {busy ? <Spinner /> : <Check size={15} />}提交回访
          </button>
        </>
      }
    >
      <div className="bw bc-form">
        <div className="ac-header">
          <ShieldCheck size={22} />
          <div>
            <h3>{item.title}</h3>
            <small>
              目标版本 {item.release} · 第 {item.cycle} 轮 · {formatTime(item.round.started)} 提验
            </small>
          </div>
          <span className="bc-badge">本项目私有</span>
        </div>
        <div className="ac-place">
          <label>
            实测版本
            <input
              placeholder="按实际构建填写"
              maxLength={60}
              value={build}
              onChange={(e) => {
                version(e.target.value)
                confirm(false)
              }}
            />
          </label>
          <label>
            验证环境
            <select
              value={environment}
              onChange={(e) => {
                where(e.target.value)
                confirm(false)
              }}
            >
              <option value="">请选择环境</option>
              {options?.environments.map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
          <label>
            经办人
            <input
              disabled={access.team}
              maxLength={40}
              value={actor}
              onChange={(e) => who(e.target.value)}
            />
          </label>
        </div>
        {build && build.trim() !== item.release && (
          <small className="ac-red">实测版本与目标版本 {item.release} 不一致</small>
        )}
        <div className="ac-count">
          <b>验收条件</b>
          {!options && !error ? (
            <Spinner />
          ) : (
            <span>
              {choices.length} 份成果可用 · {blocked.length} 份不可用
            </span>
          )}
        </div>
        {options && !choices.length && (
          <div className="ac-info">
            <FileCheck2 size={16} />
            请使用当前版本完成数据测试、合规校验、跨表勾稽、源表联调、工程回执或报送比对。未通过可直接记录原因。
          </div>
        )}
        {!!blocked.length && (
          <details className="ac-log">
            <summary>查看不可用原因</summary>
            {blocked.map((e) => (
              <div key={e.key}>
                <b>
                  {e.label} · {e.title} · {e.revision}
                </b>
                <small>{e.blocks.join(' · ')}</small>
              </div>
            ))}
          </details>
        )}
        <div className="ac-checks">
          {item.round.criteria.map((c, i) => {
            const entry = results[i]
            const candidate = choices.find((e) => e.key === entry.key)
            return (
              <section key={i}>
                <div className="ac-row">
                  <b>
                    <em>{String(i + 1).padStart(2, '0')}</em>
                    {c.title}
                  </b>
                  <select
                    aria-label={'第 ' + (i + 1) + ' 项结论'}
                    value={entry.state}
                    onChange={(e) => update(i, { state: e.target.value })}
                  >
                    <option>未执行</option>
                    <option disabled={!choices.length}>通过</option>
                    <option>未通过</option>
                  </select>
                </div>
                {entry.state === '通过' && (
                  <div className="ac-proof">
                    <select
                      aria-label={'第 ' + (i + 1) + ' 项成果'}
                      value={entry.key || ''}
                      onChange={(e) => {
                        const picked = choices.find((t) => t.key === e.target.value)
                        update(i, { state: '通过', key: picked?.key, digest: picked?.digest })
                      }}
                    >
                      <option value="">选择本轮验证成果</option>
                      {choices.map((v) => (
                        <option key={v.key} value={v.key}>
                          {v.label} · {v.title} · {v.revision} · {v.id.slice(0, 8)}
                        </option>
                      ))}
                    </select>
                    {candidate && (
                      <small>
                        <FileCheck2 size={14} />
                        {candidate.summary} · {formatTime(candidate.updated)}
                      </small>
                    )}
                  </div>
                )}
              </section>
            )
          })}
        </div>
        <label>
          回访说明
          <textarea
            value={note}
            onChange={(e) => write(e.target.value)}
            maxLength={1200}
            rows={3}
            placeholder="说明实测范围、验证步骤、结论及未通过原因，仅本项目可见"
          />
        </label>
        <label className="bw-check">
          <input type="checkbox" checked={verified} onChange={(e) => confirm(e.target.checked)} />
          已核对实测环境、构建版本及所选成果与验收条件一致
        </label>
        {error && (
          <div className="bw-error" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}
