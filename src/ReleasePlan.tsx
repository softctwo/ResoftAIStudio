import { useEffect, useState } from 'react'
import { FlaskConical, LockKeyhole, Play, RotateCcw, Server } from 'lucide-react'
import { formatTime, api } from './domain'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { releaseApi, type Start, type Proof, type Env } from './release'

const drills = [
  ['rollback', '健康检查失败后恢复', '切换候选版本，模拟健康检查失败，再恢复旧版并复验。'],
  ['healthy', '正常切换', '检查制品一致性、切换活动版本并模拟健康响应。'],
  ['unknown', '恢复后仍不健康', '验证回退后健康检查仍失败时，系统会保留待核实状态。'],
]

export function ReleasePlan({
  start,
  project,
  actor,
  env,
  close,
  done,
}: {
  start: Start
  project: string
  actor: string
  env: Env
  close: () => void
  done: (id: string) => void
}) {
  const { mode, copy } = start
  const ssh = mode === 'ssh',
    pack = mode === 'package',
    drill = mode === 'drill',
    rollback = !ssh && !drill && (start.action || copy?.action) === '回滚'
  const access = useAccess()
  const [name, sign] = useState(actor)
  const [change, number] = useState('')
  const [scope, describe] = useState(copy?.plan.scope || '')
  const [fallback, restore] = useState(copy?.plan.fallback || '')
  const [target, choose] = useState(start.target || copy?.target || '')
  const [version, deploy] = useState(
    rollback
      ? pack
        ? copy?.version || (start.target !== 'package' ? start.target : '') || env.local.previous
        : env.local.previous
      : copy?.version || start.target || (ssh ? '' : '1.0.0'),
  )
  const [q, search] = useState('')
  const [scenario, simulate] = useState(copy?.plan.scenario || drills[0][0])
  const [sources, list] = useState<Proof[]>()
  const [proof, select] = useState('')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const to = env.remote.find((r) => r.alias === target) || env.remote[0]
  const selected = ssh ? (to?.versions.includes(version) ? version : to?.versions[0]) : version
  const evidence = sources?.find((v) => v.id === proof)
  const title = drill
    ? '离线发布演练'
    : ssh
      ? 'SSH 发布预检'
      : pack
        ? rollback
          ? '回退工程包'
          : '工程包预检'
        : rollback
          ? '回滚沙箱版本'
          : '发布本地应用'
  useEffect(() => {
    if (!ssh && !pack) return
    let active = true
    const timer = setTimeout(
      () =>
        releaseApi<Proof[]>(project, 'proofs', { q })
          .then((v) => {
            if (active) list(v)
          })
          .catch((e) => {
            if (active) fail(e.message)
          }),
      q ? 250 : 0,
    )
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [project, ssh, pack, q])
  async function go() {
    if (busy) return
    wait(true)
    fail('')
    try {
      if (drill) {
        done((await releaseApi<{ id: string }>(project, 'exercise', { scenario, actor: name })).id)
      } else {
        const job = ssh
          ? { kind: 'ssh', payload: { target: to.alias, version: selected } }
          : pack
            ? { kind: 'package', payload: { version: selected, action: rollback ? '回滚' : '发布' } }
            : { kind: 'deploy', payload: { version: selected, action: rollback ? '回滚' : '发布' } }
        const result = await api<{ ids: string[] }>('run', {
          project,
          title: title + ' · ' + (ssh ? to.alias + ' · ' : '') + selected,
          jobs: [job],
          release: {
            actor: name,
            change,
            scope,
            fallback,
            proof: evidence && { id: evidence.id, kind: evidence.kind },
          },
        })
        done(result.ids[0])
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const needProof = pack || (ssh && to?.requireProof !== false)
  const disabled = busy || !name.trim() || (!drill && !selected) || (needProof && !evidence)
  return (
    <Overlay
      title={title}
      size="rl-plan"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" onClick={close} disabled={busy}>
            取消
          </button>
          <button className="primary" onClick={go} disabled={disabled}>
            {busy ? (
              <Spinner />
            ) : drill ? (
              <FlaskConical size={16} />
            ) : ssh ? (
              <Server size={16} />
            ) : rollback ? (
              <RotateCcw size={16} />
            ) : (
              <Play size={16} />
            )}
            {drill ? '运行演练' : ssh || pack ? '只做本地预检' : rollback ? '确认回滚' : '一键发布'}
          </button>
        </>
      }
    >
      <div className="rl rl-stack">
        {drill ? (
          <>
            <div className="rl-note">
              使用临时文件执行接收端代码。健康响应由本机模拟，不连接服务器，不会改变沙箱当前版本。
            </div>
            <div className="rl-options">
              {drills.map(([id, label, note]) => (
                <label key={id} className={scenario === id ? 'active' : ''}>
                  <input
                    type="radio"
                    name="scenario"
                    checked={scenario === id}
                    onChange={() => simulate(id)}
                  />
                  <span>
                    <b>{label}</b>
                    <small>{note}</small>
                  </span>
                </label>
              ))}
            </div>
          </>
        ) : pack ? (
          <>
            <div className="rl-note">
              <LockKeyhole size={15} /> 仅核对本项目已登记的工程包摘要。确认后切换活动版本，不连接客户库。
            </div>
            <div className="rl-fields">
              <label>
                工程包版本
                <input disabled value={selected || '尚未选择'} />
              </label>
              <label>
                操作
                <input disabled value={rollback ? '回滚' : '发布'} />
              </label>
            </div>
          </>
        ) : ssh ? (
          <>
            <div className="rl-note">
              <LockKeyhole size={15} />{' '}
              仅校验项目授权、登记的目标、指纹文件和制品摘要。人工审批通过才会传输并重启服务。
            </div>
            <div className="rl-fields">
              <label>
                登记环境
                <select
                  value={to?.alias || ''}
                  onChange={(e) => {
                    choose(e.target.value)
                    deploy('')
                  }}
                >
                  {env.remote.map((r) => (
                    <option key={r.alias}>{r.alias}</option>
                  ))}
                </select>
              </label>
              <label>
                制品版本
                <select value={selected || ''} onChange={(e) => deploy(e.target.value)}>
                  {!to?.versions.length && <option value="">尚未登记制品</option>}
                  {to?.versions.map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
            </div>
          </>
        ) : (
          <>
            <div className={'rl-note ' + (rollback ? 'warn' : '')}>
              {rollback
                ? '将切回原版本，当前版本将作为下一个回滚点。'
                : '在本项目目录生成 G01 演示应用，校验文件后切换活动版本。试算平衡不是跨表勾稽。不会修改远程环境。'}
            </div>
            <div className="rl-fields">
              <label>
                当前版本
                <input disabled value={env.local.current || '尚未发布'} />
              </label>
              <label>
                {rollback ? '回滚至' : '目标版本'}
                <input
                  placeholder="如 1.0.1"
                  disabled={rollback}
                  maxLength={45}
                  value={version}
                  onChange={(e) => deploy(e.target.value)}
                />
              </label>
            </div>
          </>
        )}
        <div className="rl-fields">
          <label>
            经办人
            <input
              maxLength={40}
              disabled={access.team}
              value={name}
              onChange={(e) => sign(e.target.value)}
            />
          </label>
          {!drill && (
            <label>
              变更编号
              <input
                maxLength={80}
                placeholder="内部工单号，可选"
                value={change}
                onChange={(e) => number(e.target.value)}
              />
            </label>
          )}
        </div>
        {(ssh || pack) && (
          <>
            {(ssh || pack) && (
              <div className="rl-proof">
                <label>验证依据{ssh && to?.requireProof === false ? ' · 可选' : ' · 必选'}</label>
                <div className="rl-fields">
                  <input
                    value={q}
                    placeholder="搜索已通过的测试或批次"
                    onChange={(e) => {
                      search(e.target.value)
                      select('')
                      list(undefined)
                    }}
                  />
                  <select aria-label="关联验证依据" value={proof} onChange={(e) => select(e.target.value)}>
                    <option value="">
                      {sources ? (sources.length ? '选择已通过的证据' : '暂无可引用的验证依据') : '查找中…'}
                    </option>
                    {sources?.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.title} · {formatTime(s.time)}
                      </option>
                    ))}
                  </select>
                </div>
                <small>
                  {evidence
                    ? evidence.detail + ' · SHA-256 ' + evidence.sha.slice(0, 16)
                    : '已通过的测试或已签收的零差异批次，排除已识别的合成演练。'}
                </small>
              </div>
            )}
            <label>
              变更说明
              <textarea
                rows={2}
                value={scope}
                maxLength={800}
                placeholder="对应发布范围、窗口、影响机构与业务验证安排"
                onChange={(e) => describe(e.target.value)}
              />
            </label>
            <label>
              恢复预案
              <textarea
                rows={2}
                value={fallback}
                maxLength={800}
                placeholder="核实在用版本、备份、恢复负责人和需要单独回退的配置"
                onChange={(e) => restore(e.target.value)}
              />
            </label>
          </>
        )}
        {error && <div className="form-error">{error}</div>}
      </div>
    </Overlay>
  )
}
