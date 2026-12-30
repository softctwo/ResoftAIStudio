import { useState } from 'react'
import { ArrowRight, CheckCheck, Clock3, Download, Files, History, Trash2, Undo2, Upload } from 'lucide-react'
import { useAccess } from '../Access'
import { formatTime } from '../domain'
import { Overlay, Spinner } from '../common'
import { sizes } from '../batch'
import {
  identity,
  local,
  num,
  period,
  type Comparison,
  type Context,
  type Detail,
  type DocumentInfo,
  type Reader,
} from './reference'
import { Hints, KindMark, Loading, Pages, useQuery } from './Shared'
import DictionaryView from './DictionaryView'
import SourcePages from './SourcePages'

type Props = { d: Detail; c: Context }
function Changes({ d, c }: Props) {
  const [other, select] = useState(
    d.versions.find((v) => v.id === d.doc.previous)?.id || d.versions.find((v) => v.id !== d.doc.id)?.id,
  )
  const [page, go] = useState(1)
  const { value, error } = useQuery<Comparison>(c.request, 'compare', { id: d.doc.id, other }, !!other)
  const v = value
  const prior = d.versions.find((x) => x.id === v?.before)
  const next = d.versions.find((x) => x.id === v?.after)
  return (
    <>
      <div className="ref-revisions">
        {d.versions.map((x) => (
          <button key={x.id} aria-pressed={x.id === d.doc.id} onClick={() => c.read({ id: x.id })}>
            <History size={16} />
            <b>R{x.revision}</b>
            <span>{x.meta.release}</span>
            <small>{x.state}</small>
            <small>{period(x.meta)}</small>
          </button>
        ))}
      </div>
      {other && (
        <>
          <div className="ref-line">
            <label>
              对照版本
              <select
                value={other}
                onChange={(e) => {
                  select(e.target.value)
                  go(1)
                }}
              >
                {d.versions
                  .filter((x) => x.id !== d.doc.id)
                  .map((x) => (
                    <option key={x.id} value={x.id}>
                      R{x.revision} · {x.meta.release}
                    </option>
                  ))}
              </select>
            </label>
            {v && (
              <>
                <b>
                  R{prior?.revision} <ArrowRight size={13} /> R{next?.revision}
                </b>
                <small>
                  {v.structured ? '按表、字段和显式关联条件比较' : '按文本行保留增删，忽略空行与行序'}
                </small>
                <small>
                  增加 {num(v.counts.增加 || 0)} · 修改 {num(v.counts.修改 || 0)} · 删除{' '}
                  {num(v.counts.删除 || 0)}
                </small>
              </>
            )}
          </div>
          {!v ? (
            <Loading error={error} />
          ) : v.total ? (
            <div>
              <div className="ref-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>变化</th>
                      <th>定位</th>
                      <th>旧版内容</th>
                      <th>新版内容</th>
                    </tr>
                  </thead>
                  <tbody>
                    {v.items.slice((page - 1) * 20, page * 20).map((r, i) => (
                      <tr key={i}>
                        <td>
                          {r.action} · {r.kind}
                        </td>
                        <td>{r.key}</td>
                        <td>
                          {r.old || '—'}
                          {r.before && (
                            <button
                              className="ref-link"
                              onClick={() => c.read({ id: v.before, n: r.before })}
                            >
                              查旧版原文
                            </button>
                          )}
                        </td>
                        <td>
                          {r.new || '—'}
                          {r.after && (
                            <button className="ref-link" onClick={() => c.read({ id: v.after, n: r.after })}>
                              查新版原文
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {v.total > v.items.length && (
                <small>
                  共 {num(v.total)} 处，展示前 {v.items.length} 处。长段落截取前 600 字。
                </small>
              )}
              <Pages page={page} total={v.items.length} size={20} go={go} />
            </div>
          ) : (
            <p>上述比较范围内未发现内容变化。请另核对版本属性、原文布局与适用日期。</p>
          )}
        </>
      )}
      <dl className="ref-description">
        {Object.entries({
          原件: d.doc.filename + ' · ' + sizes(d.doc.bytes),
          检索版本: d.doc.stamp,
          '原件 SHA-256': d.doc.sha,
          索引方式: d.doc.summary.engine,
          业务主题: d.doc.meta.topics.join('、') || '未另行标注',
          适用期: period(d.doc.meta),
        }).map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      {d.history.map((v, i) => (
        <div className="ref-audit" key={i}>
          <Clock3 size={15} />
          <b>{v.event}</b>
          <span>{v.actor}</span>
          <small>{formatTime(v.created)}</small>
          <span>{v.note}</span>
        </div>
      ))}
    </>
  )
}

type Mutate = 'publish' | 'withdraw' | 'discard'
const actions = { publish: '核阅收录', withdraw: '撤回版本', discard: '移除草稿' }
export default function ReaderDesk({
  c,
  target,
  close,
  changed,
  revise,
}: {
  c: Context
  target: Reader
  close: () => void
  changed: (removed: boolean) => void
  revise: (d: DocumentInfo) => void
}) {
  const access = useAccess()
  const [attempt, retry] = useState(0)
  const info = useQuery<Detail>(c.request, 'detail', { id: target.id }, true, attempt)
  const d = info.value
  const [tab, switchTab] = useState(target.n ? 'source' : '')
  const [location, point] = useState(target)
  const [action, mutate] = useState<Mutate>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [ack, confirm] = useState(false)
  const [note, write] = useState('')
  const [exempt, setExempt] = useState(false)
  const [reason, setReason] = useState('')
  const full = d?.doc
  const table = !!full?.summary.fields
  const current = tab || (table ? 'dictionary' : 'source')
  const mine = full?.local
  function jump(n: number, line?: number) {
    switchTab('source')
    point({ id: target.id, n, line })
  }
  function start(op?: Mutate) {
    mutate(op)
    write('')
    fail('')
    confirm(false)
    setExempt(false)
    setReason('')
  }
  async function execute(op: Mutate | 'original' | 'extract') {
    if (!full || busy) return
    fail('')
    wait(true)
    try {
      if (op === 'original' || op === 'extract') {
        await c.download(op, { id: full.id })
        return
      }
      await c.request(op, {
        id: full.id,
        stamp: full.stamp,
        version: full.version,
        note,
        confirmed: ack,
        shared: ack && full.space === 'company',
        screenExempt: exempt,
        screenReason: reason,
      })
      changed(op === 'discard')
      start()
      c.toast(actions[op] + '已完成')
      if (op !== 'discard') retry((v) => v + 1)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const shared = full?.space === 'company'
  return (
    <Overlay
      title={
        <>
          <Files size={18} />
          {full?.title || '原件与索引'}
        </>
      }
      size="ref-overlay ref-reader"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error ? (
            <span className="ref-error" role="alert">
              {error}
            </span>
          ) : (
            <span className="ref-help">
              <span role="status">
                {c.tip || (full && 'R' + full.revision + ' · ' + full.state + ' · ' + full.summary.engine)}
              </span>
            </span>
          )}
          {full && d && !action && (
            <>
              {full.state === '草稿' && mine && d.discard && access.can('analysis') && (
                <button className="ref-link danger" disabled={busy} onClick={() => start('discard')}>
                  <Trash2 size={14} />
                  移除草稿
                </button>
              )}
              {full.state === '已发布' && mine && access.can('publish') && (
                <button className="ref-link danger" disabled={busy} onClick={() => start('withdraw')}>
                  <Undo2 size={14} />
                  撤回版本
                </button>
              )}
              {access.can('internal') && (
                <>
                  {table && !full.demo && full.state === '已发布' && (
                    <button className="secondary" disabled={busy} onClick={() => execute('extract')}>
                      <Download size={15} />
                      导出项目字典
                    </button>
                  )}
                  <button className="secondary" disabled={busy} onClick={() => execute('original')}>
                    <Download size={15} />
                    下载原件
                  </button>
                </>
              )}
              {full.state !== '草稿' &&
                d.versions[0].id === full.id &&
                mine &&
                !full.demo &&
                access.can('analysis') &&
                (!shared || !access.team || access.admin) && (
                  <button className="secondary" disabled={busy} onClick={() => revise(full)}>
                    <Upload size={15} />
                    登记新版
                  </button>
                )}
              {full.state === '草稿' && d.review && access.can('publish') && (
                <button className="primary" onClick={() => start('publish')} disabled={busy}>
                  <CheckCheck size={16} />
                  核阅收录
                </button>
              )}
            </>
          )}
          {action && (
            <>
              <button className="secondary" onClick={() => start()} disabled={busy}>
                取消
              </button>
              <button
                className="primary"
                onClick={() => execute(action)}
                disabled={busy || !ack || (action !== 'discard' && !note.trim())}
              >
                {busy && <Spinner />}确认{actions[action]}
              </button>
            </>
          )}
        </>
      }
    >
      {!d || !full ? (
        <Loading error={info.error} />
      ) : (
        <div className="ref-reader-body">
          <div className="ref-line">
            <KindMark kind={full.kind} />
            <b>{full.meta.role}</b>
            <span>{identity(full.meta)}</span>
            <small>
              {full.meta.release} · {period(full.meta)}
            </small>
            <span className="ref-grow" />
            <span className="ref-tag">{local(full)}</span>
          </div>
          {full.state === '草稿' && (!d.review || !access.can('publish')) && (
            <Hints lines={['等待其他有复核权限的成员核对原件与索引，尚未纳入查证范围。']} />
          )}
          {!!full.summary.notes.length && <Hints lines={full.summary.notes} />}
          {action && (
            <div className="ref-decision">
              <b>
                {actions[action]} · {shared ? '公司共享，所有项目可见' : '当前项目'}
              </b>
              {action !== 'discard' && (
                <textarea
                  aria-label="核阅说明"
                  maxLength={420}
                  value={note}
                  onChange={(e) => write(e.target.value)}
                  placeholder={
                    action === 'withdraw'
                      ? '请记录撤回原因及影响范围'
                      : '请填写版本、原文、页文和索引的核对依据'
                  }
                />
              )}
              <label className="ref-flag">
                <input type="checkbox" checked={ack} onChange={(e) => confirm(e.target.checked)} />
                {action === 'discard'
                  ? '确认移除此草稿、索引和原件，移除后无法恢复。'
                  : action === 'withdraw'
                    ? '确认撤回本版，保留历史记录，旧版不会自动恢复适用。'
                    : '已核对原件、页文、适用日期与查阅授权，同意收录。'}
              </label>
              {action === 'publish' && shared && !!(d.hits || []).length && (
                <>
                  <ul className="rg-findings">
                    {(d.hits || []).map((item) => (
                      <li key={item.kind + item.snippet}>
                        {item.hard ? '阻断' : '可说明后放行'} · {item.kind} · {item.snippet}
                      </li>
                    ))}
                  </ul>
                  {(d.hits || []).some((item) => !item.hard) && !(d.hits || []).some((item) => item.hard) && (
                    <>
                      <label className="ref-flag">
                        <input type="checkbox" checked={exempt} onChange={(e) => setExempt(e.target.checked)} />
                        以上命中为误报，说明理由后放行
                      </label>
                      <input
                        aria-label="误报理由"
                        maxLength={200}
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        placeholder="请说明为何这些命中可以进入公司范围"
                      />
                    </>
                  )}
                </>
              )}
            </div>
          )}
          <div className="ref-tabs">
            {table && (
              <button aria-pressed={current === 'dictionary'} onClick={() => switchTab('dictionary')}>
                查字典 · {num(full.summary.fields)} 字段
              </button>
            )}
            <button aria-pressed={current === 'source'} onClick={() => switchTab('source')}>
              原文与目录 · {num(full.summary.units)}
            </button>
            <button aria-pressed={current === 'versions'} onClick={() => switchTab('versions')}>
              版本与核阅 · {d.versions.length}
            </button>
          </div>
          {current === 'dictionary' ? (
            <DictionaryView d={full} c={c} jump={jump} />
          ) : current === 'versions' ? (
            <Changes d={d} c={c} />
          ) : (
            <SourcePages c={c} d={d} target={location} change={point} />
          )}
        </div>
      )}
    </Overlay>
  )
}
