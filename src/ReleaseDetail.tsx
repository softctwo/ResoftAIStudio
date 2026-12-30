import { useEffect, useState } from 'react'
import {
  ArrowUpRight,
  CheckCircle2,
  Download,
  LockKeyhole,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { api, formatTime } from './domain'
import { sizes } from './batch'
import { useAccess } from './Access'
import {
  releaseApi,
  exportRelease,
  stage,
  styleFor,
  running,
  type Release,
  type Props,
  type Review,
  type Start,
} from './release'

function Decision({
  row,
  op,
  project,
  actor,
  close,
  done,
}: {
  row: Release
  op: string
  project: string
  actor: string
  close: () => void
  done: () => void
}) {
  const access = useAccess()
  const [name, sign] = useState(actor)
  const [result, select] = useState('')
  const [note, write] = useState('')
  const [observed, setObserved] = useState(row.verify?.collected.observedVersion || '')
  const [health, setHealth] = useState(row.verify?.collected.health || '')
  const [digest, setDigest] = useState(row.verify?.collected.sha256 || '')
  const [confirmed, agree] = useState(false)
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const approve = op === 'approve',
    resolve = op === 'resolve',
    collect = op === 'collect'
  const label = approve
    ? row.mode === 'package'
      ? '确认工程包版本'
      : '确认远程发布'
    : collect
      ? '采集核实回执'
      : resolve
        ? '登记核实结果'
        : op === 'reject'
          ? '退回预检'
          : '撤回预检'
  async function proceed() {
    wait(true)
    fail('')
    const data = {
      id: row.id,
      project,
      actor: name,
      note,
      result,
      observedVersion: observed,
      health,
      sha256: digest,
    }
    try {
      if (approve) {
        if (!confirmed) return
        await api('confirm', { ...data, previewId: row.preflight.previewId })
      } else await releaseApi(project, op, data)
      done()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={
        <>
          <ShieldAlert size={19} />
          {label}
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      size="rl-plan"
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={
              busy ||
              !name.trim() ||
              !note.trim() ||
              (resolve && !result) ||
              (collect && (!health || (health === 'UP' && !observed.trim()))) ||
              (approve && !confirmed)
            }
            onClick={proceed}
          >
            {busy ? <Spinner /> : null}
            {approve ? (row.mode === 'package' ? '确认并切换版本' : '确认并连接服务器') : label}
          </button>
        </>
      }
    >
      <div className="rl rl-stack">
        <div className={'rl-note ' + (approve ? 'warn' : '')}>
          <b>
            {row.target} · {row.version}　{row.change}
          </b>
          {approve && (
            <>
              <p>
                {row.mode === 'package'
                  ? '将切换本项目已登记的工程包版本。请核对版本号和文件摘要后再确认。本次不连接客户库。'
                  : '将发送已登记的 JAR，切换当前版本并重启服务。仅制品支持自动回退。核对变更窗口、地址和文件摘要后再确认。'}
              </p>
              <p>{row.preflight.rows?.[0]?.[2]}</p>
              <code>{row.preflight.artifact?.sha256}</code>
              <small>预检有效至 {formatTime(row.expires)} 北京时间</small>
            </>
          )}
          {collect && (
            <p>按只读步骤核对当前版本、健康端点和制品摘要。本次不会连接服务器，也不会切换或重启。</p>
          )}
          {resolve && <p>人工记录仅用于标注现场核实结果，不会再次连接服务器。关联问题继续由责任人跟进。</p>}
          {!resolve && !collect && !approve && <p>该预检将失效，不会连接服务器。修改后可重新提交。</p>}
        </div>
        {collect && (
          <>
            <ol className="rl-steps">
              {(row.verify?.steps || []).map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
            <p>
              本次目标版本 {row.verify?.candidate || row.version}
              {row.verify?.previous ? `　·　上次成功版本 ${row.verify.previous}` : '　·　尚无上次成功版本'}
            </p>
            <label>
              观察到的版本
              <input
                value={observed}
                maxLength={40}
                placeholder={health && health !== 'UP' ? '无在用版本时可留空' : ''}
                onChange={(e) => setObserved(e.target.value)}
              />
            </label>
            <label>
              健康检查
              <select value={health} onChange={(e) => setHealth(e.target.value)}>
                <option value="">请选择</option>
                <option>UP</option>
                <option>DOWN</option>
                <option>无法确认</option>
              </select>
            </label>
            <label>
              制品摘要 · 可选
              <input value={digest} maxLength={64} onChange={(e) => setDigest(e.target.value)} />
            </label>
          </>
        )}
        {resolve && (
          <>
            <p>
              核实回执　{row.verify?.collected.observedVersion || '无在用版本'}　·　{row.verify?.collected.health}
              {row.verify?.collected.sha256 ? `　·　${row.verify.collected.sha256}` : ''}
            </p>
            <label>
              现场结果
              <select value={result} onChange={(e) => select(e.target.value)}>
                <option value="">请选择</option>
                <option>已核实原版本运行</option>
                <option>已核实新版本运行</option>
                <option>已隔离服务并转人工处理</option>
              </select>
            </label>
          </>
        )}
        <label>
          操作人
          <input value={name} disabled={access.team} maxLength={40} onChange={(e) => sign(e.target.value)} />
        </label>
        <label>
          {approve ? '审批意见' : collect ? '只读核实说明' : resolve ? '核实依据' : '处理原因'}
          <textarea value={note} rows={3} maxLength={800} onChange={(e) => write(e.target.value)} />
        </label>
        {approve && (
          <label className="rl-confirm">
            <input type="checkbox" checked={confirmed} onChange={(e) => agree(e.target.checked)} />
            {row.mode === 'package'
              ? '已核对本项目工程包版本、摘要和回退安排。'
              : '已获得本次远程变更授权，并核实目标、制品、恢复预案和验证依据。'}
          </label>
        )}
        {approve && (
          <p>团队模式须由另一位有确认权限的成员审批，提交人不能确认自己的预检。</p>
        )}
        {error && <div className="form-error">{error}</div>}
      </div>
    </Overlay>
  )
}

export function ReleaseDetail({
  project,
  actor,
  focus,
  model,
  visit,
  changed,
  start,
  close,
}: Props & {
  focus: string
  start: (s: Start) => void
  close: () => void
}) {
  const access = useAccess()
  const [detail, show] = useState<Release>()
  const [mode, prompt] = useState('')
  const [version, tick] = useState(0)
  const [error, fail] = useState('')
  const [busy, wait] = useState('')
  const [advice, report] = useState<Review>()
  const refresh = () => {
    report(undefined)
    tick((v) => v + 1)
  }
  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout>
    async function get(follow = false) {
      try {
        const row = await releaseApi<Release>(project, 'detail', { id: focus })
        if (!active) return
        show(row)
        fail('')
        if (running(row.state)) timer = setTimeout(() => get(true), 850)
        else if (row.state === 'waiting')
          timer = setTimeout(
            () => get(),
            Math.min(20000, Math.max(1000, row.expires * 1000 - Date.now() + 200)),
          )
        if (follow && !running(row.state)) changed()
      } catch (e) {
        if (active) fail((e as Error).message)
      }
    }
    void get()
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [focus, project, version])
  async function action(type: string) {
    wait(type)
    fail('')
    try {
      if (type === 'export') await exportRelease(project, 'export', focus)
      else if (type === 'ticket') await exportRelease(project, 'ticket', focus)
      else report(await releaseApi<Review>(project, 'advise', { id: focus, model }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  const row = detail
  const waiting = row?.state === 'waiting'
  const standalone = waiting && !access.team
  const approve = waiting && access.team && access.can('confirm') && !row?.own
  const proof = row?.plan.proof
  const artifact = row?.preflight.artifact
  const advise = () => action('advise')
  return (
    <Overlay
      title={
        row ? (
          <>
            {stage[row.mode]} · {row.target} / {row.version}{' '}
            <span className={'rl-state ' + styleFor(row.state)}>{row.resolution ? '已人工核实' : row.label}</span>
          </>
        ) : (
          '发布记录'
        )
      }
      size="rl-detail"
      onClose={close}
      footer={
        row ? (
          <>
            <button className="secondary" onClick={close}>
              返回发布记录
            </button>
            {waiting && access.can('deploy') && row.own && (
              <button className="secondary" onClick={() => prompt('withdraw')}>
                撤回
              </button>
            )}
            {approve && (
              <button className="secondary" onClick={() => prompt('reject')}>
                退回
              </button>
            )}
            {approve && (
              <button className="primary" disabled={!!row.holds.length} onClick={() => prompt('approve')}>
                <LockKeyhole size={15} />
                核对发布信息
              </button>
            )}
            {access.can('confirm') && !row.resolution && ['uncertain', 'recovered'].includes(row.state) && (
              <>
                <button
                  className={row.verify?.collected.health ? 'secondary' : 'primary'}
                  onClick={() => prompt('collect')}
                >
                  采集核实回执
                </button>
                {row.verify?.collected.health ? (
                  <button className="primary" onClick={() => prompt('resolve')}>
                    登记核实结果
                  </button>
                ) : null}
              </>
            )}
            {access.can('deploy') && !waiting && !running(row.state) && row.mode !== 'local' && (
              <button
                className="secondary"
                onClick={() => start({ mode: row.mode, target: row.target, copy: row })}
              >
                {row.mode === 'drill' ? '再次演练' : '重新预检'}
              </button>
            )}
          </>
        ) : null
      }
    >
      <div className="rl rl-stack">
        {error && <div className="form-error">{error}</div>}
        {!row ? (
          !error && <Spinner />
        ) : (
          <>
            <div className="rl-line rl-actions">
              <b>
                {row.change || '记录 ' + row.id.slice(0, 8).toUpperCase()}　·　{row.actor}　·　
                {formatTime(row.created)}
              </b>
              <div className="rl-buttons">
                <button className="link" onClick={refresh}>
                  <RefreshCw size={14} />
                  刷新
                </button>
                <button className="link" onClick={() => visit('task', row.id)}>
                  任务详情 <ArrowUpRight size={14} />
                </button>
                {access.can('internal') && (
                  <>
                    <button className="link" disabled={!!busy} onClick={() => action('export')}>
                      {busy === 'export' ? <Spinner /> : <Download size={15} />}发布记录表
                    </button>
                    {(row.mode === 'ssh' || row.mode === 'package') && (
                      <button className="link" disabled={!!busy} onClick={() => action('ticket')}>
                        {busy === 'ticket' ? <Spinner /> : <Download size={15} />}导出变更单
                      </button>
                    )}
                  </>
                )}
              </div>
            </div>
            <div className={'rl-note ' + (styleFor(row.state) === 'risk' ? 'warn' : '')}>
              <b>
                {running(row.state) && <Spinner />} {row.summary}
              </b>
              {waiting && (
                <small>
                  预检有效至 {formatTime(row.expires)} 北京时间{' '}
                  {access.team && row.own ? ' · 需另一位有权限的成员确认' : ''}
                </small>
              )}
              {standalone && (
                <p>发布确认须启用团队模式，并由另一位有确认权限的成员审批。单机模式可做预检、撤回、本地沙箱和离线演练，但不能确认远程发布或切换工程包。</p>
              )}
              {row.receipt.code != null && (
                <small>
                  模拟接收端返回码 {row.receipt.code}　·　模拟在用版本 {row.receipt.version || '未知'}
                </small>
              )}
              {!!row.verify?.steps.length && !row.resolution && (
                <div className="rl-verify">
                  <b>只读核实步骤</b>
                  <ol className="rl-steps">
                    {row.verify.steps.map((step) => (
                      <li key={step}>{step}</li>
                    ))}
                  </ol>
                  {row.verify.collected.health ? (
                    <p>
                      已采集回执　{row.verify.collected.observedVersion || '无在用版本'}　·　{row.verify.collected.health}
                    </p>
                  ) : (
                    <p>核实前须先采集观察版本和健康状态。工作台不会据此自动改写远程结论。</p>
                  )}
                </div>
              )}
              {row.resolution && <p>人工核实　{row.resolution}</p>}
              {row.holds.map((s) => (
                <p key={s}>{s}</p>
              ))}
              {row.ticket && (
                <button className="link" onClick={() => visit('case', row.ticket)}>
                  查看关联实施问题 <ArrowUpRight size={14} />
                </button>
              )}
            </div>
            {(row.mode === 'ssh' || row.mode === 'package') && (
              <div className="rl-facts">
                {row.preflight.rows?.[0]?.[0] === '目标环境' && (
                  <div>
                    目标<b>{row.preflight.rows[0][2]}</b>
                  </div>
                )}
                <div>
                  审批
                  <b>
                    {row.reviewer || '—'} {row.approved ? formatTime(row.approved) : ''}
                  </b>
                </div>
                {artifact && (
                  <div className="wide">
                    预检制品 · {sizes(artifact.bytes)}
                    <code>{artifact.sha256}</code>
                  </div>
                )}
                {row.receipt.sha256 && (
                  <div className="wide">
                    {row.mode === 'package' ? '工程包回执' : '远程回执'} · {row.receipt.status}
                    <code>{row.receipt.sha256}</code>
                  </div>
                )}
                <div className="wide">
                  业务依据{' '}
                  {proof ? (
                    <button className="link" onClick={() => visit(proof.kind, proof.id)}>
                      {proof.title}
                      <ArrowUpRight size={15} />
                    </button>
                  ) : (
                    <b>未关联验证成果</b>
                  )}
                </div>
                <div>
                  变更范围<b>{row.plan.scope || '未记录'}</b>
                </div>
                <div>
                  恢复预案<b>{row.plan.fallback || '未记录'}</b>
                </div>
                {row.fingerprint && (
                  <div className="wide">
                    目标指纹<code>{row.fingerprint}</code>
                  </div>
                )}
                {!artifact && row.preflight.rows?.[0]?.[2] && (
                  <div className="wide">
                    预检未通过<b>{row.preflight.rows[0][2]}</b>
                  </div>
                )}
              </div>
            )}
            {row.mode === 'local' && row.receipt.sha256 && (
              <div className="rl-facts">
                <div className="wide">
                  制品摘要　·　原版本 {row.receipt.previous || '无'}
                  <code>{row.receipt.sha256}</code>
                </div>
              </div>
            )}
            {!!row.rollback?.length && (
              <div className="rl-verify">
                <b>回退清单</b>
                <ol className="rl-steps">
                  {row.rollback.map((item) => (
                    <li key={item.area}>
                      {item.area}　{item.step}
                    </li>
                  ))}
                </ol>
              </div>
            )}
            <div className="rl-line">
              <h3>操作记录</h3>
              <button className="secondary" onClick={advise} disabled={!!busy || running(row.state)}>
                {busy === 'advise' ? <Spinner /> : <Sparkles size={15} />}生成复核清单
              </button>
            </div>
            {advice && (
              <div className="rl-advice">
                <small>{advice.engine}　·　仅复核阶段与材料齐备情况</small>
                <strong>{advice.warning}</strong>
                {advice.items.map((v) => (
                  <p key={v.label}>
                    <b>{v.label}</b>　{v.note}
                  </p>
                ))}
              </div>
            )}
            <div className="rl-log">
              {row.events.map((v) => (
                <div key={v.seq}>
                  <CheckCircle2 size={16} />
                  <div>
                    <b>{v.label}</b>　{v.actor}
                    <small>{v.summary}</small>
                  </div>
                  <small>{formatTime(v.created)}</small>
                </div>
              ))}
            </div>
            {mode && (
              <Decision
                project={project}
                actor={actor}
                row={row}
                op={mode}
                close={() => prompt('')}
                done={() => {
                  prompt('')
                  changed()
                  refresh()
                }}
              />
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
