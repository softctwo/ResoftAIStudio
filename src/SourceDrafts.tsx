import { useState } from 'react'
import { Check, ChevronRight, Save } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { formatTime } from './domain'
import { askInterview } from './interview'
import { optionsFor, payload, type Match, type Pick, type Draft } from './sourceDesign'
import { useAccess } from './Access'

type Props = {
  project: string
  actor: string
  match: Match
  picks: Record<string, Pick>
  close: () => void
  complete: (items: Draft[], added?: Record<string, Pick>) => void
}
type Resume = { picks: Pick[]; skipped: { target: string; field: string; reason: string }[] }
export function SourceDrafts({ project, actor, match, picks, close, complete }: Props) {
  const access = useAccess()
  const [name, who] = useState(access.name || actor)
  const [note, describe] = useState('')
  const [selected, set] = useState<string>()
  const [summary, preview] = useState<Resume>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const total = Object.keys(picks).length
  const eligible = summary?.picks.filter((r) => !picks[r.id]) || []
  async function save() {
    fail('')
    wait(true)
    try {
      const result = await askInterview<{ items: Draft[] }>(project, 'sourceDraft', {
        ...payload(match),
        actor: name,
        note,
        choices: optionsFor(picks),
      })
      complete(result.items)
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  async function read(id: string) {
    fail('')
    wait(true)
    set(id)
    preview(undefined)
    try {
      preview(await askInterview<Resume>(project, 'sourceResume', { ...payload(match), draft: id }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function restore() {
    const updated = { ...picks }
    for (const p of eligible) updated[p.id] = p
    complete(match.drafts, updated)
  }
  return (
    <Overlay
      title="项目对源草稿"
      size="wide sd-drafts"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" onClick={close} disabled={busy}>
            返回
          </button>
          {total > 0 && !summary && (
            <button className="primary" onClick={() => void save()} disabled={busy || !name.trim()}>
              {busy ? <Spinner /> : <Save size={14} />}暂存 {total} 行
            </button>
          )}
          {summary && (
            <button className="primary" onClick={restore} disabled={busy || !eligible.length}>
              <Check size={15} />
              恢复 {eligible.length} 行
            </button>
          )}
        </>
      }
    >
      <div className="bw bc-form">
        <div className="sd-scope">
          <div>
            <strong>
              {match.source.system} · {match.table}
            </strong>
            <small>
              场景 {match.scene} · 工作簿 V{match.version} · 字典 V{match.source.version}
            </small>
          </div>
        </div>
        <p>草稿由本项目成员共享，不改变工作簿。恢复时重新核对版本和字段，不覆盖当前勾选。</p>
        {total > 0 && !summary && (
          <div className="sd-confirm">
            <label>
              经办人
              <input
                maxLength={40}
                disabled={access.team}
                value={name}
                onChange={(e) => who(e.target.value)}
              />
            </label>
            <label>
              接续说明
              <input
                maxLength={180}
                placeholder="可选，记录未完成项和需要核对的内容"
                value={note}
                onChange={(e) => describe(e.target.value)}
              />
            </label>
          </div>
        )}
        {match.drafts.length > 0 && (
          <>
            <strong>本场景与源表的最近草稿</strong>
            <div className="sd-choice-list">
              {match.drafts.map((d) => (
                <button
                  disabled={busy}
                  key={d.id}
                  className={selected === d.id ? 'selected' : ''}
                  onClick={() => void read(d.id)}
                >
                  <div>
                    <strong>{d.note || '暂存 ' + d.amount + ' 行选择'}</strong>
                    <small>
                      {d.actor} · {formatTime(d.created)} · 工作簿 V{d.book} · 字典 V{d.version}
                    </small>
                  </div>
                  <small>{d.amount} 行</small>
                  <ChevronRight size={14} />
                </button>
              ))}
            </div>
          </>
        )}
        {!total && !match.drafts.length && <small>勾选来源后可暂存选择。</small>}
        {summary && (
          <>
            <div className="sd-counts">
              <b>可恢复 {eligible.length} 行</b>　已有选择 {summary.picks.length - eligible.length} 行 · 跳过{' '}
              {summary.skipped.length} 行
              <button
                className="link"
                onClick={() => {
                  preview(undefined)
                  set(undefined)
                }}
              >
                退出预览
              </button>
            </div>
            {!!summary.skipped.length && (
              <div className="sd-findings">
                {summary.skipped.map((r, i) => (
                  <div key={i}>
                    <b>
                      {r.target} ← {r.field}
                    </b>
                    　{r.reason}
                  </div>
                ))}
              </div>
            )}
          </>
        )}
        {error && (
          <div role="alert" className="bw-error">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}
