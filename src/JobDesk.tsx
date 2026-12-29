import { useEffect, useState } from 'react'
import { CodeXml, Download } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { extract, exportFile, type Design, type Plan } from './extract'
import './job.css'

type Script = { file: string; text: string; limited: boolean }
type Preview = {
  program: string
  dialect: string
  dialects: { id: string; label: string }[]
  scripts: Script[]
  keys: string[]
  rows: { rowNo: number; target: string; op: string }[]
  reviewNote: string
  version: number
  digest: string
  target: string
}
type Props = {
  actor: string
  project: string
  book: Design
  date: string
  plan: Plan
  locate?: (row: number) => void
  close: () => void
}

export default function JobDesk({ actor, project, book, date, plan, close, locate }: Props) {
  const access = useAccess()
  const [dialect, setDialect] = useState('postgres')
  const [preview, setPreview] = useState<Preview>()
  const [file, setFile] = useState('job.sql')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const args = { scene: plan.id, version: book.version, date, dialect }

  useEffect(() => {
    let live = true
    setPreview(undefined)
    setError('')
    setConfirmed(false)
    extract<Preview>(project, 'jobPreview', args)
      .then((data) => {
        if (live) setPreview(data)
      })
      .catch((err: Error) => {
        if (live) setError(err.message)
      })
    return () => {
      live = false
    }
  }, [project, plan.id, book.version, date, dialect])

  const script = preview?.scripts.find((item) => item.file === file) || preview?.scripts[0]
  const blocked = !!preview?.reviewNote

  async function download() {
    if (!preview || !confirmed || blocked) return
    setBusy(true)
    setError('')
    try {
      await exportFile(project, 'jobPackage', { ...args, actor, confirmed, program: preview.program })
      setConfirmed(false)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Overlay
      title={
        <>
          <CodeXml size={18} />
          目标库作业
        </>
      }
      size="results job-window"
      onClose={close}
    >
      {error && <div className="job-error">{error}</div>}
      <div className="job-note">
        作业绑定工作簿 V{book.version}、场景 {plan.id} 和目标表 {plan.target || preview?.target}。
        注释列出 Mapping 行号和口径来源。组合取数仍使用 PostgreSQL 工程。
      </div>
      {preview?.reviewNote && <div className="job-error">{preview.reviewNote}。未复核版本可以预览，不能下载。</div>}
      <div className="job-toolbar">
        {(preview?.dialects || []).map((item) => (
          <button
            key={item.id}
            className={dialect === item.id ? 'primary' : 'secondary'}
            onClick={() => setDialect(item.id)}
          >
            {item.label}
          </button>
        ))}
        {busy && <Spinner />}
      </div>
      <div className="job-toolbar">
        {(preview?.scripts || []).map((item) => (
          <button
            key={item.file}
            className={file === item.file ? 'primary' : 'secondary'}
            onClick={() => setFile(item.file)}
          >
            {item.file}
          </button>
        ))}
      </div>
      {preview && (
        <div className="job-rows">
          {preview.rows.map((item) => (
            <button key={item.rowNo} onClick={() => locate?.(item.rowNo)}>
              第 {item.rowNo} 行 · {item.target} · {item.op}
            </button>
          ))}
        </div>
      )}
      {script && <pre className="job-code">{script.text}</pre>}
      <label>
        <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
        已核对本版口径、Mapping 行号和方言差异
      </label>
      <button
        className="primary"
        disabled={!access.can('internal') || !preview || !confirmed || blocked || busy}
        onClick={() => void download()}
      >
        <Download size={15} />
        下载目标库作业
      </button>
    </Overlay>
  )
}
