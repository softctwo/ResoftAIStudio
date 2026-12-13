import { useState } from 'react'
import { CheckSquare2 } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { trace } from './trace'
import { downloadChanges, label, sample, type Action, type Comparison, type Change } from './policyChanges'

export default function PolicyAction({
  op,
  project,
  actor,
  board,
  selected,
  close,
  done,
}: {
  op: Action
  project: string
  actor: string
  board: Comparison
  selected: Change[]
  close: () => void
  done: (message: string) => void
}) {
  const [name, identify] = useState(actor)
  const [owner, assign] = useState('')
  const [category, choose] = useState('口径问题')
  const [priority, rank] = useState('高')
  const [due, date] = useState('')
  const [note, write] = useState('')
  const [confirmed, agree] = useState(false)
  const [busy, work] = useState(false)
  const [error, fail] = useState('')
  const access = useAccess()
  const ticket = op === '登记问题'
  const exportAll = op === '导出底稿'
  const scope = 'V' + board.baseline.version + ' → V' + board.current.version
  const descriptions: Record<Action, string> = {
    登记问题: '每组建立一条工单，附上对应的原文位置、差异线索和已登记字段。可在台账转入产品需求或复盘。',
    无需调整: '记录本项目的影响判断和依据，原监管要求继续按各自的验收流程处理。',
    重新确认: '按最新的方案、字段和证据重新记录判断。保留已有工单与历史记录。',
    撤回说明: '保留旧的说明记录，将相应分组恢复为未研判。',
    合并配对: '把所选分组合成一个对应关系，按两版各自的原文顺序排列。适用于条款拆分、合并或重新编号。',
    拆开配对: '拆为独立片段，可勾选后重新配对。两版各自的实施方案保持不变。',
    导出底稿:
      '导出全部分组与完整历史。包含发文原文、PDF 摘要、客户字段、验证依据、问题和署名，仅限内部授权人员使用。',
  }
  async function submit() {
    work(true)
    fail('')
    try {
      if (exportAll) {
        await downloadChanges(project, board)
        close()
        return
      }
      const res = await trace<{ tickets: string[]; version: number }>(project, 'deltaSave', {
        actor: name,
        action: op,
        asset: board.current.id,
        baseline: board.baseline.id,
        token: board.token,
        ids: selected.map((r) => r.key),
        note,
        owner,
        due,
        priority,
        category,
        confirmed,
      })
      done(
        ticket
          ? '已登记 ' + res.tickets.length + ' 条问题，进度随台账更新'
          : '已保存 · 第 ' + res.version + ' 次研判记录',
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      work(false)
    }
  }
  return (
    <Overlay
      title={
        <>
          <CheckSquare2 size={19} />
          {op}
          <small>{scope}</small>
        </>
      }
      size="dc-action"
      onClose={() => !busy && close()}
      footer={
        <>
          {error && (
            <span role="alert" className="dc-error">
              {error}
            </span>
          )}
          <button className="secondary" onClick={close} disabled={busy}>
            取消
          </button>
          <button
            className="primary"
            onClick={submit}
            disabled={
              busy ||
              !confirmed ||
              (!exportAll && (!name.trim() || !note.trim())) ||
              (ticket && (!owner.trim() || !due))
            }
          >
            {busy && <Spinner />}
            {exportAll ? '下载 Excel' : ticket ? '确认登记 ' + selected.length + ' 条问题' : '确认' + op}
          </button>
        </>
      }
    >
      <div className="dc-decision">
        <p>{descriptions[op]}</p>
        {!exportAll && (
          <>
            <section className="dc-selection">
              {selected.map((r) => (
                <div key={r.key}>
                  <span>
                    {label(r.before, board.rows)} → {label(r.after, board.rows)}
                  </span>
                  <strong>{r.kind}</strong>
                  <span>{sample(r, board.rows)}</span>
                </div>
              ))}
            </section>
            <div className="dc-fields">
              <label>
                经办人
                <input
                  value={name}
                  maxLength={40}
                  readOnly={access.team}
                  onChange={(e) => identify(e.target.value)}
                />
              </label>
              {ticket && (
                <>
                  <label>
                    责任人
                    <input
                      value={owner}
                      placeholder="指定经办人员"
                      maxLength={40}
                      onChange={(e) => assign(e.target.value)}
                    />
                  </label>
                  <label>
                    问题分类
                    <select value={category} onChange={(e) => choose(e.target.value)}>
                      {['口径问题', '产品问题', '数据问题', '实施问题'].map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    优先级
                    <select value={priority} onChange={(e) => rank(e.target.value)}>
                      {['高', '中', '低'].map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    计划日期
                    <input type="date" value={due} onChange={(e) => date(e.target.value)} />
                  </label>
                </>
              )}
            </div>
            <label>
              研判依据
              <textarea
                rows={4}
                placeholder={
                  ticket
                    ? '说明受影响的制度、报表或系统功能，以及复测要点'
                    : '记录核对范围、判断理由和业务确认情况'
                }
                maxLength={1000}
                value={note}
                onChange={(e) => write(e.target.value)}
              />
            </label>
          </>
        )}
        <label className="dc-check">
          <input type="checkbox" checked={confirmed} onChange={(e) => agree(e.target.checked)} />
          {exportAll ? '已确认内部导出范围和保存位置' : '已确认两版属于同一制度，并核实所选片段和适用范围'}
        </label>
      </div>
    </Overlay>
  )
}
