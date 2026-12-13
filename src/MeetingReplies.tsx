import { useState, type ChangeEvent } from 'react'
import { Download, Upload } from 'lucide-react'
import { useAccess } from './Access'
import { exportRecord, toFile, type Action, type Call, type Revision } from './meeting'

type Reply = {
  digest: string
  remaining: number
  answers: {
    field: string
    label: string
    question: string
    answer: string
    author: string
    day: string
    ref: string
    line: number
  }[]
}

export function MeetingReplies({
  project,
  r,
  act,
  call,
  receive,
  editable,
}: {
  project: string
  r: Revision
  act: Action
  call: Call
  receive: (r: Revision) => Promise<void>
  editable: boolean
}) {
  const [review, show] = useState<{ result: Reply; file: { name: string; encoded: string } }>()
  const [checked, check] = useState(false)
  const { can } = useAccess()
  const upload = (e: ChangeEvent<HTMLInputElement>) => {
    const input = e.target.files?.[0]
    e.target.value = ''
    if (!input) return
    check(false)
    show(undefined)
    act(async () => {
      const file = await toFile(input)
      const result = await call<Reply>('answers', { ...file, id: r.id })
      show({ result, file })
    })
  }
  const commit = () => {
    if (!review) return
    act(async () => {
      const record = await call<Revision>('append', {
        ...review.file,
        id: r.id,
        digest: review.result.digest,
        confirmed: checked,
      })
      await receive(record)
    })
  }
  return (
    <div className="mt-returns">
      <div className="mt-subhead">
        <div>
          <b>待追问 {r.pending} 项</b>
          <small>仅含问题和答复栏。请在项目内核对接收范围。</small>
        </div>
        <div>
          {can('internal') && (
            <button className="link" onClick={() => act(() => exportRecord(project, 'questions', r))}>
              <Download size={14} />
              导出追问表
            </button>
          )}
          {can('analysis') && editable && (
            <label className="mt-file secondary">
              <Upload size={14} />
              回收答复
              <input type="file" aria-label="回收答复" accept=".xlsx" onChange={upload} />
            </label>
          )}
        </div>
      </div>
      {review && (
        <div className="mt-bulk">
          <div className="mt-scroll">
            <table className="mt-table">
              <thead>
                <tr>
                  <th>目标</th>
                  <th>原问题</th>
                  <th>业务答复</th>
                  <th>答复人及时间</th>
                  <th>依据编号</th>
                </tr>
              </thead>
              <tbody>
                {review.result.answers.map((v) => (
                  <tr key={v.line}>
                    <td>
                      {v.label}
                      <small>{v.field}</small>
                    </td>
                    <td>{v.question}</td>
                    <td>{v.answer}</td>
                    <td>
                      {v.author}
                      <small>{v.day}</small>
                    </td>
                    <td>{v.ref}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <small>
            {review.result.answers.length} 项已填写，{review.result.remaining} 项未答复。文件 SHA-256　
            {review.result.digest}
          </small>
          <label className="mt-check">
            <input type="checkbox" checked={checked} onChange={(e) => check(e.target.checked)} />
            已核对答复人和依据。按原话追加成草稿，逐项复核后再入版。
          </label>
          <div className="mt-opts">
            <button className="primary" disabled={!checked} onClick={commit}>
              生成补访草稿
            </button>
            <button className="secondary" onClick={() => show(undefined)}>
              取消回收
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
