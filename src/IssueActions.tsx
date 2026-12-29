import { lazy, Suspense, useEffect, useState } from 'react'
import { Download, Files, ListChecks, LockKeyhole, ScanLine } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { formatTime, type Ticket } from './domain'
import { ix, issueDownload, type Action, type Shared, type SourceLog } from './issues'
import './issues.css'
const ImportDialog = lazy(() => import('./IssueImport'))

export function SourceHistory({
  project,
  item,
  close,
}: {
  project: string
  item: Ticket
  close: () => void
}) {
  const [data, show] = useState<SourceLog>()
  const [error, fail] = useState('')
  useEffect(() => {
    let active = true
    ix<SourceLog>(project, 'history', { id: item.id })
      .then((r) => {
        if (active) show(r)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project, item.id])
  return (
    <Overlay
      size="wide"
      title={
        <>
          <ScanLine size={19} />
          外部来源 · {item.externalRef?.external}
        </>
      }
      onClose={close}
    >
      <div className="ix">
        <h3>{item.title}</h3>
        {error ? (
          <span role="alert" className="form-error">
            {error}
          </span>
        ) : !data ? (
          <Spinner />
        ) : (
          <>
            <div className="ix-info">
              共 {data.snapshots.length}{' '}
              份来源快照，展示当次文件中填写的标准值。空白列沿用上次的值。原始证据和本地处置记录保留在问题详情。
            </div>
            {data.snapshots.map((r, i) => (
              <details key={r.version} className="ix-block" open={i === 0}>
                <summary>
                  V{r.version} · {r.action}　{formatTime(r.time)} · {r.actor}
                </summary>
                <p>
                  {r.label}　{r.name}　{r.source.sheet} 第 {r.line} 行
                </p>
                <small>SHA-256　{r.sha}</small>
                <dl>
                  {data.fields
                    .filter((f) => r.supplied[f.key])
                    .map((f) => (
                      <div key={f.key}>
                        <dt>
                          {f.label}
                          <small>{r.bind[f.key]}</small>
                        </dt>
                        <dd>{r.supplied[f.key]}</dd>
                      </div>
                    ))}
                </dl>
              </details>
            ))}
          </>
        )}
      </div>
    </Overlay>
  )
}
export function IssueActions({ action, ...shared }: Shared & { action: Action }) {
  if (action.type === 'import')
    return (
      <Suspense
        fallback={
          <Overlay title="导入历史问题" onClose={shared.close}>
            <Spinner />
          </Overlay>
        }
      >
        <ImportDialog {...shared} />
      </Suspense>
    )
  if (action.type === 'history') return <SourceHistory {...shared} item={action.item} />
  return <Confirm {...shared} action={action} />
}
type ExportInfo = {
  count: number
  excelLimit: number
  excelOk: boolean
  reason: string
  sheets: { name: string; rows: number; overflow: boolean }[]
}
function Confirm({
  project,
  actor,
  close,
  done,
  action,
}: Shared & { action: Extract<Action, { type: 'export' | 'bulk' }> }) {
  const access = useAccess()
  const [busy, wait] = useState(false)
  const [person, name] = useState(actor)
  const [error, fail] = useState('')
  const [format, choose] = useState('xlsx')
  const [info, note] = useState<ExportInfo>()
  const [who, sign] = useState(actor)
  const [retry, again] = useState(0)
  const [confirmed, check] = useState(false)
  const [fields, edit] = useState({ owner: '', priority: '', due: '', category: '', note: '' })
  const change = Object.fromEntries(Object.entries(fields).filter(([, value]) => value.trim()))
  const overflow = action.type === 'export' && info !== undefined && !info.excelOk
  const disabled =
    busy ||
    !confirmed ||
    !person.trim() ||
    (action.type === 'export' && !info) ||
    (action.type === 'bulk' && !Object.keys(change).length)
  useEffect(() => {
    const timer = setTimeout(() => sign(person), 300)
    return () => clearTimeout(timer)
  }, [person])
  useEffect(() => {
    if (action.type !== 'export') return
    let active = true
    note(undefined)
    ix<ExportInfo>(project, 'exportInfo', {
      filters: action.filters,
      expected: action.count,
      actor: who,
    })
      .then((next) => {
        if (!active) return
        fail('')
        note(next)
        if (!next.excelOk) choose('zip')
      })
      .catch((e) => {
        if (active) fail((e as Error).message)
      })
    return () => {
      active = false
    }
  }, [project, action, who, retry])
  function props(k: keyof typeof fields) {
    return {
      value: fields[k],
      disabled: busy,
      onChange: (e: { target: { value: string } }) => {
        edit({ ...fields, [k]: e.target.value })
        check(false)
      },
    }
  }
  async function submit() {
    if (disabled) return
    wait(true)
    fail('')
    try {
      if (action.type === 'export') {
        await issueDownload(project, 'export', {
          actor: person,
          format,
          confirmed,
          filters: action.filters,
          expected: action.count,
        })
        close()
      } else {
        const items = action.items.map(({ id, version }) => ({ id, version }))
        const response = await ix<{ count: number }>(project, 'bulk', {
          items,
          actor: person,
          change,
          confirmed,
        })
        done('已更新 ' + response.count + ' 条问题并记录处理历史')
      }
    } catch (e) {
      const message = (e as Error).message
      fail(message)
      if (action.type === 'export' && format === 'xlsx' && /CSV 压缩包|工作簿内容过大/.test(message)) {
        choose('zip')
        note((current) =>
          current
            ? { ...current, excelOk: false, reason: message }
            : current,
        )
      }
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      size="wide"
      title={
        action.type === 'export' ? (
          <>
            <Download size={19} />
            导出问题台账
          </>
        ) : (
          <>
            <ListChecks size={19} />
            批量处理 · {action.items.length} 条
          </>
        )
      }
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
          {action.type === 'export' && error && !info && (
            <button
              className="secondary"
              disabled={busy}
              onClick={() => {
                fail('')
                again((n) => n + 1)
              }}
            >
              重新预检
            </button>
          )}
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button className="primary" disabled={disabled} onClick={submit}>
            {busy ? <Spinner /> : null}
            {action.type === 'export' ? (format === 'zip' ? '下载 CSV 压缩包' : '下载内部台账') : '确认更新'}
          </button>
        </>
      }
    >
      <div className="ix">
        {action.type === 'export' ? (
          <>
            <div className="ix-info">
              <Files size={16} /> 将导出筛选范围内全部 <b>{action.count}</b>{' '}
              条问题，包含处理历史、外部来源、命中记录和知识研发关联。
            </div>
            {info && (
              <p className="ix-hint" role="status">
                {info.sheets.map((sheet) => `${sheet.name} ${sheet.rows} 行`).join(' · ')}
              </p>
            )}
            {overflow && (
              <p className="ix-hint" role="alert">
                {info.reason}
              </p>
            )}
            <label>
              文件类型
              <select
                value={format}
                onChange={(e) => choose(e.target.value)}
                disabled={busy || overflow}
              >
                <option value="xlsx">Excel 工作簿 · 6 张工作表，每表最多 8,000 行</option>
                <option value="zip">CSV 压缩包 · 大批量记录，含文件校验清单</option>
              </select>
            </label>
          </>
        ) : (
          <>
            <p>仅调整已填写的字段，原始证据和历史不变。关闭或重开需单独核实。</p>
            <details className="ix-block">
              <summary>查看所选 {action.items.length} 条问题</summary>
              {action.items.map((x) => (
                <p key={x.id}>
                  {x.owner} · {x.title} · V{x.version}
                </p>
              ))}
            </details>
            <div className="ix-grid">
              <label>
                新责任人
                <input {...props('owner')} maxLength={40} placeholder="保持原分派" />
              </label>
              <label>
                统一截止日期
                <input {...props('due')} type="date" />
              </label>
              <label>
                问题分类
                <select {...props('category')}>
                  <option value="">保持分类</option>
                  {['数据问题', '产品问题', '口径问题', '实施问题'].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </label>
              <label>
                优先级
                <select {...props('priority')}>
                  <option value="">保持级别</option>
                  {['高', '中', '低'].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </label>
            </div>
            <label>
              本次处理说明
              <textarea
                {...props('note')}
                rows={3}
                maxLength={2000}
                placeholder="留空保留最近说明，原说明始终保存在处理历史中"
              />
            </label>
          </>
        )}
        <label>
          经办人
          <input
            value={person}
            onChange={(e) => name(e.target.value)}
            maxLength={40}
            disabled={access.team || busy}
          />
        </label>
        <label className="ix-check">
          <input
            type="checkbox"
            disabled={busy}
            checked={confirmed}
            onChange={(e) => check(e.target.checked)}
          />
          {action.type === 'export' ? (
            <>
              我有权导出含内部证据和客户信息的文件，将按项目要求保管。
              <LockKeyhole size={14} />
            </>
          ) : (
            '已核对所选范围与修改内容，确认批量更新。'
          )}
        </label>
      </div>
    </Overlay>
  )
}
