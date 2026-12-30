import { useState } from 'react'
import {
  ArrowUpRight,
  ChevronRight,
  Copy,
  Download,
  FileSpreadsheet,
  GitCompareArrows,
  RotateCcw,
  Sparkles,
} from 'lucide-react'
import { useAccess } from './Access'
import { CLOSE_TEAM, standaloneCloseBlocked } from './issueClose'
import { TestShell, TestTickets, type OutcomeProps } from './TestShell'
import { CrossWizard } from './CrossWizard'
import { CrossRows, type Scope } from './CrossRows'
import { ReadPlan } from './CrossPlan'
import { cross, type CrossRun, type Tips } from './cross'
import type { QualityProps } from './quality'
import { formatTime } from './domain'
import { count } from './batch'
import { Spinner } from './common'
import './cross.css'

function Outcome({
  run,
  project,
  visit,
  start,
  prompt,
  model,
  open,
  download,
  choose,
}: OutcomeProps<CrossRun>) {
  const access = useAccess()
  const s = run.summary!,
    p = run.config.plan
  const [tab, show] = useState('核对概览')
  const [scope, select] = useState<Scope>({})
  const [index, set] = useState(0)
  const [advice, offer] = useState<Tips>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [note, setNote] = useState('')
  const regime = run.regime
  const current = run.latest === run.id
  const outstanding = run.tickets.filter((t) => t.status !== '已关闭')
  const close =
    current &&
    !s.issues &&
    s.coverage.covered &&
    access.can('accept') &&
    outstanding.some((t) => t.status === '待复测')
  function locate(next: Scope) {
    select(next)
    set((v) => v + 1)
    show('逐组核算')
  }
  async function analyze() {
    wait(true)
    fail('')
    try {
      offer(await cross<Tips>(project, 'analyze', { id: run.id, model }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function reviewEdition() {
    wait(true)
    fail('')
    try {
      await cross(project, 'reviewEdition', {
        id: run.id,
        confirmed: true,
        note,
        actor: run.actor,
        edition: regime?.current,
      })
      choose(run.id)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const metrics: [string, number, string][] = [
    ['来源记录', s.rows, p.sources.length + ' 张表'],
    ['分组总数', s.groups, count(s.bad) + ' 组异常'],
    ['核对次数', s.checks, p.rules.length + ' 条关系'],
    ['异常项', s.issues, count(s.blockers) + ' 项阻断'],
  ]
  return (
    <>
      <div className="qa-bar">
        <div className="qa-caption">
          <h2>
            <GitCompareArrows size={18} />
            {run.name}
            {run.demo && <span className="qa-tag">合成演练</span>}
          </h2>
          <small>
            {p.date}　·　{p.keys?.join(' + ')}　·　{run.actor}　·　{formatTime(run.created)}
            {run.config.edition
              ? `　·　${run.config.edition.title} ${run.config.edition.version}`
              : '　·　未绑定制度版本'}
          </small>
        </div>
        <div className="qa-line">
          <button className="link" onClick={() => open(run.id)}>
            执行记录 <ArrowUpRight size={14} />
          </button>
          {access.can('batch') && (
            <button className="secondary" onClick={() => start({ copy: run })}>
              <Copy size={14} />
              复用计划
            </button>
          )}
          {current
            ? access.can('batch') && (
                <button className="primary" onClick={() => start({ parent: run })}>
                  <RotateCcw size={14} />
                  发起勾稽复测
                </button>
              )
            : run.latest && (
                <button className="secondary" onClick={() => choose(run.latest)}>
                  转到最新一轮
                </button>
              )}
        </div>
      </div>
      <div className="qa-metrics">
        {metrics.map(([label, n, text], i) => (
          <div key={label}>
            <span>{label}</span>
            <div>
              <strong className={i === 3 && n ? 'cr-issue' : ''}>{count(n)}</strong>
              <small>{text}</small>
            </div>
          </div>
        ))}
      </div>
      {regime && regime.state !== '已绑定' && regime.state !== '已复核' && (
        <div className="qa-warn">
          {regime.message}
          {regime.state === '待复核' && access.can('accept') && (
            <div className="qa-line">
              <input
                value={note}
                maxLength={400}
                placeholder="填写按当前制度版本复核原计划的说明"
                onChange={(e) => setNote(e.target.value)}
              />
              <button className="secondary" disabled={busy || !note.trim()} onClick={() => void reviewEdition()}>
                确认制度复核
              </button>
            </div>
          )}
        </div>
      )}
      {regime?.state === '已复核' && regime.current && (
        <div className="qa-note">
          已按当前制度版本 {regime.current.version} 复核原计划。原绑定版本为 {regime.edition?.version}。
        </div>
      )}
      {error && <div className="form-error">{error}</div>}
      {run.parent && (
        <div className="qa-line">
          <b>对照上轮</b>
          {Object.entries(s.changes).map(([label, n]) => (
            <button key={label} className="qa-chip" onClick={() => locate({ state: 'all', change: label })}>
              {label} {count(n)}
              <ChevronRight size={12} />
            </button>
          ))}
          <span className={'qa-tag ' + (s.coverage.covered ? 'ok' : 'bad')}>
            {s.coverage.covered ? '上轮分组均已覆盖' : count(s.coverage.missing) + ' 组缺失'}
          </span>
        </div>
      )}
      {close && (
        <div className="qa-bar qa-note">
          <span>
            {standaloneCloseBlocked(access.team, project)
              ? CLOSE_TEAM
              : '本轮分组核对未检出异常。请核实修复依据，并确认逐笔数据范围。'}
          </span>
          {!standaloneCloseBlocked(access.team, project) && (
            <button className="secondary" onClick={() => prompt('close')}>
              确认复测结论
            </button>
          )}
        </div>
      )}
      <div className="qa-tabs">
        <div>
          {['核对概览', '逐组核算', '执行口径', '关联问题'].map((v) => (
            <button
              key={v}
              className={tab === v ? 'selected' : ''}
              onClick={() => {
                if (v === '逐组核算' && tab !== v) locate({})
                else show(v)
              }}
            >
              {v}
              {v === '关联问题' && <small>{run.tickets.length}</small>}
            </button>
          ))}
        </div>
        {access.can('internal') && (
          <div>
            <button className="link" onClick={download}>
              <FileSpreadsheet size={14} />
              导出计划
            </button>
            <button className="link" onClick={() => prompt('download')}>
              <Download size={14} />
              内部底稿
            </button>
          </div>
        )}
      </div>
      {tab === '核对概览' ? (
        <>
          {s.issues > 0 && (
            <div className="cr-guidance">
              <div className="qa-bar">
                <div className="qa-line">
                  {Object.entries(s.reasons)
                    .filter(([k]) => k !== '通过')
                    .map(([reason, n]) => (
                      <button
                        className="qa-chip"
                        key={reason}
                        onClick={() => locate({ state: 'failed', reason })}
                      >
                        {reason} {count(n)}
                        <ChevronRight size={13} />
                      </button>
                    ))}
                </div>
                <button className="link" disabled={busy} onClick={analyze}>
                  {busy ? <Spinner /> : <Sparkles size={15} />}生成排查顺序
                </button>
              </div>
              {error && (
                <div className="form-error" role="alert">
                  {error}
                </div>
              )}
              {advice && (
                <div className="cr-advice">
                  <small>
                    {advice.mode}　·　仅使用异常类别和次数，建议需人工核实。{advice.notice}
                  </small>
                  {advice.options.map((v, i) => (
                    <div key={v.reason}>
                      <b>
                        {i + 1}. {v.title}
                      </b>
                      <p>{v.note}</p>
                      <button className="link" onClick={() => locate({ state: 'failed', reason: v.reason })}>
                        查看 {count(v.count)} 项 <ChevronRight size={13} />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
          <div className="qa-scroll">
            <table className="cr-summary">
              <thead>
                <tr>
                  {[
                    '关系',
                    '检查目标',
                    '表达式',
                    '容差',
                    '级别',
                    '最大绝对差',
                    '核对组数',
                    '异常',
                    '操作',
                  ].map((x) => (
                    <th key={x}>{x}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {p.rules.map((r, i) => {
                  const v = s.counts[i]
                  return (
                    <tr key={r.id}>
                      <td>
                        <b>{r.id}</b>
                      </td>
                      <td title={r.ref}>{r.message}</td>
                      <td>
                        <code>{r.field}</code>
                      </td>
                      <td>
                        {r.tolerance} {r.unit}
                      </td>
                      <td>
                        <span className={'qa-tag ' + (r.level === '阻断' ? 'hold' : 'watch')}>{r.level}</span>
                      </td>
                      <td>{v.peak === null ? '—' : v.peak + ' ' + r.unit}</td>
                      <td>{count(v.checked)}</td>
                      <td>
                        {v.failed ? (
                          <button className="qa-find" onClick={() => locate({ state: 'failed', rule: r.id })}>
                            {count(v.failed)}
                            <ChevronRight size={13} />
                          </button>
                        ) : (
                          <span className="qa-tag ok">通过</span>
                        )}
                      </td>
                      <td>
                        <button className="link" onClick={() => locate({ state: 'all', rule: r.id })}>
                          核查 {r.id}
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <small>
            最大绝对差按可计算分组统计，不等式按方向判断。无匹配、数值无效或单值重复的组保留原始证据。
          </small>
          <div className="cr-profile">
            {p.sources.map((source) => {
              const profile = s.profiles[source.id]
              return (
                <div key={source.id}>
                  <b>
                    {source.id}　{source.name}
                  </b>
                  <p>
                    读取 {count(profile.rows)} 行　·　未纳入 {count(profile.excluded)} 行
                  </p>
                  {p.metrics
                    .filter((m) => m.source === source.id)
                    .map((m) => {
                      const stats = s.metrics[m.id]
                      return (
                        <div key={m.id}>
                          <span>
                            {m.id} · {m.name}
                          </span>
                          <small>
                            {count(stats.matched)} 行{stats.invalid ? '，无效 ' + count(stats.invalid) : ''}
                          </small>
                        </div>
                      )
                    })}
                </div>
              )
            })}
          </div>
        </>
      ) : tab === '逐组核算' ? (
        <CrossRows key={index} run={run} project={project} scope={scope} />
      ) : tab === '执行口径' ? (
        <ReadPlan config={run.config} />
      ) : (
        <TestTickets run={run} visit={visit} />
      )}
    </>
  )
}

export default function CrossDesk(props: QualityProps) {
  return <TestShell<CrossRun> matrix {...props} Outcome={Outcome} Wizard={CrossWizard} />
}
