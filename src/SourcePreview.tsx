import { useState } from 'react'
import { ArrowRight, Check, TriangleAlert, FileCheck2 } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { askInterview } from './interview'
import { payload, type Choice, type Match, type Preview, type Impact } from './sourceDesign'

type Props = {
  project: string
  match: Match
  preview: Preview
  choices: Choice[]
  actor: string
  close: () => void
  saved: (v: number, impact: Impact) => void
}

export function SourcePreview({ project, match, preview, choices, actor, close, saved }: Props) {
  const access = useAccess()
  const [name, setName] = useState(access.name || actor)
  const [note, write] = useState('')
  const [confirmed, approve] = useState(false)
  const [confirmedRisk, ack] = useState(false)
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [details, show] = useState(false)
  const x = preview.impact
  const before = x.beforeInfo,
    after = x.afterInfo
  const risk = !!(x.manual || x.regressions.length)
  const allowed = name.trim() && note.trim() && confirmed && (!risk || confirmedRisk)
  async function save() {
    fail('')
    wait(true)
    try {
      const res = await askInterview<{ version: number; impact: Impact }>(project, 'sourceApply', {
        ...payload(match),
        choices,
        stamp: preview.stamp,
        actor: name,
        note,
        confirmed,
        confirmedRisk,
      })
      saved(res.version, res.impact)
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  return (
    <Overlay
      title="对源影响预检"
      size="results sd-verify"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <span className="sd-left">
            项目工作簿 V{match.version} → V{match.version + 1}
          </span>
          <button className="secondary" disabled={busy} onClick={close}>
            返回核对
          </button>
          <button className="primary" disabled={!allowed || busy} onClick={() => void save()}>
            {busy ? <Spinner /> : <Check size={15} />}归档新版本
          </button>
        </>
      }
    >
      <div className="sd-summary">
        <div>
          <small>本次补录</small>
          <b>
            {x.rows} 行 · {x.cells} 格
          </b>
        </div>
        <div>
          <small>补直取 / 人工选择</small>
          <b>
            {x.direct} / {x.manual}
          </b>
        </div>
        <div>
          <small>本场景可联调字段</small>
          <b>
            {before.eligible}
            <ArrowRight size={14} />
            {after.eligible} / {after.total}
          </b>
        </div>
        <div>
          <small>涉及场景 · 就绪数</small>
          <b>
            {x.before}
            <ArrowRight size={14} />
            {x.after} / {x.scenes}
          </b>
        </div>
      </div>
      <div className={'sd-result ' + (after.ready ? 'ok' : '')}>
        {after.ready ? <FileCheck2 size={17} /> : <TriangleAlert size={17} />}
        <div>
          <b>{after.ready ? '本场景联调预检通过' : '本场景仍有 ' + after.errors + ' 项阻塞'}</b>
          <small>{after.ready ? '归档后可选择源文件并验证实际取数。' : after.reason}</small>
        </div>
        {!!x.next.length && (
          <button className="link" onClick={() => show(!details)}>
            {details ? '收起' : '查看诊断'}
          </button>
        )}
      </div>
      {details && (
        <div className="sd-findings">
          {x.next.map((f, i) => (
            <div key={i}>
              <b>
                {f.sheet} · 第 {f.rowNo} 行
              </b>
              　{f.message}　{f.suggestion}
            </div>
          ))}
          <small>最多显示前 40 条诊断</small>
        </div>
      )}
      <h3>
        {match.source.system} V{match.source.version} · {match.table}
      </h3>
      <div className="sd-review-grid">
        <table>
          <thead>
            <tr>
              <th>位置 / 目标字段</th>
              <th>来源 / 字典行</th>
              <th>拟补单元格</th>
              <th>确认要点</th>
            </tr>
          </thead>
          <tbody>
            {preview.selections.map((s, i) => (
              <tr key={s.id}>
                <td>
                  <strong>{s.target}</strong>
                  <small>映射第 {s.line} 行</small>
                </td>
                <td>
                  {s.field}
                  <small>
                    {s.sourceName} · 第 {s.sourceLine} 行
                  </small>
                </td>
                <td>
                  {preview.changes[i].changes.map((c) => (
                    <small key={c.field}>
                      {c.field}　<b>{c.after}</b>
                    </small>
                  ))}
                </td>
                <td>
                  <span className={s.manual ? 'sd-warn' : ''}>{s.reason}</span>
                  <small>{s.alerts.join(' · ')}</small>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="bw bc-form">
        <div className="sd-confirm">
          <label>
            经办人
            <input
              disabled={access.team}
              value={name}
              maxLength={40}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label>
            选择依据
            <input
              placeholder="记录来源确认人、取数口径或访谈结论"
              value={note}
              maxLength={500}
              onChange={(e) => write(e.target.value)}
            />
          </label>
        </div>
        {risk && (
          <label className="bw-check">
            <input type="checkbox" checked={confirmedRisk} onChange={(e) => ack(e.target.checked)} />
            已复核 {x.manual} 个人工选择和 {x.regressions.length} 个退回待修的场景
            {x.regressions.length ? ' · ' + x.regressions.join('、') : ''}
          </label>
        )}
        <label className="bw-check">
          <input type="checkbox" checked={confirmed} onChange={(e) => approve(e.target.checked)} />
          已核实来源、单位、主键及加工逻辑，只补空白单元格并保留原版
        </label>
        {error && (
          <div role="alert" className="bw-error">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}
