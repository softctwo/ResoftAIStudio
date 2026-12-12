import { useEffect, useState } from 'react'
import {
  ArrowRight,
  Check,
  CircleCheck,
  Download,
  FileCode,
  RotateCw,
  ShieldAlert,
  Sparkles,
} from 'lucide-react'
import { agents, api, download, formatTime, getTask, type Details, type Kind, type Task } from './domain'
import { Icon, Overlay, Spinner, Status } from './common'

const nextStep: Partial<Record<Kind, Kind>> = {
  policy: 'metadata',
  metadata: 'etl',
  etl: 'test',
  test: 'compliance',
  compare: 'detail',
  detail: 'cause',
  cause: 'delivery',
  compliance: 'cross',
  cross: 'delivery',
}
export function Result({
  selected,
  tasks,
  close,
  refresh,
  select,
  reuse,
}: {
  selected: string
  tasks: Task[]
  close: () => void
  refresh: () => Promise<void>
  select: (id: string) => void
  reuse: (d: Details, k: Kind) => void
}) {
  const [tab, setTab] = useState('执行结果')
  const [detail, setDetail] = useState<Details>()
  const [error, setError] = useState('')
  const [confirming, setConfirming] = useState(false)
  const [preview, setPreview] = useState<{ version: string; html: string }>()
  const [busy, setBusy] = useState(false)
  const task = tasks.find((t) => t.id === selected)
  const status = task?.status
  useEffect(() => {
    let active = true
    if (!task || status === 'running') return
    getTask(task)
      .then((d) => {
        if (active) setDetail(d)
      })
      .catch((e) => {
        if (active) setError(e.message)
      })
    return () => {
      active = false
    }
  }, [selected, status, task?.project])
  async function approve() {
    if (!task || !detail) return
    setError('')
    setBusy(true)
    const ssh = task.kind === 'ssh'
    try {
      await api(ssh ? 'confirm' : 'review', {
        id: task.id,
        project: task.project,
        previewId: detail.result.previewId,
      })
      setConfirming(false)
      await refresh()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const batch = task ? tasks.filter((t) => t.batch === task.batch).reverse() : []
  const r = detail?.result
  const k = task?.kind
  const next = k && nextStep[k]
  async function showPreview() {
    if (!task) return
    setError('')
    try {
      setPreview(
        await api<{ version: string; html: string }>('preview?project=' + encodeURIComponent(task.project)),
      )
    } catch (err) {
      setError((err as Error).message)
    }
  }
  const waiting = task?.status === 'waiting'
  const active = task?.status === 'running'
  return (
    <Overlay
      title={
        task ? (
          <>
            <Icon kind={task.kind} />
            {task.agent}
            <Status value={task.status} />
          </>
        ) : (
          '任务详情'
        )
      }
      onClose={close}
      size="results"
      footer={
        <>
          {error && <span className="form-error">{error}</span>}
          {detail && !active && (
            <>
              <button className="secondary" onClick={() => reuse(detail, detail.kind)}>
                <RotateCw size={15} />
                复用参数
              </button>
              {next && status !== 'failed' && (
                <button
                  className="secondary"
                  onClick={() => {
                    const sibling = batch.find((b) => b.kind === next)
                    if (sibling) select(sibling.id)
                    else reuse(detail, next)
                  }}
                >
                  {agents[next][0]}
                  <ArrowRight size={15} />
                </button>
              )}
              {waiting && k !== 'ssh' && (
                <button className="primary" disabled={busy} onClick={approve}>
                  <Check size={17} />
                  标记已复核
                </button>
              )}
              {waiting && k === 'ssh' && r?.canConfirm && (
                <button className="primary" disabled={busy} onClick={() => setConfirming(true)}>
                  核对发布信息
                </button>
              )}
              {!waiting && r?.filename && (
                <button
                  className="primary"
                  onClick={() => download(detail, r.docxBase64 ? 'word' : 'output')}
                >
                  <Download size={16} />
                  下载成果
                </button>
              )}
            </>
          )}
        </>
      }
    >
      {batch.length > 1 && (
        <div className="flow">
          {batch.map((b, i) => (
            <div key={b.id}>
              <button className={b.id === selected ? 'selected' : ''} onClick={() => select(b.id)}>
                {b.status === 'running' ? <Spinner /> : null}
                {i + 1}. {b.agent}
              </button>
            </div>
          ))}
        </div>
      )}
      {task && (
        <>
          <h2 className="wrap">{task.title}</h2>
          <p className="sub">
            {formatTime(task.created)}　{task.model}　
            {task.reviewed > 0 ? (k === 'ssh' ? '已确认发布' : '已人工复核') : ''}
          </p>
        </>
      )}
      {active || !detail || !r ? (
        <div className="loading">
          {!error && <Spinner />}
          {active ? '智能体正在执行，关闭窗口后可在任务中心查看进度' : error || '正在读取任务…'}
        </div>
      ) : (
        <>
          <div className={'summary ' + (status === 'failed' ? 'failure' : '')}>{task?.summary}</div>
          {!!r.metrics?.length && (
            <div className="metrics">
              {r.metrics.map((m) => (
                <div key={m.label}>
                  <small>{m.label}</small>
                  <strong>{m.value}</strong>
                </div>
              ))}
            </div>
          )}
          {k === 'deploy' && status === 'done' && (
            <div className="preview">
              {preview ? (
                <>
                  <div className="section-title">
                    <h3>当前沙箱版本　{preview.version}</h3>
                    <button className="link" onClick={() => setPreview(undefined)}>
                      收起预览
                    </button>
                  </div>
                  <iframe sandbox="allow-scripts" title="G01 核对应用" srcDoc={preview.html} />
                </>
              ) : (
                <button className="link" onClick={showPreview}>
                  打开已部署的沙箱应用 <ArrowRight size={16} />
                </button>
              )}
            </div>
          )}
          {r.advice && (
            <div className="hint">
              <Sparkles size={17} />
              <div>
                <b>AI 复核建议</b>
                <p>
                  {task?.summary && r.advice.startsWith(task.summary)
                    ? r.advice.slice(task.summary.length)
                    : r.advice}
                </p>
              </div>
            </div>
          )}
          {r.modelError && <p className="sub">{r.modelError}</p>}
          <div className="tabs">
            {['执行结果', '成果文件', '执行记录', '输入参数'].map((a) => (
              <button key={a} className={a === tab ? 'selected' : ''} onClick={() => setTab(a)}>
                {a}
              </button>
            ))}
          </div>
          {tab === '执行结果' &&
            (r.columns && r.rows ? (
              <>
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        {r.columns.map((c, i) => (
                          <th key={i}>{c}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {r.rows.map((row, i) => (
                        <tr key={i}>
                          {row.map((cell, y) => (
                            <td key={y} className={['异常', '阻止', '未执行'].includes(cell) ? 'warn' : ''}>
                              {cell}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {!r.rows.length && <p className="sub">无明细记录</p>}
                {r.rows.length >= 100 && <p className="sub">此处显示预览，完整结果见成果文件。</p>}
                {!!r.filename && (
                  <button className="link below" onClick={() => setTab('成果文件')}>
                    <FileCode size={17} />
                    查看及下载成果 <ArrowRight size={15} />
                  </button>
                )}
              </>
            ) : (
              <p>未产生结果，请检查输入后复用参数重试。</p>
            ))}
          {tab === '成果文件' &&
            (r.content ? (
              <>
                <div className="file-buttons">
                  <button className="link" onClick={() => download(detail)}>
                    <Download size={16} />
                    {r.filename}
                  </button>
                  {r.docxBase64 && (
                    <button className="link" onClick={() => download(detail, 'word')}>
                      <Download size={16} />
                      Word 文档
                    </button>
                  )}
                  {r.generatedData && (
                    <button className="link" onClick={() => download(detail, 'csv')}>
                      <Download size={16} />
                      造数明细 CSV
                    </button>
                  )}
                </div>
                <pre>{r.content}</pre>
              </>
            ) : (
              <p>任务未生成文件。</p>
            ))}
          {tab === '执行记录' && (
            <div className="timeline">
              <small>任务 ID　{detail.id}</small>
              {r.steps?.map((s, i) => (
                <div key={i}>
                  <CircleCheck size={16} />
                  {s}
                </div>
              ))}
              <div>{task?.summary}</div>
              {task?.reviewed ? (
                <div>
                  {formatTime(task.reviewed)}　{task.kind === 'ssh' ? '已确认发布' : '已人工复核'}
                </div>
              ) : null}
            </div>
          )}
          {tab === '输入参数' && (
            <>
              {detail.prompt && <div className="summary">{detail.prompt}</div>}
              {Object.entries(detail.payload).map(([key, value]) => (
                <div key={key}>
                  <b>{key}</b>
                  <pre>{value || '—'}</pre>
                </div>
              ))}
            </>
          )}
          {confirming && waiting && (
            <div
              ref={(e) => {
                e?.scrollIntoView({ block: 'nearest' })
              }}
              className="danger"
            >
              <b>
                <ShieldAlert size={18} />
                确认远程发布
              </b>
              <p>
                将向 {detail.payload.target} 发送版本 {detail.payload.version} 的 JAR
                并重启服务。请再次核对目标和摘要。
              </p>
              <pre>
                {r.rows
                  ?.slice(0, 2)
                  .map((row) => row[2])
                  .join('\n')}
              </pre>
              <div className="file-buttons">
                <button className="secondary" onClick={() => setConfirming(false)}>
                  取消
                </button>
                <button disabled={busy} className="primary" onClick={approve}>
                  确认并连接服务器
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </Overlay>
  )
}
