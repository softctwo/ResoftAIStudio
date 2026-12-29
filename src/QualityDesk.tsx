import { QualitySweep } from './QualitySweep'
import { conditional } from './trigger-fields'
import { ConditionReview } from './ConditionReview'
import { PopulationReview } from './PopulationScope'
import { useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  ChevronRight,
  Copy,
  Download,
  FileSpreadsheet,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react'
import { useAccess } from './Access'
import { CLOSE_TEAM, standaloneCloseBlocked } from './issueClose'
import { formatTime } from './domain'
import { count } from './batch'

import { GovernBoard } from './GovernBoard'
import { checks, type Detail, type QualityProps, type Governance } from './quality'
import { QualityWizard, type Start } from './QualityWizard'
import { TestShell, TestTickets } from './TestShell'
import { SingleBasis } from './QualitySingle'
import { QualityTwins } from './QualityTwins'
import { WireBasis } from './QualityWire'
import { EvidenceRows } from './QualityRows'

function Outcome({
  project,
  actor,
  model,
  focus,
  run,
  showRulebook,
  showWire,
  investigate,
  visit,
  open,
  start,
  prompt,
  choose,
  download,
  showScope,
}: Pick<
  QualityProps,
  'project' | 'actor' | 'model' | 'focus' | 'visit' | 'open' | 'showRulebook' | 'showWire' | 'investigate'
> & {
  run: Detail
  start: (s: Start) => void
  prompt: (s: string) => void
  choose: (s: string) => void
  download: () => void
  showScope?: (ticket: string) => void
}) {
  const [tab, view] = useState(focus?.govern && focus.id === run.id ? 'govern' : 'rules')
  const [rule, select] = useState('')
  const [viewKey, reset] = useState(0)
  const [change, filter] = useState('')
  const access = useAccess()
  const s = run.summary!,
    c = s.coverage,
    plan = run.config.plan
  const sweep = s.sweep && !('reason' in s.sweep) ? s.sweep : null
  const latest = run.latest === run.id
  const [summary, update] = useState<Governance | null>()
  const gov = summary === undefined ? run.govern : summary
  const waiting = !!gov && (gov.run !== run.id || gov.pending > 0)
  const linked = run.tickets.filter((t) => t.status !== '已关闭')
  const legacy = !s.conditions && plan.rules.some((r) => conditional(r.check))
  const incomplete = legacy || !!s.unchecked || !!(!c.chain && run.parent)
  const keyGap = !(c.keyChain ?? c.chain)
  const noExamples = s.counts.some((v) => !v.checked && !s.conditions?.some((q) => q.id === v.id))
  const canClose =
    !legacy &&
    latest &&
    !s.issues &&
    !s.unchecked &&
    c.covered &&
    access.can('accept') &&
    linked.some((t) => t.status === '待复测')
  const inspect = (rule = '', change = '') => {
    select(rule)
    filter(change)
    reset((v) => v + 1)
    view('rows')
  }
  const values = [
    ['参检记录', count(s.rows), '条记录'],
    ['触发异常', count(s.bad), '条记录'],
    ['阻断问题', count(s.blockers), '项'],
    ['待闭环', count(linked.length), '张问题单'],
  ]
  return (
    <>
      <div className="qa-bar">
        <div className="qa-caption">
          <h2>
            <span className={'qa-tag ' + (s.issues ? 'bad' : incomplete ? 'watch' : 'ok')}>
              {s.issues ? '待复核' : incomplete ? '覆盖不足' : '未检出异常'}
            </span>{' '}
            {run.file}
            {run.config.source.sheet && ' / ' + run.config.source.sheet}
          </h2>
          <small>
            {run.actor}　·　{formatTime(run.created)}　·　业务键 {plan.keys.join(' + ') || '未指定'}　·　
            <span title={run.config.sha}>SHA-256 {run.config.sha.slice(0, 12)}</span>
          </small>
        </div>
        <div className="qa-line">
          {run.scopeTicket && showScope && (
            <button className="secondary" onClick={() => showScope(run.scopeTicket!)}>
              核验送测退回
            </button>
          )}
          {access.can('batch') && (
            <button className="secondary" onClick={() => start({ copy: run })}>
              <Copy size={15} />
              复用计划
            </button>
          )}
          {access.can('internal') && (
            <button className="secondary" onClick={() => prompt('download')}>
              <Download size={15} />
              内部底稿
            </button>
          )}
          {access.can('batch') && latest && (
            <button className="primary" onClick={() => start({ parent: run })}>
              <RotateCcw size={15} />
              发起复测
            </button>
          )}
          {!latest && run.latest && (
            <button className="primary" onClick={() => choose(run.latest)}>
              最新轮次
              <ArrowRight size={15} />
            </button>
          )}
        </div>
      </div>
      <SingleBasis cfg={run.config} report={run.summary?.singleReport} />
      {run.config.wire && (
        <WireBasis wire={run.config.wire} open={showWire}>
          <QualityTwins
            start={start}
            investigate={investigate}
            project={project}
            run={run}
            choose={choose}
            showWire={showWire}
            showRulebook={showRulebook}
          />
        </WireBasis>
      )}
      {run.config.mirror && (
        <div className="qa-note">
          首次计划来自同批{run.config.mirror.side === 'left' ? '本次' : '基准'}测试 · {run.config.mirror.file}{' '}
          · R{run.config.mirror.revision}　{run.config.mirror.fields.length} 列已核对　
          <button className="link" onClick={() => choose(run.config.mirror!.id)}>
            查看来源测试
            <ArrowUpRight size={14} />
          </button>
        </div>
      )}
      {run.config.book && (
        <div className="qa-note">
          <b>{run.config.book.reference}</b>　·　报告日 {run.config.book.day}　·　规则 R
          {run.config.book.revision}　
          {run.config.book.manual.length ? '另需人工核验 ' + run.config.book.manual.join('、') : ''}　
          {showRulebook && (
            <button className="link" onClick={() => showRulebook(run.config.book!.id)}>
              查看依据和问题
            </button>
          )}
        </div>
      )}
      <div className="qa-metrics">
        {values.map(([label, value, unit], i) => (
          <div key={label}>
            <span>{label}</span>
            <div>
              <strong>{value}</strong>
              <small>{unit}</small>
            </div>
            {i === 0 ? (
              <small>{count(s.evaluated)} 次规则检查</small>
            ) : i === 1 ? (
              <small>共 {count(s.issues)} 项异常</small>
            ) : i === 2 ? (
              <small>另有 {count(s.issues - s.blockers)} 项提示</small>
            ) : (
              <small>{run.tickets.length - linked.length} 张已关闭</small>
            )}
          </div>
        ))}
      </div>
      <p className="qa-note">尚未绑定制度规则包。本轮按已选规则执行，不能代替制度规则包。</p>
      {run.config.demo && <p className="qa-note">本轮为合成演练。演练通过不能写入正式验收结论。</p>}
      <PopulationReview report={s.population} value={plan.population} history />
      {run.parent && (
        <div className="qa-comparison">
          <div className="qa-line">
            <b>较上轮</b>
            <strong>
              {count(c.prior)} → {count(s.issues)}
            </strong>
            {Object.entries(s.changes).map(([k, n]) => (
              <button key={k} className="qa-chip" onClick={() => inspect('', k)}>
                {k} {count(n)} <ChevronRight size={13} />
              </button>
            ))}
          </div>
          <div className="qa-line">
            <span className={'qa-tag ' + (c.covered && !legacy ? 'ok' : 'watch')}>
              {c.covered && !legacy ? '业务键覆盖完整' : '覆盖不足'}
            </span>
            <small>
              新增键 {count(c.added)}　缺失键 {count(c.removed)}　未对齐行 {count(c.unknown)}　跳过旧异常{' '}
              {count(c.skipped)}
            </small>
          </div>
        </div>
      )}
      <ConditionReview project={project} run={run} />
      {legacy && (
        <div className="qa-warn">
          这轮使用了旧版条件规则，检查数和通过率包含未触发记录。请按原口径复测后再验收。
        </div>
      )}
      {(noExamples || keyGap) && (
        <div className="qa-warn">
          {noExamples ? '有规则没有可执行的样本。 ' : ''}
          {keyGap
            ? '未设业务键、存在空键或重复键，或历次复测缺行、跳过异常。请逐项核实，暂不可批量关闭。'
            : ''}
        </div>
      )}
      {canClose && waiting && (
        <div className="qa-verify">
          <ShieldCheck size={22} />
          <div>
            <b>本轮未检出异常，仍需核对分组整改</b>
            <p>
              {gov?.run !== run.id
                ? '请先同步本轮测试，核对各组原始业务键。'
                : '还有 ' + gov.pending + ' 组未完成核验，暂不能批量关闭规则问题。'}
            </p>
          </div>
          <button className="secondary" onClick={() => view('govern')}>
            核实整改
          </button>
        </div>
      )}
      {canClose && !waiting && (
        <div className="qa-verify">
          <ShieldCheck size={22} />
          <div>
            <b>复测已覆盖全部原业务键</b>
            <p>
              {standaloneCloseBlocked(access.team, project)
                ? CLOSE_TEAM
                : '确认处理措施和证据后，可关闭状态为「待复测」的关联问题。'}
            </p>
          </div>
          {!standaloneCloseBlocked(access.team, project) && (
            <button className="primary" onClick={() => prompt('close')}>
              确认复测
            </button>
          )}
        </div>
      )}
      {s.sweep && 'reason' in s.sweep && (
        <p className="qa-warn">未完成组成核对　{s.sweep.reason}。此项不改变规则检查记录。</p>
      )}
      {sweep && tab !== 'sweep' && (
        <div className="qsweep-callout">
          <div>
            <b>
              底层组成 · 核对 {count(sweep.checked)} 项，{count(sweep.changes)} 项有变化
            </b>
            <p>
              其中 {count(sweep.counts.quiet)} 项所在记录两轮均无规则异常，{count(sweep.counts.stable)}{' '}
              项连各路小计和笔数也未变。
              {sweep.counts.held > 0 ? '另有 ' + count(sweep.counts.held) + ' 项待核。' : ''}
            </p>
          </div>
          <button className="secondary" onClick={() => view('sweep')}>
            核对组成变化
            <ArrowRight size={14} />
          </button>
        </div>
      )}
      <div className="qa-tabs">
        <div>
          {[
            ['rules', '规则执行', run.rules],
            ['rows', '异常与复测', Object.values(s.changes).reduce((a, b) => a + b, 0)],
            ...(sweep ? [['sweep', '组成变化', sweep.rows]] : []),
            ['tasks', '关联问题', run.tickets.length],
            ['govern', '分组整改', gov ? gov.pending : ''],
          ].map(([v, text, n]) => (
            <button
              key={v}
              className={v === tab ? 'selected' : ''}
              onClick={() => {
                if (v === 'rows') inspect()
                else view(String(v))
              }}
            >
              {text} {n !== '' && <small>{count(Number(n))}</small>}
            </button>
          ))}
        </div>
        <div>
          {access.can('internal') && (
            <button className="link" onClick={download}>
              <FileSpreadsheet size={15} />
              导出规则
            </button>
          )}
          <button className="link" onClick={() => open(run.id)}>
            成果摘要
            <ArrowUpRight size={14} />
          </button>
        </div>
      </div>
      {tab === 'rules' ? (
        <>
          <div className="qa-scroll">
            <table>
              <thead>
                <tr>
                  {[
                    '编号',
                    '检查字段',
                    '规则与参数',
                    '级别',
                    '已检查',
                    '跳过',
                    '异常',
                    '通过率',
                    '检查口径',
                  ].map((v) => (
                    <th key={v}>{v}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {plan.rules.map((r, i) => {
                  const result = s.counts[i]
                  const trigger = s.conditions?.find((q) => q.id === r.id)
                  const review =
                    conditional(r.check) &&
                    (!trigger || !!(trigger.holds || trigger.unknown || !trigger.triggered))
                  const rate = result.checked
                    ? Math.floor(((result.checked - result.failed) / result.checked) * 10000) / 100
                    : 0
                  return (
                    <tr key={r.id}>
                      <td>
                        <b>{r.id}</b>
                        {run.config.book?.clauses[i] && (
                          <small title={run.config.book.clauses[i].text}>
                            {run.config.book.clauses[i].ref} · 第 {run.config.book.clauses[i].line} 行
                          </small>
                        )}
                      </td>
                      <td>{r.field}</td>
                      <td>
                        <span className="qa-cut" title={r.arg}>
                          {checks[r.check]?.[0]} {r.arg}
                        </span>
                      </td>
                      <td>
                        <span className={'qa-tag ' + (r.level === '阻断' ? 'hold' : 'watch')}>{r.level}</span>
                      </td>
                      <td>{count(result.checked)}</td>
                      <td>{count(result.skipped)}</td>
                      <td>
                        {result.failed ? (
                          <button className="qa-find" onClick={() => inspect(r.id)}>
                            {count(result.failed)} <ChevronRight size={13} />
                          </button>
                        ) : (
                          '0'
                        )}
                      </td>
                      <td>
                        {review ? (
                          <span className="qa-tag watch">待核</span>
                        ) : (
                          <div className="qa-rate">
                            <i>
                              <span style={{ width: rate + '%' }} />
                            </i>
                            {result.checked ? rate + '%' : '—'}
                          </div>
                        )}
                      </td>
                      <td>{r.message}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <small>
            规则依据　{plan.scope || '未填写'}　·　通过率只计入已检查的记录。点击异常数量可定位触发行。
          </small>
        </>
      ) : tab === 'sweep' && sweep ? (
        <QualitySweep key={run.id} project={project} run={run} audit={sweep} />
      ) : tab === 'rows' ? (
        <EvidenceRows
          key={viewKey}
          project={project}
          run={run}
          rule={rule}
          change={change}
          setRule={select}
          setChange={filter}
        />
      ) : tab === 'govern' ? (
        <GovernBoard
          project={project}
          run={run}
          actor={actor}
          model={model}
          visit={visit}
          choose={choose}
          update={update}
        />
      ) : (
        <TestTickets visit={visit} run={run} />
      )}
    </>
  )
}

export default function QualityDesk(props: QualityProps) {
  return <TestShell<Detail> {...props} Outcome={Outcome} Wizard={QualityWizard} />
}
