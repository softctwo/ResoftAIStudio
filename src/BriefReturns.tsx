import { useMemo, useRef, useState } from 'react'
import { ArrowRight, CheckCircle2, FileSpreadsheet, Inbox, Upload } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { formatTime } from './domain'
import { toFile, type Call } from './meeting'
import type { Answer } from './briefing'
import { workbook } from './trial'
import { Deferred } from './BriefDeferred'
import {
  sources,
  grouped,
  disputed,
  type Incoming,
  type Claim,
  type Config,
  type Preview,
  type Receipt,
  type History,
} from './brief-returns'
import './brief-returns.css'

type Props = {
  project: string
  call: Call
  open: (id: string) => void
  close: () => void
  changed: () => Promise<void>
  dirty: boolean
}
function Documents({ files, names }: { files: Config[]; names?: Incoming[] }) {
  return (
    <details className="bret-files" open={files.some((x) => x.error)}>
      <summary>文件与核对结果 · {files.length} 份</summary>
      <div className="mt-scroll">
        <table className="mt-table">
          <thead>
            <tr>
              <th>文件序号{names ? ' / 文件名' : ''}</th>
              <th>提纲与岗位</th>
              <th>已填 / 题数</th>
              <th>核对结果</th>
              <th>SHA-256</th>
            </tr>
          </thead>
          <tbody>
            {files.map((f) => (
              <tr key={f.index}>
                <td>
                  文件 {f.index}
                  <small>{names?.[f.index - 1]?.name}</small>
                </td>
                <td>
                  {f.title || '—'}
                  <small>{f.role}</small>
                </td>
                <td>{f.answers !== undefined ? f.answers + ' / ' + f.total : '—'}</td>
                <td>
                  {f.error ? (
                    <strong className="bret-warn">{f.error}</strong>
                  ) : f.duplicate ? (
                    '同文件 ' + f.duplicate + '，跳过'
                  ) : f.dispatch ? (
                    <details>
                      <summary>分岗批次 · {f.versions?.length || 0} 场</summary>
                      <small>#{f.dispatch.slice(0, 10)}</small>
                      {f.versions?.map((v) => (
                        <small key={v.code}>
                          {v.code}　R{v.base} → R{v.revision}
                        </small>
                      ))}
                    </details>
                  ) : (
                    '发出 R' + f.base + ' · 当前 R' + f.revision
                  )}
                </td>
                <td>
                  <details>
                    <summary>{f.sha.slice(0, 12)}</summary>
                    <code>{f.sha}</code>
                  </details>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}
function Words({ value }: { value: Answer }) {
  return (
    <div className="bret-words">
      <div>{value.answer}</div>
      <small>
        <b className={value.resolved ? '' : 'bret-warn'}>{value.status}</b>　{value.author} · {value.day}　
        {value.basis}
      </small>
    </div>
  )
}
function Evidence({
  detail,
  record,
  open,
  download,
}: Receipt & { open: (id: string) => void; download?: () => void }) {
  const [limit, increase] = useState(50)
  const [filter, scope] = useState('')
  const rows = detail.items.filter(
    (i) => !filter || (filter === '已采纳' ? i.accepted : filter === '未采纳' ? !i.accepted : disputed(i)),
  )
  return (
    <div className="bret-pane">
      <div className="bret-line bret-verdict">
        <CheckCircle2 size={19} />
        <b>
          已采纳 {record.applied} 项 · {record.records} 份提纲已更新
        </b>
        <small>
          {formatTime(record.created)}　{record.actor}
        </small>
      </div>
      <p>
        本批已答复 {detail.resolved} 项，需补证 {record.applied - detail.resolved} 项。更正 {record.changes}{' '}
        项。未入档的答复需要保留原文件，后续可以重新核对。
      </p>
      <details>
        <summary>回收标识 {record.id.slice(0, 12)} · 查看完整摘要</summary>
        <code>
          {record.id}　{record.digest}
        </code>
      </details>
      <div className="bret-ledger">
        {detail.applied.map((x) => (
          <button key={x.id} onClick={() => open(x.id)} title={x.digest}>
            <b>
              {x.title} · R{x.revision}
            </b>
            <span>
              采纳 {x.count} 项，查看该版
              <ArrowRight size={14} />
            </span>
          </button>
        ))}
      </div>
      <Deferred files={detail.files} title="回收时含暂停场次的原件" />
      {detail.deferNote && (
        <div className="bret-line">
          <b>共暂缓 {detail.stats.deferred} 行</b>
          <span>{detail.deferNote}</span>
          {download && (
            <button className="link" onClick={download}>
              下载暂缓清单
            </button>
          )}
        </div>
      )}
      <Documents files={detail.files} />
      <div className="bret-line">
        <b>本次取舍 · {rows.length} 项</b>
        <select
          value={filter}
          aria-label="筛选回收记录"
          onChange={(e) => {
            scope(e.target.value)
            increase(50)
          }}
        >
          <option value="">全部答复</option>
          <option>已采纳</option>
          <option>未采纳</option>
          <option>冲突与更正</option>
        </select>
      </div>
      <div className="mt-scroll">
        <table className="mt-table">
          <thead>
            <tr>
              <th>提纲 / 核实事项</th>
              <th>回传定位</th>
              <th>预检</th>
              <th>取舍与依据</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, limit).map((r) => (
              <tr key={r.id}>
                <td>
                  {r.key} · {r.subject}
                  <small>
                    {r.title} · R{r.revision}
                  </small>
                </td>
                <td>{sources(r)}</td>
                <td>{r.status}</td>
                <td>
                  {r.accepted ? '已采纳' : r.status === '相同' ? '跳过' : '未采纳'}
                  {r.reason && <small>{r.reason}</small>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {limit < rows.length && (
        <button className="link" onClick={() => increase(limit + 100)}>
          显示更多取舍记录
        </button>
      )}
    </div>
  )
}

const statuses = ['全部', '新增', '冲突与更正', '相同', '需补证', '已勾选']
export function BriefReturns({ project, call, open, close, changed, dirty }: Props) {
  const { can } = useAccess()
  const allowed = can('analysis')
  const [history, list] = useState<History>()
  const [saved, record] = useState<Receipt>()
  const [review, update] = useState<Preview>()
  const [active, busy] = useState(false)
  const [error, fail] = useState('')
  const [chosen, pick] = useState<Record<string, string>>({})
  const [notes, write] = useState<Record<string, string>>({})
  const [filter, scope] = useState(statuses[0])
  const [q, search] = useState('')
  const [count, more] = useState(12)
  const [confirmed, ack] = useState(false)
  const [skip, ignore] = useState(false)
  const [deferNote, explain] = useState('')
  const [confirmDeferred, verify] = useState(false)
  const separate = (review?.files || []).filter((f) => f.separate).map((f) => f.sha)
  const field = useRef<HTMLInputElement>(null)
  const files = useRef<Incoming[]>([])
  const stats = review?.stats
  const groups = useMemo(() => grouped(review), [review])
  const term = q.trim().toLowerCase()
  const matches = groups.filter((g) =>
    g.items.some((x) => {
      if (
        term &&
        ![x.subject, x.key, x.title, x.incoming.author, x.incoming.basis, x.incoming.answer]
          .join(' ')
          .toLowerCase()
          .includes(term)
      )
        return false
      if (filter === '冲突与更正') return x.conflict || disputed(x)
      if (filter === '已勾选') return chosen[g.key] === x.id
      if (filter === '需补证') return !x.incoming.resolved
      return filter === statuses[0] || x.status === filter
    }),
  )
  const items = review?.items || []
  const chosenRows = items.filter((x) => chosen[x.slot] === x.id)
  const needs = chosenRows.filter((x) => disputed(x) && (notes[x.id] || '').trim().length < 4)
  const current = !!review && !history && !saved
  const go = async (fn: () => Promise<void>) => {
    if (active) return
    busy(true)
    fail('')
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      busy(false)
    }
  }
  function reset() {
    files.current = []
    pick({})
    write({})
    scope(statuses[0])
    search('')
    update(undefined)
    ack(false)
    ignore(false)
    explain('')
    verify(false)
    more(12)
  }
  function inbox(selected: File[]) {
    if (!selected.length || !allowed || dirty) return
    void go(async () => {
      if (
        selected.length > 60 ||
        selected.reduce((n, f) => n + f.size, 0) > 16777216 ||
        selected.some((f) => !f.name.toLowerCase().endsWith('.xlsx'))
      )
        throw Error('请选择 1 至 60 份 Excel 答复表（.xlsx），合计不超过 16 MiB')
      const encoded = await Promise.all(selected.map((f) => toFile(f)))
      const check = await call<Preview>('briefReceive', { files: encoded })
      reset()
      files.current = encoded
      update(check)
    })
  }
  function split(hash: string) {
    void go(async () => {
      const encoded = files.current
      const scope = separate.includes(hash) ? separate.filter((k) => k !== hash) : [...separate, hash]
      const next = await call<Preview>('briefReceive', { files: encoded, separate: scope })
      reset()
      files.current = encoded
      update(next)
    })
  }
  function load(offset = 0) {
    void go(async () => {
      list(await call<History>('briefReceipts', { offset }))
      record(undefined)
    })
  }
  function select(id: string) {
    void go(async () => record(await call<Receipt>('briefReceipt', { id })))
  }
  function toggle(r: Claim, on: boolean) {
    const values = { ...chosen }
    if (on) values[r.slot] = r.id
    else delete values[r.slot]
    pick(values)
    ack(false)
  }
  const selectable = matches.flatMap((g) =>
    g.items.filter((r) => r.status === '新增' && r.incoming.resolved && !chosen[r.slot]),
  )
  const confirm = () =>
    void go(async () => {
      const result = await call<Receipt>('briefAdopt', {
        files: files.current,
        token: review!.token,
        confirmed,
        skipErrors: skip,
        separate,
        confirmDeferred,
        deferNote,
        selection: chosenRows.map((x) => ({ id: x.id, reason: notes[x.id] || '' })),
      })
      record(result)
      reset()
      try {
        await changed()
      } catch {
        fail('已保存本次回收记录，请稍后刷新项目。')
      }
    })
  function leave() {
    if (!active) close()
  }
  const choose = (f: string) => {
    scope(f)
    more(12)
  }
  return (
    <Overlay
      size="bf-window bret-popup"
      title={
        <>
          <Inbox size={18} />
          批量回收答复 {active && <Spinner />}
        </>
      }
      onClose={leave}
      footer={
        <>
          {error && (
            <div role="alert" className="bret-error">
              {error}
            </div>
          )}
          {current && !!chosenRows.length && (
            <div className="bret-ack">
              <label className="mt-check">
                <input
                  type="checkbox"
                  checked={confirmed}
                  disabled={active}
                  onChange={(e) => ack(e.target.checked)}
                />
                已核对 {chosenRows.length} 项答复与依据，更新 {new Set(chosenRows.map((k) => k.brief)).size}{' '}
                份提纲，并留存本次取舍记录。
              </label>
              {!!needs.length && (
                <button
                  className="link"
                  onClick={() => {
                    choose('已勾选')
                    search('')
                  }}
                >
                  待补取舍依据 {needs.length} 项
                </button>
              )}
            </div>
          )}
          {saved && (
            <button className="secondary" disabled={active} onClick={() => load(history?.offset)}>
              回收记录
            </button>
          )}
          {(saved || history) && allowed && (
            <button
              className="secondary"
              disabled={active}
              onClick={() => {
                list(undefined)
                record(undefined)
                fail('')
              }}
            >
              {review ? '返回本批' : '继续回收'}
            </button>
          )}
          <button className="secondary" disabled={active} onClick={leave}>
            完成
          </button>
          {current && (
            <button
              className="primary"
              disabled={
                dirty ||
                active ||
                !confirmed ||
                !!needs.length ||
                !!(stats?.deferred && (!confirmDeferred || deferNote.trim().length < 4)) ||
                !chosenRows.length ||
                !!(stats?.failed && !skip)
              }
              onClick={confirm}
            >
              采纳 {chosenRows.length} 项
            </button>
          )}
        </>
      }
    >
      {saved ? (
        <Evidence
          {...saved}
          open={open}
          download={
            can('internal')
              ? () =>
                  void go(() =>
                    workbook(
                      project,
                      'briefDeferredFile',
                      { id: saved.record.id, digest: saved.record.digest },
                      '访谈暂缓-' + saved.record.id.slice(0, 10),
                    ),
                  )
              : undefined
          }
        />
      ) : history ? (
        <div className="bret-pane">
          <div className="bret-line">
            <h3>回收记录</h3>
            <span>仅记录确认采纳的批次</span>
          </div>
          {!history.items.length && <p>暂无回收记录</p>}
          <div className="bret-ledger">
            {history.items.map((h) => (
              <button key={h.id} onClick={() => select(h.id)}>
                <div>
                  <b>
                    {formatTime(h.created)} · {h.actor}
                  </b>
                  <small>
                    {h.id.slice(0, 12)}　{h.files} 份文件 · 校验未通过 {h.failed} · 冲突题 {h.disputed}
                  </small>
                </div>
                <span>
                  采纳 {h.applied} 项 · 更新 {h.records} 份提纲
                  <ArrowRight size={14} />
                </span>
              </button>
            ))}
          </div>
          <div className="bret-line">
            <button
              className="link"
              disabled={!history.offset || active}
              onClick={() => load(history.offset - 30)}
            >
              上一页
            </button>
            <button
              className="link"
              disabled={!history.more || active}
              onClick={() => load(history.offset + 30)}
            >
              下一页
            </button>
          </div>
        </div>
      ) : (
        <div className="bret-pane">
          <div className="bret-line">
            <input
              type="file"
              hidden
              aria-label="上传多份访谈答复"
              ref={field}
              accept=".xlsx"
              multiple
              onChange={(e) => {
                inbox(Array.from(e.target.files || []))
                e.target.value = ''
              }}
            />
            {allowed && (
              <button className="primary" disabled={active || dirty} onClick={() => field.current?.click()}>
                <Upload size={15} />
                {review ? '重新选择答复表' : '选择答复表'}
              </button>
            )}
            <span>每批 60 份以内 · 合计 16 MiB · 最多 6,000 条已填答复</span>
            <button className="link" disabled={active} onClick={() => load()}>
              回收记录
              <ArrowRight size={15} />
            </button>
          </div>
          {dirty && <div className="bret-warn">请先处理尚未保存的工作簿编辑。</div>}
          {!stats || !review ? (
            <div className="bret-empty">
              <FileSpreadsheet size={34} />
              <strong>{allowed ? '把各岗位回传的 Excel 放在同一批核对' : '查看项目的回收记录'}</strong>
              <span>
                支持「分岗发放」的多场答复表和「会前提纲」的单场答复表。请先解压 ZIP。
                <br />
                每份文件整表校验，同一题的不同答复需要人工取舍。
              </span>
              <small>
                预检不保存回传文件。确认后保留采纳的答复、来源摘要和取舍依据，原始文件请按项目要求保管。
              </small>
            </div>
          ) : (
            <>
              <div className="bret-stats">
                <div>
                  <small>有效文件</small>
                  <b>
                    {stats.valid} / {stats.total}
                  </b>
                  <small>
                    重复 {stats.copies} · 未通过 {stats.failed}
                  </small>
                </div>
                <button onClick={() => choose('全部')}>
                  <small>涉及问题</small>
                  <b>{stats.questions}</b>
                  <small>
                    已核对 {stats.replies} 条 · 合并 {stats.merged} 条
                  </small>
                </button>
                <button onClick={() => choose('新增')}>
                  <small>无冲突新增</small>
                  <b>{stats.fresh}</b>
                  <small>可分批采纳</small>
                </button>
                <button onClick={() => choose('冲突与更正')}>
                  <small>冲突与更正</small>
                  <b>{stats.conflicts + stats.changes}</b>
                  <small>
                    多方 {stats.conflicts} · 与存档不同 {stats.changes}
                  </small>
                </button>
                <button onClick={() => choose('相同')}>
                  <small>与存档相同</small>
                  <b>{stats.same}</b>
                  <small>保留当前版本</small>
                </button>
              </div>
              <Deferred files={review.files} toggle={split} busy={active || dirty} />
              {!!stats.deferred && (
                <div className="bret-why">
                  <label className="mt-check">
                    <input
                      type="checkbox"
                      disabled={active}
                      checked={confirmDeferred}
                      onChange={(e) => {
                        verify(e.target.checked)
                        ack(false)
                      }}
                    />
                    已核对暂缓的 {stats.deferred} 行，本次不采纳，保留原件跟进
                  </label>
                  <input
                    aria-label="暂缓处理依据"
                    disabled={active}
                    placeholder="填入跟进依据或安排，至少 4 字"
                    maxLength={220}
                    value={deferNote}
                    onChange={(e) => {
                      explain(e.target.value)
                      ack(false)
                    }}
                  />
                </div>
              )}
              <Documents files={review.files} names={files.current} />
              {!!stats.failed && (
                <label className="mt-check bret-warn">
                  <input
                    type="checkbox"
                    disabled={active}
                    checked={skip}
                    onChange={(e) => {
                      ignore(e.target.checked)
                      ack(false)
                    }}
                  />
                  已核对未通过原因，本次跳过这 {stats.failed} 份文件。
                </label>
              )}
              <div className="bret-line">
                <input
                  aria-label="检索回传答复"
                  placeholder="按题号、字段、答复人或原文检索"
                  maxLength={100}
                  value={q}
                  onChange={(e) => {
                    search(e.target.value)
                    more(12)
                  }}
                />
                <select aria-label="答复状态筛选" value={filter} onChange={(e) => choose(e.target.value)}>
                  {statuses.map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
                <small>{matches.length} 题</small>
                <button
                  className="link"
                  disabled={active || !selectable.length}
                  onClick={() => {
                    pick({ ...chosen, ...Object.fromEntries(selectable.map((x) => [x.slot, x.id])) })
                    ack(false)
                  }}
                >
                  勾选筛选内新增已答复 {selectable.length} 项
                </button>
                <button
                  className="link"
                  disabled={active || !chosenRows.length}
                  onClick={() => {
                    pick({})
                    ack(false)
                  }}
                >
                  清空选择
                </button>
              </div>
              <div className="bret-groups">
                {!matches.length && <p>没有符合条件的答复</p>}
                {matches.slice(0, count).map((g) => {
                  const first = g.items[0]
                  return (
                    <section className="bret-group" key={g.key}>
                      <div className="bret-base">
                        <header>
                          <b>
                            {first.key} · {first.subject}
                          </b>
                          <em className={first.conflict || disputed(first) ? 'bret-warn' : ''}>
                            {first.conflict ? '多方冲突' : first.status}
                          </em>
                        </header>
                        <small>
                          {first.title} · R{first.revision}　#{first.brief.slice(0, 8)}
                        </small>
                        {first.prior ? (
                          <>
                            <b>当前存档</b>
                            <Words value={first.prior} />
                          </>
                        ) : (
                          <small>当前尚无答复</small>
                        )}
                      </div>
                      <div>
                        {g.items.map((r) => {
                          const checked = chosen[r.slot] === r.id
                          return (
                            <div key={r.id} className={'bret-option' + (checked ? ' selected' : '')}>
                              <label className="mt-check">
                                <input
                                  type="checkbox"
                                  checked={checked}
                                  disabled={active || r.status === '相同'}
                                  onChange={(e) => toggle(r, e.target.checked)}
                                />
                                <div>
                                  <strong>
                                    {sources(r)}
                                    {r.status === '相同' ? ' · 与存档相同' : ''}
                                  </strong>
                                  <Words value={r.incoming} />
                                </div>
                              </label>
                              {checked && disputed(r) && (
                                <input
                                  aria-label={'取舍依据 ' + r.key}
                                  placeholder="填写取舍依据或更正凭证，至少 4 字"
                                  maxLength={220}
                                  value={notes[r.id] || ''}
                                  disabled={active}
                                  onChange={(e) => {
                                    write({ ...notes, [r.id]: e.target.value })
                                    ack(false)
                                  }}
                                />
                              )}
                            </div>
                          )
                        })}
                      </div>
                    </section>
                  )
                })}
                {matches.length > count && (
                  <button className="link" onClick={() => more((x) => x + 30)}>
                    再显示 {Math.min(matches.length - count, 30)} 题
                  </button>
                )}
              </div>
            </>
          )}
        </div>
      )}
    </Overlay>
  )
}
