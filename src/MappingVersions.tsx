// 工作簿版本记录与独立复核。作者：张彦龙
import { useState } from 'react'
import { useAccess } from './Access'
import { Empty, Overlay, Spinner } from './common'
import { api, formatTime } from './domain'

export type Version = {
  note: string
  name: string
  created: number
  version: number
  author: string
  review: '待复核' | '已复核' | '已退回'
  reviewer: string
  reviewed: number
  opinion: string
}
type Props = {
  project: string
  versions: Version[]
  restore: (version: number) => void
  changed: (versions: Version[]) => void
}

export function MappingVersions({ project, versions, restore, changed }: Props) {
  const access = useAccess()
  const [target, review] = useState<Version>()
  if (!versions.length) return <Empty>保存首个版本后可在这里回溯和恢复</Empty>
  return (
    <>
      {versions.map((v) => (
        <div className="mp-version" key={v.version}>
          <b>
            V{v.version}　{v.name}
          </b>
          <span>
            {v.note}
            {access.team && (
              <small className="mp-review-note">
                编制 {v.author || '未记录'}
                {v.reviewer && ` · ${v.review === '已退回' ? '退回' : '复核'} ${v.reviewer}`}
                {v.reviewed > 0 && ` · ${formatTime(v.reviewed)}`}
                {v.opinion && ` · ${v.opinion}`}
              </small>
            )}
          </span>
          <small>{formatTime(v.created)}</small>
          {access.team && <em className={'mp-review' + (v.review === '已复核' ? ' ok' : '')}>{v.review}</em>}
          {access.team && v.review !== '已复核' && access.can('accept') && (
            <button className="link" onClick={() => review(v)}>
              复核 V{v.version}
            </button>
          )}
          <button className="link" onClick={() => restore(v.version)}>
            载入此版本
          </button>
        </div>
      ))}
      {target && (
        <ReviewForm
          project={project}
          target={target}
          close={() => review(undefined)}
          saved={(rows) => {
            review(undefined)
            changed(rows)
          }}
        />
      )}
    </>
  )
}

type FormProps = { project: string; target: Version; close: () => void; saved: (rows: Version[]) => void }

function ReviewForm({ project, target, close, saved }: FormProps) {
  const [opinion, setOpinion] = useState('')
  const [confirmed, confirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const ready = opinion.trim().length > 1 && confirmed && !busy
  async function submit(decision: '已复核' | '已退回') {
    setBusy(true)
    setError('')
    try {
      const r = await api<{ versions: Version[] }>('mapping/review', {
        project,
        version: target.version,
        decision,
        opinion,
        confirmed,
      })
      saved(r.versions)
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }
  return (
    <Overlay
      title={`复核工作簿 V${target.version}`}
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <span role="alert" className="form-error">
              {error}
            </span>
          )}
          <button className="secondary" disabled={!ready} onClick={() => void submit('已退回')}>
            退回修改
          </button>
          <button className="primary" disabled={!ready} onClick={() => void submit('已复核')}>
            {busy && <Spinner />}
            复核通过
          </button>
        </>
      }
    >
      <p>
        编制人 {target.author || '未记录'} · {target.note}
      </p>
      <div className="hint">
        通过后，本版联调结果可以送测和交付。上一复核版本之后参与编制的成员不能复核本版。
      </div>
      <label className="field">
        复核意见
        <textarea
          rows={4}
          maxLength={500}
          value={opinion}
          onChange={(e) => setOpinion(e.target.value)}
          placeholder="记录核对的口径、依据和待修正事项"
        />
      </label>
      <label className="mp-review-check">
        <input type="checkbox" checked={confirmed} onChange={(e) => confirm(e.target.checked)} />
        已核对本版来源、过滤条件、关联和加工逻辑
      </label>
    </Overlay>
  )
}
