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
  actor: string
  versions: Version[]
  restore: (version: number) => void
  changed: (versions: Version[]) => void
}

export function MappingVersions({ project, actor, versions, restore, changed }: Props) {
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
            <small className="mp-review-note">
              编制 {v.author || '未记录'}
              {v.reviewer && ` · ${v.review === '已退回' ? '退回' : '复核'} ${v.reviewer}`}
              {v.reviewed > 0 && ` · ${formatTime(v.reviewed)}`}
              {v.opinion && ` · ${v.opinion}`}
            </small>
          </span>
          <small>{formatTime(v.created)}</small>
          <em className={'mp-review' + (v.review === '已复核' ? ' ok' : '')}>{v.review}</em>
          {v.review !== '已复核' && access.can('accept') && (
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
          actor={actor}
          target={target}
          versions={versions}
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

type FormProps = {
  project: string
  actor: string
  target: Version
  versions: Version[]
  close: () => void
  saved: (rows: Version[]) => void
}

function sameName(left: string, right: string) {
  const a = left.trim()
  const b = right.trim()
  return a !== '' && a.toLowerCase() === b.toLowerCase()
}

function pendingAuthors(versions: Version[], version: number) {
  const approved = versions
    .filter((item) => item.review === '已复核' && item.version < version)
    .map((item) => item.version)
  const base = approved.length ? Math.max(...approved) : 0
  return versions
    .filter((item) => item.version > base && item.version <= version)
    .map((item) => item.author.trim())
    .filter(Boolean)
}

function ReviewForm({ project, actor, target, versions, close, saved }: FormProps) {
  const access = useAccess()
  const [opinion, setOpinion] = useState('')
  const [reviewer, setReviewer] = useState(access.team ? access.name || '' : '')
  const [confirmed, confirm] = useState(false)
  const [exempt, waive] = useState(false)
  const [reason, explain] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const authors = pendingAuthors(versions, target.version)
  const self =
    !access.team &&
    reviewer.trim() !== '' &&
    (authors.length ? authors : [target.author || actor]).some((name) => sameName(name, reviewer))
  const ready =
    opinion.trim().length > 1 &&
    confirmed &&
    !busy &&
    (access.team || reviewer.trim().length > 0) &&
    (!self || (exempt && reason.trim().length >= 4))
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
        actor: access.team ? actor : reviewer,
        ...(self && exempt ? { exempt: true, reason } : {}),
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
        通过后，本版可以下载目标库作业和导出离线联调工程。上一复核版本之后参与编制的成员不能复核本版。单机身份未经团队认证。
      </div>
      {!access.team && (
        <label className="field">
          复核身份
          <input
            value={reviewer}
            maxLength={40}
            onChange={(e) => setReviewer(e.target.value)}
            placeholder="填写与编制人不同的显示名称"
          />
        </label>
      )}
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
      {self && (
        <>
          <label className="mp-review-check">
            <input type="checkbox" checked={exempt} onChange={(e) => waive(e.target.checked)} />
            单机个人豁免：提交人本人复核，须填写理由并留审计。
          </label>
          {exempt && (
            <label className="field">
              豁免理由
              <input
                value={reason}
                maxLength={200}
                onChange={(e) => explain(e.target.value)}
                placeholder="不少于 4 个字"
              />
            </label>
          )}
        </>
      )}
    </Overlay>
  )
}
