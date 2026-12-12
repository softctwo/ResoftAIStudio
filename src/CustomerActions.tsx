import { useEffect, useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  ClipboardCheck,
  Download,
  FileSpreadsheet,
  History,
  LockKeyhole,
  TriangleAlert,
} from 'lucide-react'
import { useAccess } from './Access'
import { api, formatTime, type Ticket } from './domain'
import { count } from './batch'
import { Overlay, Spinner } from './common'
import {
  customer,
  exportMetadata,
  yn,
  type CustomerProps,
  type Details,
  type Proposal,
  type Field,
  type Definition,
} from './customer'

type Props = CustomerProps & { close: () => void; details: Details; changed: () => void }
type SyncProps = Props & { initialTable: string; book: number; done: (v: number) => void }
export function AdoptionDialog({
  project,
  details,
  actor,
  close,
  initialTable,
  book,
  done,
  dirty,
}: SyncProps) {
  const { asset, tables } = details
  const [mode, scope] = useState(initialTable ? 'table' : book ? 'linked' : 'all')
  const [table, pick] = useState(initialTable || tables.find((t) => t.fields > t.removed)?.table || '')
  const [overwrite, replace] = useState(false)
  const [proposal, propose] = useState<Proposal>()
  const [busy, wait] = useState(false)
  const [confirmed, check] = useState(false)
  const [error, fail] = useState('')
  const input = { mode, table: mode === 'table' ? table : '', overwrite, id: asset.id }
  const key = JSON.stringify(input)
  const [stamp, sign] = useState('')
  const active = stamp === key ? proposal : undefined
  useEffect(() => {
    let live = true
    check(false)
    fail('')
    sign('')
    customer<Proposal>(project, 'proposal', input)
      .then((r) => {
        if (live) {
          propose(r)
          sign(key)
        }
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, key])
  async function commit() {
    if (!active || dirty) return
    wait(true)
    fail('')
    try {
      const r = await customer<{ book: number }>(project, 'adopt', {
        ...input,
        token: active.token,
        actor,
        confirmed,
      })
      done(r.book)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      size="results md-import"
      title={
        <>
          <FileSpreadsheet size={17} />
          引用到工作簿
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <span className="bw-error" role="alert">
              {error}
            </span>
          )}
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={busy || !confirmed || dirty || active?.base !== book || !active?.changes.length}
            onClick={commit}
          >
            {busy ? <Spinner /> : <ClipboardCheck size={15} />}保存工作簿 V{(active?.base ?? book) + 1}
          </button>
        </>
      }
    >
      <div className="bw bc-form md-form">
        <div>
          <b>
            {asset.system} · 字典 V{asset.version}
          </b>
          <small>
            {book
              ? '以最新工作簿 V' + book + ' 为基础，写入新版本。'
              : '将创建空白标准工作簿，仅填充源字段目录。'}
            保留原有目标、场景、ODS 对应、加工逻辑和未匹配行。
          </small>
        </div>
        <div className="md-matrix">
          <label>
            引用范围
            <select value={mode} disabled={busy} onChange={(e) => scope(e.target.value)}>
              {book > 0 && <option value="linked">已登记或有明确引用的源字段</option>}
              <option value="table">仅所选表</option>
              <option value="all">当前系统全部字段</option>
            </select>
          </label>
          {mode === 'table' && (
            <label>
              物理表
              <select
                aria-label="选择引用表"
                disabled={busy}
                value={table}
                onChange={(e) => pick(e.target.value)}
              >
                {tables
                  .filter((t) => t.fields > t.removed)
                  .map((t) => (
                    <option key={t.table} value={t.table}>
                      {t.table} · {t.name}
                    </option>
                  ))}
              </select>
            </label>
          )}
          <label>
            处理已有定义
            <select
              aria-label="处理已有定义"
              value={overwrite ? 'sync' : 'fill'}
              disabled={busy}
              onChange={(e) => replace(e.target.value === 'sync')}
            >
              <option value="fill">仅补空白，保留人工值</option>
              <option value="sync">同步非空定义，更新旧值</option>
            </select>
          </label>
        </div>
        {!active && !error ? (
          <Spinner />
        ) : (
          active && (
            <>
              <div className="md-stats">
                {[
                  ['匹配字段', active.summary.matched],
                  ['追加', active.summary.added],
                  ['更新', active.summary.updated],
                  ['保留冲突值', active.summary.kept],
                  ['类型待核实', active.summary.pending],
                ].map(([k, v]) => (
                  <div key={k}>
                    <small>{k}</small>
                    <b>{count(+v)}</b>
                  </div>
                ))}
              </div>
              {active.base !== book && (
                <div className="bw-error">其他成员已保存更新版本，请关闭并刷新目录后重试。</div>
              )}
              {!!active.summary.kept && (
                <div className="bw-note">
                  已有不同值的单元格将保持原样。需要更新时，请明确选择“同步非空定义”。
                </div>
              )}
              {!active.changes.length ? (
                <p className="bw-note">当前范围没有需要写入的字段。请检查工作簿源系统及表名是否一致。</p>
              ) : (
                <>
                  <div className="bw-sample md-preview">
                    <table>
                      <thead>
                        <tr>
                          <th>源表 / 字段</th>
                          <th>操作</th>
                          <th>原定义</th>
                          <th>引用后定义</th>
                        </tr>
                      </thead>
                      <tbody>
                        {active.changes.map((row) => (
                          <tr key={row.address}>
                            <td>{row.address}</td>
                            <td>{row.status}</td>
                            <td>{row.old.map((x) => x || '—').join(' / ')}</td>
                            <td>{row.after.map((x) => x || '—').join(' / ')}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <small>
                    依次显示字段中文名、类型、表中文名和可空性。最多展示前 40
                    行。归档后请重新检查受影响的取数场景。
                  </small>
                  <label className="bw-check">
                    <input
                      type="checkbox"
                      checked={confirmed}
                      disabled={busy || active.base !== book || dirty}
                      onChange={(e) => check(e.target.checked)}
                    />
                    已核对系统、物理表、字段和更新范围，确认归档新版本
                  </label>
                </>
              )}
            </>
          )
        )}
      </div>
    </Overlay>
  )
}

export function FieldDialog({
  field,
  details,
  project,
  actor,
  changed,
  close,
  inspect,
  edit,
  message,
}: Props & { field: Field; inspect: () => void }) {
  const access = useAccess()
  const [open, register] = useState(false)
  const [owner, assign] = useState('')
  const [description, write] = useState(field.status === '未变' ? '' : field.reason)
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const removed = field.status === '移除'
  const before = field.previous
  const attrs: [keyof Definition, string][] = [
    ['tableName', '表中文名'],
    ['name', '字段中文名'],
    ['type', '数据类型'],
    ['nullable', '允许空值'],
    ['key', '是否主键'],
    ['domain', '值域'],
    ['note', '业务定义'],
    ['line', '源行号'],
  ]
  function render(v: Definition | null, key: keyof Definition) {
    if (!v) return '—'
    if (key === 'key' || key === 'nullable') return yn(v[key])
    return v[key] || '未提供'
  }
  async function ticket() {
    wait(true)
    fail('')
    try {
      let id = field.ticket
      if (!id) {
        const r = await customer<{ id: string; existing: boolean }>(project, 'issue', {
          actor,
          owner,
          description,
          address: field.address,
          id: details.asset.id,
        })
        id = r.id
        message(r.existing ? '已存在同一字段的工单' : '已登记元数据问题')
        changed()
      }
      const item = await api<Ticket>('case-detail', { project, id })
      close()
      edit(item)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      size="wide md-import"
      title="字段定义与变化"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            关闭
          </button>
          {field.ticket ? (
            <button className="secondary" disabled={busy} onClick={ticket}>
              问题 · {field.ticketStatus}
              <ArrowUpRight size={14} />
            </button>
          ) : (
            access.can('issue') && (
              <button
                className="secondary"
                disabled={busy || (open && (!owner.trim() || !description.trim()))}
                onClick={() => (open ? void ticket() : register(true))}
              >
                {open ? '确认登记' : '登记问题'}
              </button>
            )
          )}
          <button className="primary" disabled={busy} onClick={inspect}>
            查看字段影响
            <ArrowRight size={14} />
          </button>
        </>
      }
    >
      <div className="bw bc-form md-form">
        <div>
          <h3>
            {field.table}.{field.field}
          </h3>
          <small>
            {details.asset.system} · V{details.asset.version}　{field.tableName}　{field.name}
          </small>
        </div>
        <div className={'bw-note ' + (field.level === '高' ? 'md-danger' : '')}>
          <History size={15} />
          {field.status}　{field.reason || '与上一版一致'}
        </div>
        <div className="md-compare">
          <table>
            <thead>
              <tr>
                <th>定义项</th>
                <th>{details.asset.parent ? 'V' + (details.asset.version - 1) : '上版'}</th>
                <th>V{details.asset.version}</th>
              </tr>
            </thead>
            <tbody>
              {attrs.map(([key, label]) => (
                <tr key={key}>
                  <td>{label}</td>
                  <td>{render(before, key)}</td>
                  <td className={removed || (before && before[key] !== field[key]) ? 'highlight' : ''}>
                    {render(removed ? null : field, key)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {open && (
          <div className="md-matrix">
            <label>
              责任人
              <input maxLength={40} value={owner} onChange={(e) => assign(e.target.value)} />
            </label>
            <label>
              待核实内容
              <input maxLength={600} value={description} onChange={(e) => write(e.target.value)} />
            </label>
          </div>
        )}
        {error && (
          <div className="bw-error" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}

export function ExportDialog({ project, details, book, close }: Props & { book: number }) {
  const [ok, ack] = useState(false)
  const [lineage, include] = useState(Boolean(book))
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  async function handle() {
    wait(true)
    try {
      await exportMetadata(project, details.asset.id, lineage ? book : 0)
      close()
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  return (
    <Overlay
      title="导出项目内部元数据包"
      size="wide md-import"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button className="primary" disabled={busy || !ok} onClick={handle}>
            {busy ? <Spinner /> : <Download size={15} />}下载 ZIP
          </button>
        </>
      }
    >
      <div className="bw bc-form md-form">
        <div>
          <b>
            {details.asset.system} · V{details.asset.version}
          </b>
          <small>{formatTime(details.asset.created)} 归档</small>
        </div>
        {book > 0 && (
          <label className="bw-check">
            <input
              type="checkbox"
              checked={lineage}
              onChange={(e) => {
                ack(false)
                include(e.target.checked)
              }}
            />
            包含工作簿 V{book} 的映射影响
          </label>
        )}
        <p>
          包含全量字典、相对前一版本的变化和摘要清单。
          {lineage ? '同时导出所选工作簿取数关系。' : '映射影响仅含表头。'}表格为 UTF-8
          CSV，疑似公式前加单引号，请以文本导入。
        </p>
        <div className="bw-note">
          <LockKeyhole size={16} />
          包含客户元数据和取数规则，仅限本项目内部。不得直接用于跨项目发布。
        </div>
        {!!error && (
          <div className="bw-error" role="alert">
            <TriangleAlert size={15} />
            {error}
          </div>
        )}
        <label className="bw-check">
          <input type="checkbox" checked={ok} onChange={(e) => ack(e.target.checked)} />
          已获得项目内部导出授权并确认保管范围
        </label>
      </div>
    </Overlay>
  )
}
