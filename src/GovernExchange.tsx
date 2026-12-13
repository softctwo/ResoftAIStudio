import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, Download, FileSpreadsheet, FolderOpen, CheckCircle2 } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { formatTime } from './domain'
import { count } from './batch'
import { qa } from './quality'
import { unitName, versions } from './govern'
import {
  createPacket,
  readPackets,
  type ExchangeProps,
  type Incoming,
  type PacketPlan,
  type Packet,
  type Inbox,
  type Submission,
} from './governPackets'

type Content = ExchangeProps & { busy: boolean; setBusy: (v: boolean) => void; sent: (n: number) => void }
export function GovernExchange(props: ExchangeProps) {
  const access = useAccess()
  const [busy, setBusy] = useState(false)
  const [tab, view] = useState(
    access.can('internal') && props.groups.length ? 0 : access.can('issue') ? 1 : 2,
  )
  const [message, inform] = useState('')
  const sent = (n: number) => {
    inform('已生成 ' + n + ' 份工作簿，请在下载目录核对。尚未发送给任何人。')
    view(2)
  }
  const content = { ...props, busy, setBusy, sent }
  return (
    <Overlay
      size="gv-task"
      title={
        <>
          <FileSpreadsheet size={19} />
          整改反馈 · Excel 协作
        </>
      }
      onClose={() => {
        if (!busy) props.close()
      }}
    >
      <div className="qa qa-stack gv gp">
        <div className="qa-tabs">
          <div>
            {['生成反馈表', '回收反馈', '分发记录'].map(
              (t, i) =>
                (i === 0 ? access.can('internal') : i === 1 ? access.can('issue') : true) && (
                  <button
                    key={i}
                    className={tab === i ? 'selected' : ''}
                    disabled={busy}
                    onClick={() => {
                      view(i)
                      inform('')
                    }}
                  >
                    {t}
                  </button>
                ),
            )}
          </div>
          <small>
            第 {props.state.revision} 轮 · {props.state.board?.dimension || '按规则'}
          </small>
        </div>
        {message && (
          <p className="qa-line gv-success" role="status">
            <CheckCircle2 size={15} />
            {message}
          </p>
        )}
        {tab === 0 ? <Prepare {...content} /> : tab === 1 ? <Collect {...content} /> : <Log {...content} />}
      </div>
    </Overlay>
  )
}

function Prepare({ project, state, actor, groups, selected, busy, setBusy, sent }: Content) {
  const [plan, set] = useState<PacketPlan>()
  const [lines, locate] = useState(false)
  const [ok, approve] = useState(false)
  const [error, fail] = useState('')
  const id = state.latest
  useEffect(() => {
    if (!groups.length) return
    let stale = false
    set(undefined)
    approve(false)
    fail('')
    qa<PacketPlan>(project, 'govPackPlan', { id, actor, versions: versions(groups), locators: lines })
      .then((r) => {
        if (!stale) set(r)
      })
      .catch((e) => {
        if (!stale) fail(e.message)
      })
    return () => {
      stale = true
    }
  }, [project, actor, id, groups, lines])
  const download = async () => {
    if (!plan || lines !== plan.locators) return
    setBusy(true)
    fail('')
    try {
      await createPacket({
        project,
        id,
        actor,
        locators: lines,
        versions: versions(groups),
        digest: plan.digest,
      })
      sent(plan.groups.length)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  if (!groups.length) return <p>请先分派任务，再从清单中选择「整改中」的分组。</p>
  return (
    <>
      <div className="qa-bar">
        <div>
          <b>按责任范围和责任人拆分</b>
          <p>
            仅包含{selected ? '勾选' : '当前筛选'}范围内的 {groups.length}{' '}
            个「整改中」分组，每份工作簿独立回收。
          </p>
        </div>
        <label className="qa-consent">
          <input type="checkbox" checked={lines} disabled={busy} onChange={(e) => locate(e.target.checked)} />
          附材料摘要和源行示例
        </label>
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {!plan ? (
        !error && <Spinner />
      ) : (
        <>
          <div className="qa-scroll gp-scroll">
            <table>
              <thead>
                <tr>
                  <th>工作簿</th>
                  <th>{plan.dimension || '范围'}</th>
                  <th>责任人</th>
                  <th>整改组</th>
                  <th>本轮异常</th>
                  <th>包含规则</th>
                </tr>
              </thead>
              <tbody>
                {plan.groups.map((g, i) => (
                  <tr key={i}>
                    <td>
                      <FileSpreadsheet size={14} /> {String(i + 1).padStart(3, '0')}
                    </td>
                    <td className="gv-unit">{unitName(plan.dimension, g.unit)}</td>
                    <td>{g.owner}</td>
                    <td>{g.total}</td>
                    <td>{count(g.issues)}</td>
                    <td>{g.rules.join('、')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="qa-note">
            <p>
              工作簿包含机构、责任人、规则、字段、异常数和计划完成日。
              {lines
                ? '每组附原分派和本轮材料 SHA-256，各列出至多 12 个异常源行号。'
                : '默认不带材料摘要和行号。'}
              不附业务键和实际异常值。请检查规则文字与分组字段是否适合分发。
            </p>
            {plan.groups.length > 1 && (
              <p>
                <b>ZIP 内含内部索引。</b>请将每份工作簿单独交给对应人员，勿整包转发。
              </p>
            )}
          </div>
          <div className="qa-bar">
            <label className="qa-consent">
              <input type="checkbox" checked={ok} onChange={(e) => approve(e.target.checked)} />
              已核对分组、责任人和允许分享的内容
            </label>
            <button className="primary" disabled={!ok || busy || plan.locators !== lines} onClick={download}>
              {busy ? <Spinner /> : <Download size={15} />}生成 {plan.groups.length} 份
              {plan.groups.length > 1 ? '并下载 ZIP' : '并下载 Excel'}
            </button>
          </div>
        </>
      )}
    </>
  )
}

function Collect({ state, project, actor, busy, setBusy, refresh }: Content) {
  const [input, set] = useState<{ names: string[]; files: string[]; plan: Submission }>()
  const [names, describe] = useState<string[]>([])
  const [codes, pick] = useState<string[]>([])
  const [error, fail] = useState('')
  const [ok, approve] = useState(false)
  const [only, toggle] = useState(false)
  const [page, turn] = useState(0)
  const id = state.latest
  const load = async (docs: File[]) => {
    if (!docs.length) return
    const names = docs.map((f) => f.name)
    describe(names)
    set(undefined)
    setBusy(true)
    fail('')
    pick([])
    approve(false)
    toggle(false)
    turn(0)
    try {
      const files = await readPackets(docs)
      const plan = await qa<Submission>(project, 'govCollect', { id, actor, files })
      set({ files, names, plan })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const save = async () => {
    if (!input || !ok) return
    setBusy(true)
    fail('')
    try {
      const r = await qa<{ updated: number }>(project, 'govApply', {
        id,
        actor,
        confirmed: ok,
        files: input.files,
        digest: input.plan.digest,
        codes,
      })
      refresh('已回收 ' + r.updated + ' 组整改反馈，等待复测核验')
    } catch (e) {
      fail((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const ready = input?.plan.rows.filter((r) => r.status === '可回收') || []
  const rows =
    (only
      ? input?.plan.rows.filter((r) => !['可回收', '已回收', '未填写'].includes(r.status))
      : input?.plan.rows) || []
  const active = new Set(codes)
  const size = 30
  const cell = (r: Incoming) =>
    r.status === '可回收' ? (
      <input
        type="checkbox"
        aria-label={'回收文件 ' + r.file + ' 第 ' + r.line + ' 行'}
        checked={active.has(r.code)}
        disabled={busy}
        onChange={(e) => {
          pick(e.target.checked ? [...codes, r.code] : codes.filter((k) => k !== r.code))
          approve(false)
        }}
      />
    ) : null
  return (
    <>
      <div className="qa-bar">
        <div>
          <b>选择已填写的反馈表</b>
          <p>1 至 32 份 XLSX，单份不超过 1 MiB，合计不超过 4 MiB。请先解压并移除内部索引。</p>
        </div>
        <label className="gp-import">
          <input
            type="file"
            multiple
            aria-label="选择整改反馈文件"
            accept=".xlsx"
            disabled={busy}
            onChange={(e) => {
              const files = Array.from(e.target.files || [])
              e.target.value = ''
              load(files)
            }}
          />
          <FolderOpen size={15} />
          {busy ? <Spinner /> : input ? '重新选择' : '选择 Excel'}
        </label>
      </div>
      {!!names.length && (
        <details className="gp-names">
          <summary>文件编号 · {names.length} 份</summary>
          {names.map((name, i) => (
            <p key={i}>
              文件 {i + 1} · {name}
            </p>
          ))}
        </details>
      )}
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {!input ? (
        <p className="qa-note">
          可分批回收。同一任务已经收到的相同内容会跳过，答复不一致、已改派或依据不全的行会单独标记。预检不会提交反馈。
        </p>
      ) : (
        <>
          <div className="qa-bar">
            <div className="qa-line">
              {Object.entries(input.plan.counts).map(([k, n]) => (
                <span key={k} className={'qa-tag ' + (k === '可回收' ? 'ok' : k === '有冲突' ? 'hold' : '')}>
                  {k} {n}
                </span>
              ))}
            </div>
            <label className="qa-consent">
              <input
                type="checkbox"
                checked={only}
                onChange={(e) => {
                  toggle(e.target.checked)
                  turn(0)
                }}
              />
              仅看冲突、失效或待补充
            </label>
          </div>
          {!rows.length ? (
            <p>没有需要补充或重新核实的答复。</p>
          ) : (
            <div className="qa-scroll gp-scroll gp-review">
              <table>
                <thead>
                  <tr>
                    <th>
                      {!only && (
                        <input
                          type="checkbox"
                          aria-label="选择全部可回收项"
                          disabled={!ready.length || busy}
                          checked={!!ready.length && codes.length === ready.length}
                          onChange={(e) => {
                            pick(e.target.checked ? ready.map((t) => t.code) : [])
                            approve(false)
                          }}
                        />
                      )}
                    </th>
                    <th>来源</th>
                    <th>分组与规则</th>
                    <th>预检</th>
                    <th>原因与措施</th>
                    <th>依据与反馈人</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.slice(page * size, (page + 1) * size).map((r) => (
                    <tr
                      key={r.file + '-' + r.line}
                      className={active.has(r.code) && r.status === '可回收' ? 'qa-target' : ''}
                    >
                      <td>{cell(r)}</td>
                      <td title={input.names[r.file - 1]}>
                        文件 {r.file}
                        <small>第 {r.line} 行</small>
                      </td>
                      <td>
                        <span className="gv-unit">{unitName(state.board!.dimension, r.unit)}</span> · {r.rule}
                        <small>
                          {r.field}　{r.owner}
                        </small>
                      </td>
                      <td>
                        <b className={r.status === '可回收' ? 'gv-success' : ''}>{r.status}</b>
                        <small>{r.note}</small>
                      </td>
                      <td>
                        <b>{r.answer.cause}</b>
                        <p>{r.answer.analysis}</p>
                        {r.answer.measure}
                      </td>
                      <td>
                        {r.answer.reference}
                        <small>{r.answer.sender}</small>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {rows.length > size && (
            <div className="qa-line">
              <button aria-label="上一页" disabled={!page} onClick={() => turn(page - 1)}>
                <ArrowLeft size={14} />
              </button>
              {page + 1} / {Math.ceil(rows.length / size)}
              <button
                aria-label="下一页"
                disabled={(page + 1) * size >= rows.length}
                onClick={() => turn(page + 1)}
              >
                <ArrowRight size={14} />
              </button>
            </div>
          )}
          <small>
            勾选表头会选中所有页的可回收项。左侧文件序号对应上方列表。反馈人来自工作簿自报，本次回收人单独记录。回收后进入待复测。
          </small>
          <div className="qa-bar">
            <label className="qa-consent">
              <input
                type="checkbox"
                checked={ok}
                disabled={!codes.length || busy || only}
                onChange={(e) => approve(e.target.checked)}
              />
              已核实勾选项来源、结论与依据
            </label>
            <button className="primary" disabled={!codes.length || !ok || busy || only} onClick={save}>
              {busy && <Spinner />}确认回收 {codes.length} 组
            </button>
          </div>
        </>
      )}
    </>
  )
}

function Log({ project, state, actor, busy, setBusy }: Content) {
  const access = useAccess()
  const [data, show] = useState<Inbox>()
  const [page, turn] = useState(1)
  const [revision, refresh] = useState(0)
  const [packet, select] = useState<Packet>()
  const [note, write] = useState('')
  const [error, fail] = useState('')
  const id = state.latest
  useEffect(() => {
    let stale = false
    show(undefined)
    fail('')
    select(undefined)
    qa<Inbox>(project, 'govInbox', { id, page })
      .then((res) => {
        if (!stale) show(res)
      })
      .catch((e) => {
        if (!stale) fail(e.message)
      })
    return () => {
      stale = true
    }
  }, [page, revision, project, id])
  const cancel = async () => {
    if (!packet) return
    fail('')
    setBusy(true)
    try {
      await qa(project, 'govCancel', {
        id,
        actor,
        packet: packet.id,
        received: packet.received,
        reason: note,
        confirmed: true,
      })
      write('')
      select(undefined)
      refresh((n) => n + 1)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <div className="qa-bar">
        <p>记录每份工作簿的生成与回收。已改派或进入下一轮的未回收任务自动失效。</p>
        <button className="link" disabled={busy} onClick={() => refresh((n) => n + 1)}>
          刷新记录
        </button>
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {!data ? (
        !error && <Spinner />
      ) : !data.rows.length ? (
        <p className="qa-note">尚未生成反馈表。</p>
      ) : (
        <>
          <div className="qa-scroll gp-scroll gp-review">
            <table>
              <thead>
                <tr>
                  <th>编号与轮次</th>
                  <th>{state.board?.dimension || '范围'}</th>
                  <th>责任人</th>
                  <th>已回收 / 总数</th>
                  <th>状态</th>
                  <th>生成记录</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map((t) => (
                  <tr key={t.id}>
                    <td title={t.id}>
                      {t.id.slice(0, 12)}
                      <small>
                        第 {t.revision} 轮{t.locators ? ' · 含行号' : ''}
                      </small>
                    </td>
                    <td className="gv-unit">{unitName(state.board!.dimension, t.unit)}</td>
                    <td>{t.owner}</td>
                    <td>
                      {t.received} / {t.total}
                      <small>可回收 {t.waiting} 组</small>
                    </td>
                    <td>
                      <span
                        className={'qa-tag ' + (t.revoked ? 'watch' : t.total === t.received ? 'ok' : '')}
                      >
                        {t.status}
                      </span>
                      {!!t.revoked && (
                        <small>
                          {t.by} · {t.reason}
                        </small>
                      )}
                    </td>
                    <td>
                      {t.actor}
                      <small>{formatTime(t.created)}</small>
                    </td>
                    <td>
                      {access.can('internal') && t.canCancel ? (
                        <button
                          className="link"
                          disabled={busy}
                          onClick={() => {
                            select(t)
                            write('')
                          }}
                        >
                          撤回
                        </button>
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.total > data.size && (
            <div className="qa-line">
              <button aria-label="上一页" disabled={page <= 1 || busy} onClick={() => turn(page - 1)}>
                <ArrowLeft size={14} />
              </button>
              {page} / {Math.ceil(data.total / data.size)}
              <button
                aria-label="下一页"
                disabled={page * data.size >= data.total || busy}
                onClick={() => turn(page + 1)}
              >
                <ArrowRight size={14} />
              </button>
            </div>
          )}
          {packet && (
            <div className="qa-stack gv-proof">
              <p>
                撤回 {packet.id.slice(0, 12)} 将停止接收该表的其余答复，已登记的 {packet.received}{' '}
                组继续保留。此操作不会删除已下载的本地文件。
              </p>
              <label>
                撤回原因
                <input value={note} maxLength={200} onChange={(e) => write(e.target.value)} />
              </label>
              <div className="qa-line">
                <button className="secondary" disabled={busy} onClick={() => select(undefined)}>
                  取消
                </button>
                <button className="primary" disabled={!note.trim() || busy} onClick={cancel}>
                  确认撤回
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </>
  )
}
