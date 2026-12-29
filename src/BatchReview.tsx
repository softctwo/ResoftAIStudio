import { MergeTrace } from './ExtractMerge'
import { kinds, spec, type WireSource } from './wire'
import { description } from './reportGrid'
import { useAccess } from './Access'
import { CLOSE_TEAM, standaloneCloseBlocked } from './issueClose'
import { useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  CheckCheck,
  CircleAlert,
  CircleCheck,
  ClipboardCheck,
  Download,
  FileArchive,
  FileSpreadsheet,
  FileText,
  History,
  Info,
  LockKeyhole,
  ShieldCheck,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { formatTime, saveBlob } from './domain'
import { type Batch, type BatchesProps, batchApi, count, label, sides, sizes, versions } from './batch'
import { Badge, type Focus } from './BatchRecords'

type Props = BatchesProps & { run: Batch; update: () => void; current: boolean; navigate: (v: Focus) => void }

function Confirm({
  run,
  project,
  actor,
  close,
  review,
  done,
}: {
  run: Batch
  project: string
  actor: string
  close: () => void
  review: boolean
  done: () => void
}) {
  const access = useAccess()
  const [user, who] = useState(review && !access.team ? '' : actor)
  const [note, write] = useState('')
  const [exception, explain] = useState('')
  const [confirmed, ack] = useState(false)
  const [allowException, allow] = useState(false)
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const manual = review && run.checks.some((c) => c.label === '条件覆盖' && c.status === 'explain')
  const [conditionEvidence, writeEvidence] = useState('')
  const [checkedDetails, verify] = useState(false)
  const exceptional = run.checks.some((c) => c.status === 'explain')
  const tickets = run.links.filter((x) => !x.count && x.ticket.status === '待复测')
  async function commit() {
    wait(true)
    fail('')
    try {
      await batchApi(project, review ? 'review' : 'close', {
        id: run.id,
        actor: user,
        note,
        exception,
        confirmed,
        allowException,
        ...(manual ? { conditionEvidence, checkedDetails } : {}),
        versions: versions(run),
      })
      done()
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  return (
    <Overlay
      title={review ? '复核签收' : '确认复测结论'}
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={busy || !confirmed || (manual && (!checkedDetails || !conditionEvidence.trim()))}
            onClick={commit}
          >
            {busy ? <Spinner /> : <CheckCheck size={16} />}
            {review ? '确认签收' : '确认关闭 ' + tickets.length + ' 项'}
          </button>
        </>
      }
    >
      <div className="bw bc-form">
        <b>
          {run.name} · V{run.revision}
        </b>
        {review ? (
          <div className="bw-note">
            <LockKeyhole size={15} />
            签收后锁定本版验收记录与问题快照。经办人为 {run.actor}，请由另一位复核人员署名。
          </div>
        ) : (
          <div className="bw-note">
            <CircleCheck size={15} />
            本版核对、分组和规则检查未见差异。请核实这些问题的修复依据，确认后将逐条写入处理历史。
          </div>
        )}
        {!review && (
          <div className="bc-confirm-list">
            {tickets.map((t) => (
              <small key={t.ticket.id}>
                {t.reason} · {t.ticket.owner}
              </small>
            ))}
          </div>
        )}
        <label>
          {review ? '复核人' : '经办人'}
          <input
            maxLength={40}
            placeholder="填写真实姓名"
            value={user}
            disabled={access.team}
            onChange={(e) => who(e.target.value)}
          />
        </label>
        <label>
          {review ? '复核意见' : '复测结论'}
          <textarea
            rows={3}
            maxLength={1000}
            placeholder="记录核对依据、确认范围及结论"
            value={note}
            onChange={(e) => write(e.target.value)}
          />
        </label>
        {manual && (
          <>
            <label>
              逐笔复核底稿编号与核实依据
              <textarea
                rows={3}
                maxLength={300}
                value={conditionEvidence}
                placeholder="仅存入内部底稿。记录原异常、复核明细与签署依据"
                onChange={(e) => writeEvidence(e.target.value)}
              />
            </label>
            <label className="bw-check">
              <input type="checkbox" checked={checkedDetails} onChange={(e) => verify(e.target.checked)} />
              已逐笔核实原异常与本次明细，确认适用范围
            </label>
          </>
        )}
        {review && exceptional && (
          <>
            <label>
              可接受例外的依据
              <textarea
                rows={3}
                maxLength={1000}
                value={exception}
                onChange={(e) => explain(e.target.value)}
              />
            </label>
            <label className="bw-check">
              <input type="checkbox" checked={allowException} onChange={(e) => allow(e.target.checked)} />
              已确认所有须说明事项，按附说明签收
            </label>
          </>
        )}
        <label className="bw-check">
          <input type="checkbox" checked={confirmed} onChange={(e) => ack(e.target.checked)} />
          {review ? '我已逐项核对验收清单并确认材料范围' : '我已核实问题证据与本版复测数据'}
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

export function Acceptance({ run, project, actor, update, message, edit, current, navigate }: Props) {
  const access = useAccess()
  const [modal, open] = useState('')
  const pending = run.links.filter((l) => l.ticket.status !== '已关闭')
  const blocked = run.checks.some((c) => c.status === 'block')
  const s = run.summary
  const clean =
    run.parent &&
    !run.checks.some((c) => c.label === '条件覆盖' && c.status !== 'ok') &&
    !s.diff &&
    !s.groupDiff &&
    !s.failures &&
    !s.changes['已移除']
  const possible = clean && pending.some((l) => l.ticket.status === '待复测' && !l.count)
  function jump(reason: string) {
    if (reason.startsWith('触发范围 · '))
      return navigate({ view: 'checks', filter: reason.slice('触发范围 · '.length) })
    if (reason.startsWith('规则 · ')) return navigate({ view: 'checks', filter: reason.slice(5) })
    if (reason === '汇总不平') return navigate({ view: 'rollups', filter: 'diff' })
    if (reason === '已移除') return navigate({ view: 'changes', filter: reason })
    navigate({ view: 'results', filter: reason })
  }
  return (
    <div className="bc-accept">
      <section>
        <div className="bw-actions">
          <h3>验收检查</h3>
          {access.can('accept') && !run.reviewed && current && (
            <button
              className="primary"
              disabled={blocked || (access.team && actor === run.actor)}
              title={access.team && actor === run.actor ? '请由另一位复核成员签收' : ''}
              onClick={() => open('review')}
            >
              <ClipboardCheck size={16} />
              复核签收
            </button>
          )}
        </div>
        {run.checks.map((c) => (
          <div className={'bc-check ' + c.status} key={c.label}>
            {c.status === 'ok' ? <CircleCheck size={17} /> : <CircleAlert size={17} />}
            <b>{c.label}</b>
            <small>{c.note}</small>
            <span>{{ ok: '通过', block: '待整改', explain: '须说明' }[c.status]}</span>
          </div>
        ))}
        {!!run.reviewed ? (
          <div className="bc-approved">
            <h3>
              <ShieldCheck size={18} />
              {run.reviewed}
            </h3>
            <small>
              {run.review.actor} · {formatTime(run.review.created!)}
            </small>
            <p>{run.review.note}</p>
            {run.review.conditionEvidence && <p>逐笔复核底稿 · {run.review.conditionEvidence}</p>}
            {run.review.exception && <p>例外依据 · {run.review.exception}</p>}
          </div>
        ) : !current ? (
          <div className="bw-note">
            <Info size={15} />
            此版本已有后续复测，签收请进入最新版本。
          </div>
        ) : (
          <small className="bc-tip">请完成所有待整改项。须说明事项需提供核对依据，由复核人确认。</small>
        )}
        <details className="bc-timeline">
          <summary>
            <History size={15} />
            操作记录 · {run.events.length}
          </summary>
          {run.events.map((evt, i) => (
            <div key={i}>
              <small>
                {formatTime(evt.created)}　{evt.actor}
              </small>
              <b>{evt.action}</b>
              <p>{evt.note}</p>
            </div>
          ))}
        </details>
      </section>
      <section>
        <div className="bw-actions">
          <h3>关联问题 · {pending.length} 项未关闭</h3>
          {access.can('issue') && current && !run.reviewed && possible && !standaloneCloseBlocked(access.team, project) && (
            <button className="secondary" onClick={() => open('close')}>
              <CheckCheck size={15} />
              批量确认复测
            </button>
          )}
          {access.can('issue') && current && !run.reviewed && possible && standaloneCloseBlocked(access.team, project) && (
            <p className="bc-tip">{CLOSE_TEAM}</p>
          )}
        </div>
        {run.reviewed && (
          <div className="bc-tip">
            <LockKeyhole size={13} /> 签收时的问题快照
          </div>
        )}
        {!run.links.length && (
          <div className="bc-empty-cell">
            <CircleCheck size={24} />
            此批次尚未产生问题
          </div>
        )}
        {run.links.map((l) => (
          <div className="bc-case-line" key={l.ticket.id}>
            <div>
              <button className="bc-reason" disabled={!l.count} onClick={() => jump(l.reason)}>
                {l.reason}
                {l.count > 0 && <ArrowUpRight size={13} />}
              </button>
              <small>
                {l.ticket.category} · {l.ticket.owner} · 本版 {count(l.count)} 项
              </small>
              {run.reviewed && l.ticket.note && <small>{l.ticket.note}</small>}
            </div>
            <Badge text={l.ticket.status} />
            {access.can('issue') && !run.reviewed && (
              <button className="link" onClick={() => edit(l.ticket)}>
                处理
              </button>
            )}
          </div>
        ))}
      </section>
      {modal && (
        <Confirm
          review={modal === 'review'}
          run={run}
          project={project}
          actor={actor}
          close={() => open('')}
          done={() => {
            message(modal === 'review' ? '已锁定本版验收记录' : '复测结论已写入问题台账')
            open('')
            update()
          }}
        />
      )}
    </div>
  )
}

export function ExportBundle({
  run,
  project,
  actor,
  close,
  done,
}: {
  run: Batch
  project: string
  actor: string
  close: () => void
  done: () => void
}) {
  const access = useAccess()
  const [scope, set] = useState<'client' | 'internal'>(access.can('handover') ? 'client' : 'internal')
  const [confirmed, ack] = useState(false)
  const [note, write] = useState('')
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const internal = scope === 'internal'
  async function download() {
    wait(true)
    fail('')
    try {
      const response = await fetch('/api/batches/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: run.id, project, scope, confirmed, note, actor }),
      })
      if (!response.ok) throw Error((await response.json()).error || '生成交付包失败')
      if (response.headers.get('Content-Type') !== 'application/zip') throw Error('格式异常，请检查沙箱连接')
      saveBlob(
        await response.blob(),
        run.name.replace(/[^\p{L}\p{N} _-]/gu, '_') +
          '-V' +
          run.revision +
          (internal ? '-内部底稿' : '-客户摘要') +
          '.zip',
      )
      done()
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  return (
    <Overlay
      title={
        <>
          <FileArchive size={19} />
          导出交付包
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button className="primary" disabled={busy || (internal && !confirmed)} onClick={download}>
            {busy ? <Spinner /> : <Download size={15} />}
            {busy ? '正在生成' : '下载 ZIP'}
          </button>
        </>
      }
    >
      <div className="bw bc-form">
        <div>
          <b>
            {run.name} · V{run.revision}
          </b>
          　<Badge text={run.reviewed || '待复核'} />
        </div>
        {!run.reviewed && <small>当前报告会标明待复核，签收后请重新导出正式版本。</small>}
        <div className="bc-mode">
          <button
            disabled={!access.can('handover')}
            className={!internal ? 'active' : ''}
            onClick={() => set('client')}
          >
            <ShieldCheck size={17} />
            客户摘要
          </button>
          <button
            disabled={!access.can('internal')}
            className={internal ? 'active' : ''}
            onClick={() => set('internal')}
          >
            <LockKeyhole size={16} />
            内部底稿
          </button>
        </div>
        <div className="bc-pack">
          <p>
            <FileText size={16} />
            核对报告 · Word
          </p>
          <p>
            <FileSpreadsheet size={16} />
            核对分布、验收清单与材料指纹 · Excel
          </p>
          <p>
            <ClipboardCheck size={16} />
            逐文件 SHA-256 校验清单
          </p>
          {internal && (
            <p>
              <FileArchive size={16} />
              全量核对结果、差异原始行、规则异常、口径及问题处理记录
            </p>
          )}
        </div>
        {internal ? (
          <label className="bw-check">
            <input type="checkbox" checked={confirmed} onChange={(e) => ack(e.target.checked)} />
            我确认底稿包含业务主键、金额、文件名和内部记录，仅用于获授权的项目环境。
          </label>
        ) : (
          <>
            <small>
              摘要含批次名称、日期、统计数量与材料指纹，不含客户逐笔数据、源文件名和内部处理记录。请检查批次名称与下方说明。
            </small>
            <label>
              对外交付说明{run.reviewed === '附说明签收' ? '（必填）' : '（可选）'}
              <textarea
                value={note}
                onChange={(e) => write(e.target.value)}
                maxLength={600}
                rows={3}
                placeholder="只填写已核准可对外披露的说明"
              />
            </label>
          </>
        )}
        {error && (
          <div className="bw-error" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}

export function Basis({
  project,
  run,
  openExtract,
  close,
  copy,
  current,
}: {
  project: string
  run: Batch
  openExtract: (id: string) => void
  close: () => void
  copy: () => void
  current: boolean
}) {
  const rights = useAccess()
  const cfg = run.config
  const pairs = cfg.wire
    ? cfg.wire.columns.map((row) => [
        kinds[row.kind] + (row.required ? ' · 必填' : ''),
        row.left || '—',
        row.right || '—',
        row.note,
      ])
    : [
        ...cfg.keys.map((p) => ['主键', p.left, p.right]),
        ...cfg.groups.map((p) => ['汇总维度', p.left, p.right]),
        ...cfg.fields.map((p) => ['比对属性', p.left, p.right]),
        [
          '金额',
          cfg.value.left + '（' + cfg.units.left + '）',
          cfg.value.right + '（' + cfg.units.right + '）',
        ],
        ['报送日', cfg.dates.left || '手工确认', cfg.dates.right || '手工确认'],
      ]
  return (
    <Overlay
      title="材料与核对口径"
      size="wide"
      onClose={close}
      footer={
        <>
          <button className="secondary" onClick={close}>
            关闭
          </button>
          <button className="primary" disabled={!rights.can('batch')} onClick={copy}>
            复用口径新建
            <ArrowRight size={15} />
          </button>
        </>
      }
    >
      <div className="bw bc-form">
        <div>
          <b>
            {run.name} · V{run.revision}
          </b>
          <small>
            {run.family.slice(0, 8).toUpperCase()} · {current ? '最新版本' : '历史版本'} · {run.date} ·{' '}
            {run.scheme}
          </small>
        </div>
        {cfg.grid && (
          <div className="bc-basis">
            <b>
              报表 {cfg.grid.report} · 机构 {cfg.grid.org} · {cfg.grid.currency}
            </b>
            <small>
              按行码与列码对齐 {count(cfg.grid.summary.matched)} 个指标，原格移动{' '}
              {count(cfg.grid.summary.moved)} 个。{cfg.grid.note}
            </small>
            <code>预检 SHA-256　{cfg.grid.stamp}</code>
          </div>
        )}
        {sides.map((s) => (
          <div className="bc-basis" key={s}>
            <b>
              {label(s)} · {run.docs[s].name}
            </b>
            <small>
              {sizes(run.docs[s].size)}　{cfg[s].sheet || run.docs[s].encoding.toUpperCase()}　
              {cfg.wire
                ? spec(cfg[s] as WireSource) + ' · ' + cfg.wire.headers[s].length + ' 列'
                : cfg.grid
                  ? description(cfg.grid.layouts[s]) + ' · ' + count(cfg.grid.sources[s].count) + ' 格'
                  : '表头第 ' +
                    cfg[s].header +
                    ' 行 ' +
                    (run.summary.profiles ? count(run.summary.profiles[s].rows) + ' 条记录' : '')}
            </small>
            <code>SHA-256　{run.docs[s].sha}</code>
            {run.docs[s].mergeId && <MergeTrace project={project} id={run.docs[s].mergeId!} />}
            {run.docs[s].extractId && (
              <button className="link" onClick={() => openExtract(run.docs[s].extractId!)}>
                追溯源表联调
                <ArrowRight size={14} />
              </button>
            )}
          </div>
        ))}
        <div className="bw-sample">
          <table>
            <thead>
              <tr>
                <th>配对</th>
                <th>本次</th>
                <th>基准</th>
                {cfg.wire && <th>排除依据</th>}
              </tr>
            </thead>
            <tbody>
              {pairs.map((r, i) => (
                <tr key={i}>
                  {r.map((v, j) => (
                    <td key={j}>{v}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <small>
          {cfg.wire ? (
            cfg.value.left ? (
              '本次主金额单位 ' + cfg.units.left + ' · 基准主金额单位 ' + cfg.units.right + ' · 精确换算到元'
            ) : (
              '未指定主金额'
            )
          ) : (
            <>
              容差按元计算　逐笔 {cfg.tolerance}　汇总 {cfg.groupTolerance}　附加规则 {cfg.rules.length} 条
            </>
          )}
        </small>
        {cfg.rules.map((r) => (
          <small key={r.id}>
            {r.id} · {r.field} · {r.check} {r.arg} · {r.message}
          </small>
        ))}
        {run.sha && <code>结果 SHA-256　{run.sha}</code>}
      </div>
    </Overlay>
  )
}
