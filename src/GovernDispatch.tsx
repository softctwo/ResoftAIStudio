import { useState } from 'react'
import { ClipboardCheck, UsersRound } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { count } from './batch'
import { qa } from './quality'
import { unitName, versions, type Board, type Group, type Proposal } from './govern'

type Props = {
  project: string
  actor: string
  state: Board
  close: () => void
  refresh: (message: string) => void
}
export function DispatchDialog({
  project,
  actor,
  state,
  proposal,
  groups,
  close,
  refresh,
}: Props & { proposal?: Proposal; groups: Group[] }) {
  const [owner, setOwner] = useState(groups.length === 1 ? groups[0].owner : '')
  const [due, setDue] = useState(groups.length === 1 ? groups[0].due : '')
  const [note, write] = useState('')
  const [approved, approve] = useState(false)
  const [busy, pending] = useState(false)
  const [error, fail] = useState('')
  const [q, search] = useState('')
  const field = proposal?.dimension ?? state.board?.dimension ?? ''
  const filter = (v: { unit: string; rule: string; field: string }) =>
    [unitName(field, v.unit), v.rule, v.field].some((t) => t.toLowerCase().includes(q.trim().toLowerCase()))
  const reassign = groups.some((t) => !!t.owner)
  const alerts = proposal?.rows.reduce((n, r) => n + r.unknown, 0) || 0
  const confirm = async () => {
    pending(true)
    fail('')
    try {
      const ctx = { actor, confirmed: approved, id: state.latest }
      if (proposal) {
        await qa(project, 'govSync', { ...ctx, dimension: field, digest: proposal.digest })
        refresh('已同步第 ' + proposal.revision + ' 轮测试')
      } else {
        await qa(project, 'govAssign', { ...ctx, owner, due, note, versions: versions(groups) })
        refresh('已将 ' + groups.length + ' 组分派给 ' + owner)
      }
    } catch (e) {
      fail((e as Error).message)
      pending(false)
    }
  }
  const action = proposal ? (state.board ? '确认同步' : '建立整改清单') : '确认分派'
  return (
    <Overlay
      size={proposal ? 'results' : 'wide'}
      title={
        proposal ? (
          <>
            <ClipboardCheck size={19} />
            核对第 {proposal.revision} 轮分组
          </>
        ) : (
          <>
            <UsersRound size={19} />
            分派 {groups.length} 组整改
          </>
        )
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" onClick={close} disabled={busy}>
            取消
          </button>
          <button
            disabled={
              busy || !approved || (!proposal && (!owner.trim() || !due || (reassign && !note.trim())))
            }
            className="primary"
            onClick={confirm}
          >
            {busy ? <Spinner /> : action}
          </button>
        </>
      }
    >
      <div className="qa qa-stack gv">
        {proposal ? (
          <>
            <div className="qa-bar">
              <b>
                {field ? '按规则和「' + field + '」分派' : '按规则统一分派'} · {count(proposal.issues)} 项异常
              </b>
              <span className="qa-chip">{proposal.units} 个责任范围</span>
            </div>
            <div className="gv-tally">
              {['新增', '重新打开', '继续整改', '退回整改', '本轮无异常'].map((k) => (
                <span key={k}>
                  {k}
                  <b>{count(proposal.counts[k] || 0)}</b>
                </span>
              ))}
            </div>
            {alerts > 0 && (
              <div className="qa-warn">
                {count(alerts)} 项异常无法按业务键追踪，不能据此核验。建议先确认并修正业务键。
              </div>
            )}
            {!!proposal.rows.length && (
              <>
                {proposal.rows.length > 12 && (
                  <input
                    aria-label="筛选预览"
                    placeholder="查找机构、规则或字段，仅筛选预览"
                    value={q}
                    onChange={(e) => search(e.target.value)}
                  />
                )}
                <div className="qa-scroll gv-preview">
                  <table>
                    <thead>
                      <tr>
                        {[
                          field || '责任范围',
                          '规则',
                          '检查字段',
                          '级别',
                          state.board ? '上次 → 本轮' : '触发',
                          '行号示例',
                          '同步结果',
                        ].map((k, i) => (
                          <th key={i}>{k}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {proposal.rows.filter(filter).map((v) => (
                        <tr key={v.code}>
                          <td className="gv-unit">{unitName(field, v.unit)}</td>
                          <td>{v.rule}</td>
                          <td>{v.field}</td>
                          <td>{v.level}</td>
                          <td>
                            {state.board && count(v.prior) + ' → '}
                            <b>{count(v.count)}</b>
                          </td>
                          <td>{v.first || '—'}</td>
                          <td>{v.action}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
            <p>
              {state.board
                ? '仍有异常的待复测项将退回整改，已核验组复发时重开。异常数归零后仍需人工核验。'
                : '本次将建立项目内部整改记录，锁定分组口径。以后批量关闭规则问题前，需要同步并核验全部分组。'}
            </p>
          </>
        ) : (
          <>
            <div className="qa-scroll gv-assign">
              <table>
                <thead>
                  <tr>
                    <th>{field || '责任范围'}</th>
                    <th>规则</th>
                    <th>本轮异常</th>
                    <th>当前责任人</th>
                    <th>计划完成日</th>
                  </tr>
                </thead>
                <tbody>
                  {groups.map((t) => (
                    <tr key={t.code}>
                      <td className="gv-unit">{unitName(field, t.unit)}</td>
                      <td>{t.rule}</td>
                      <td>{count(t.current)}</td>
                      <td>{t.owner || '待分派'}</td>
                      <td>{t.due || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="gv-form">
              <label>
                整改责任人
                <input
                  value={owner}
                  maxLength={40}
                  placeholder="姓名或责任部门"
                  onChange={(e) => setOwner(e.target.value)}
                />
              </label>
              <label>
                计划完成日
                <input type="date" value={due} onChange={(e) => setDue(e.target.value)} />
              </label>
            </div>
            <label>
              {reassign ? '改派或调整期限的原因' : '工作要求（选填）'}
              <textarea rows={2} value={note} onChange={(e) => write(e.target.value)} maxLength={500} />
            </label>
            <p>只记录项目内的责任分工和时限，不自动发送给外部人员。</p>
          </>
        )}
        <label className="qa-consent">
          <input type="checkbox" checked={approved} onChange={(e) => approve(e.target.checked)} />
          {proposal ? '已核对全部分组和范围，确认不含个人标识' : '已核对责任人、期限与派单范围'}
        </label>
        {error && (
          <div className="form-error" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}
