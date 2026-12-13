import { useState, useEffect } from 'react'
import { ClipboardCheck, Sparkles, ShieldCheck } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import {
  scopeAPI,
  selection,
  tint,
  actions,
  changeSummary,
  type Links,
  type Action,
  type Advice,
  type Desk,
  type Row,
} from './reportScope'
import { SourceLine } from './ScopeDetail'

type Audit = { stamp: string; rows: { row: Row; note: string; links: Links }[] }

export default function ScopeReview({
  desk: d,
  rows,
  act,
}: {
  desk: Desk
  rows: Row[]
  act: Action | 'Assist'
}) {
  const a = useAccess()
  const labels = d.data.labels
  const [who, name] = useState(!a.team && (act === 'Sign' || act === 'Return') ? '' : d.actor)
  const [advice, rank] = useState<Advice>()
  const [audit, set] = useState<Audit>()
  const [pick, choose] = useState<number[]>([])
  const [note, write] = useState('')
  const [confirmed, agree] = useState(false)
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const agent = act === 'Assist'
  const title = agent ? '范围缺口研判' : actions[act]
  const reports = Object.fromEntries(rows.map((r) => [r.id, r]))
  useEffect(() => {
    let active = true
    const load = async () => {
      try {
        if (agent) {
          const data = await scopeAPI<Advice>(d, 'Assist', { selection: selection(rows), model: d.model })
          if (active) rank(data)
        } else {
          const data = await scopeAPI<Audit>(d, 'Audit', { selection: selection(rows) })
          if (active) set(data)
        }
      } catch (e) {
        if (active) fail((e as Error).message)
      }
    }
    void load()
    return () => {
      active = false
    }
  }, [])
  const can =
    who.trim() && confirmed && (agent ? pick.length && pick.length <= 500 : audit && note.trim().length >= 6)
  async function commit() {
    wait(true)
    fail('')
    try {
      if (advice) {
        const proposals = pick.map((i) => advice.proposals[i])
        const selected = rows.filter((r) => proposals.some((p) => p.id === r.id))
        const res = await scopeAPI<{ cells: number; rows: number }>(d, 'Adopt', {
          selection: selection(selected),
          proposals,
          actor: who,
          note,
          confirmed,
        })
        d.refresh('已为 ' + res.rows + ' 张报表关联 ' + res.cells + ' 个环节')
      } else if (audit) {
        const r = await scopeAPI<{ rows: number }>(d, act, {
          selection: selection(rows),
          actor: who,
          note,
          confirmed,
          stamp: audit.stamp,
        })
        d.refresh(title + ' · ' + r.rows + ' 张报表')
      }
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  const canApply = !agent || !!advice?.proposals.length
  return (
    <Overlay
      title={title + ' · ' + rows.length + ' 张'}
      size="sr-modal"
      onClose={() => {
        if (!busy) d.close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="sr-error">
              {error}
            </div>
          )}
          <button className="secondary" onClick={d.close} disabled={busy}>
            取消
          </button>
          {canApply && (
            <button disabled={!can || busy} className="primary" onClick={commit}>
              {busy ? <Spinner /> : agent ? <Sparkles size={15} /> : <ClipboardCheck size={15} />}
              {agent ? '确认采纳 ' + pick.length + ' 项' : title}
            </button>
          )}
        </>
      }
    >
      <div className="bw sr-editor">
        {!advice && !audit && !error && (
          <div className="sr-line">
            <Spinner />
            按项目、报告期与证据版本核对…
          </div>
        )}
        {advice && (
          <>
            <div className="sr-banner">
              <Sparkles size={16} />
              <b>{advice.mode}</b>
              <span>仅建议有明确匹配且唯一的当前成果，确认后关联。</span>
            </div>
            {advice.summary.length ? (
              <div className="sr-risks">
                {advice.summary.map((r, i) => (
                  <div key={r.key}>
                    <span>{i + 1}</span>
                    <b>{labels[r.key]}</b>
                    <div className="sr-meter">
                      <i style={{ width: (100 * r.missing) / rows.length + '%' }} />
                    </div>
                    <span>{r.missing} 项</span>
                    <small>逾期 {r.late}</small>
                  </div>
                ))}
              </div>
            ) : (
              <p>所选范围暂无缺证据、受阻或待重核的环节。请核实提交与复核情况。</p>
            )}
            {!!Object.keys(advice.others).length && (
              <div className="sr-warning">{changeSummary(advice.others)}</div>
            )}
            {canApply && (
              <>
                <div className="sr-line">
                  <b>建议关联 · {advice.proposals.length} 个环节</b>
                  <button
                    className="link"
                    onClick={() => {
                      choose(advice.proposals.slice(0, 500).map((_, i) => i))
                      agree(false)
                    }}
                  >
                    {advice.proposals.length > 500 ? '选中前 500 项' : '全选建议'}
                  </button>
                  <button
                    className="link"
                    onClick={() => {
                      choose([])
                      agree(false)
                    }}
                  >
                    清空选择
                  </button>
                </div>
                <div className="sr-choices">
                  {advice.proposals.map((p, i) => (
                    <article key={i} className={pick.includes(i) ? 'chosen' : ''}>
                      <input
                        type="checkbox"
                        aria-label={'采纳 ' + reports[p.id].code + ' ' + labels[p.stage]}
                        checked={pick.includes(i)}
                        onChange={(e) => {
                          choose(e.target.checked ? [...pick, i] : pick.filter((n) => n !== i))
                          agree(false)
                        }}
                      />
                      <div>
                        <b>
                          {reports[p.id].code} · {reports[p.id].unit}　{labels[p.stage]}
                        </b>
                        <SourceLine d={d} r={p.ref} />
                        <small className="sr-positive">{p.reasons.join('、')}</small>
                      </div>
                    </article>
                  ))}
                </div>
              </>
            )}
          </>
        )}
        {audit && (
          <>
            <div className="sr-banner">
              <ShieldCheck size={17} />
              <b>
                {d.data.date} · V{d.data.version}
              </b>
              <span>请逐表核实范围。提交和通过前重新校验相关文件。</span>
            </div>
            <div className="sr-events">
              {audit.rows.map(({ row, links, note }, i) => (
                <details className="sr-history" key={row.id} open={i === 0}>
                  <summary>
                    {row.regime} · {row.code}　{row.title} · {row.unit}　{row.done}/{row.stages.length}　
                    <span className={'sr-tag ' + tint(row.state)}>{row.state}</span>
                  </summary>
                  <p>
                    {row.owner} · 计划 {row.due}　经办 {row.actor}　{note}
                  </p>
                  {row.note && <p>不适用说明　{row.note}</p>}
                  {row.stages.map((k) => (
                    <div className="sr-links" key={k}>
                      <div className="sr-line">
                        <b>{labels[k]}</b>
                        <span className={'sr-tag ' + tint(row.cells[k].state)}>{row.cells[k].state}</span>
                        <small>{links[k]?.actor}</small>
                      </div>
                      {row.cells[k].problem && <p className="sr-hint">{row.cells[k].problem}</p>}
                      {links[k]?.refs.map((r) => (
                        <SourceLine key={r.key} d={d} r={r} />
                      ))}
                      {links[k]?.note && <p>说明　{links[k].note}</p>}
                    </div>
                  ))}
                </details>
              ))}
            </div>
          </>
        )}
        {canApply && (audit || advice) && (
          <>
            <div className="sr-publish">
              <label>
                {act === 'Sign' || act === 'Return' ? '独立复核人' : '经办人'}
                <input
                  disabled={a.team}
                  maxLength={40}
                  value={who}
                  onChange={(e) => {
                    name(e.target.value)
                    agree(false)
                  }}
                />
              </label>
              <label>
                {agent ? '采纳说明 · 可选' : '意见或依据 · 至少 6 字'}
                <input
                  maxLength={600}
                  placeholder={agent ? '补充适用范围' : '写明核实依据、结论或待整改事项'}
                  value={note}
                  onChange={(e) => {
                    write(e.target.value)
                    agree(false)
                  }}
                />
              </label>
            </div>
            <label className="bw-check">
              <input type="checkbox" checked={confirmed} onChange={(e) => agree(e.target.checked)} />
              {agent
                ? '已逐项确认匹配建议，采纳后仍需独立核验。'
                : act === 'Reopen'
                  ? '已确认重开原因。原签认保留，引用该结论的交接单需重新核实。'
                  : '已核对本次范围和依据，确认按以上意见办理。'}
            </label>
            {!a.team && !agent && <small>本机模式按姓名留痕，团队沙箱另行校验登录账号和权限。</small>}
          </>
        )}
      </div>
    </Overlay>
  )
}
