import { MergeEntry } from './ExtractMerge'
import type { DeskProps } from './extract'
import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Download,
  Clock3,
  FolderOpen,
  Layers,
  RefreshCw,
  Square,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { count } from './batch'
import { extract, exportFile, status, activeRun, type Design, type RunHead, type Binding } from './extract'
import { ExtractSource } from './ExtractSource'
import type { SharedPlan } from './ExtractGroupReview'

type Props = Pick<DeskProps, 'test' | 'compare'> & {
  actor: string
  project: string
  book: Design
  date: string
  current: boolean
  close: () => void
  result: (key: string) => void
  refresh: () => void
}
type Item = RunHead & { cached: number; loaded: number; where: string; warnings: number; inputs: Binding[] }
type Receipt = {
  group: {
    id: string
    index: number
    count: number
    note: string
    sources: number
    references: number
    token: string
  }
  items: Item[]
}
type Past = {
  id: string
  note: string
  created: number
  date: string
  version: number
  actor: string
  ready: number
  blocked: number
  active: number
  total: number
}

function Activity({
  project,
  initial,
  test,
  compare,
  actor,
  back,
  result,
  close,
  refresh,
}: Pick<Props, 'test' | 'compare' | 'actor' | 'result' | 'project' | 'close' | 'refresh'> & {
  initial: string
  back: () => void
}) {
  const { can } = useAccess()
  const [data, show] = useState<Receipt>()
  const [error, fail] = useState('')
  const [stopping, stop] = useState(false)
  const [busy, wait] = useState(false)
  const [poll, again] = useState(0)
  const [scope, filter] = useState('')
  const [q, find] = useState('')
  const records = data?.items || []
  const active = records.filter(activeRun).length
  const passed = records.filter((x) => x.state === 'ready').length
  const blocked = records.filter((x) => x.state === 'blocked').length
  const failed = records.filter((x) => ['failed', 'cancelled'].includes(x.state)).length
  const cached = records.reduce((v, r) => v + r.cached, 0)
  const loaded = records.reduce((v, r) => v + r.loaded, 0)
  const first = records[0]
  const finished = !!data && !active
  const rows = records.filter(
    (x) =>
      (!scope ||
        (scope === 'active'
          ? activeRun(x)
          : scope === 'other'
            ? ['failed', 'cancelled'].includes(x.state)
            : scope === x.state)) &&
      [x.target, x.scene, x.name, x.step].join(' ').toLowerCase().includes(q.toLowerCase().trim()),
  )
  useEffect(() => {
    let alive = true
    let timer: number | undefined
    async function read() {
      try {
        const r = await extract<Receipt>(project, 'groupStatus', { id: initial })
        if (!alive) return
        show(r)
        fail('')
        if (r.items.some(activeRun)) timer = window.setTimeout(read, 1400)
      } catch (e) {
        if (alive) fail((e as Error).message)
      }
    }
    if (!busy) void read()
    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [project, initial, poll, busy])
  useEffect(() => {
    if (finished) {
      stop(false)
      refresh()
    }
  }, [finished])
  async function stopAll() {
    wait(true)
    fail('')
    try {
      show(await extract<Receipt>(project, 'groupStop', { id: initial, confirmed: true }))
      stop(false)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title="联调组执行记录"
      size="results eg-box"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {active > 0 && can('batch') && (
            <button className="secondary eg-stop" disabled={busy} onClick={() => stop(!stopping)}>
              {stopping ? (
                '取消停止'
              ) : (
                <>
                  <Square size={14} />
                  停止未完成场景
                </>
              )}
            </button>
          )}
          {stopping && !!active && (
            <button className="primary" disabled={busy} onClick={stopAll}>
              确认停止剩余场景
            </button>
          )}
          {!stopping && (
            <button className="secondary" disabled={busy} onClick={back}>
              <ArrowLeft size={15} />
              全部联调组
            </button>
          )}
          <button className="primary" disabled={busy} onClick={close}>
            {active ? '后台继续执行' : '完成'}
          </button>
        </>
      }
    >
      <section className="eg-review">
        <div className="eg-row">
          <b>联调组 {initial.slice(0, 8).toUpperCase()}</b>
          {first && (
            <span>
              V{first.version}　{first.date}　{first.actor}
            </span>
          )}
          <button className="link eg-end" disabled={busy} onClick={() => again((n) => n + 1)}>
            <RefreshCw size={14} />
            刷新记录
          </button>
        </div>
        {error && (
          <div className="bw-error" role="alert">
            {error}
          </div>
        )}
        {!data && !error && <Spinner />}
        {data && (
          <>
            <div className="eg-note">
              <Layers size={18} />
              <div>
                <b>{data.group.note}</b>
                <p>
                  {data.group.count} 场联调 · 材料绑定 {data.group.sources} 次，场景引用{' '}
                  {data.group.references} 次 · 依据 {data.group.token.slice(0, 14)}
                </p>
                {cached > 0 && (
                  <p>
                    已出结果的场景共完整装载 {loaded} 次，复用组内只读数据 {cached} 次。每场独立核实来源摘要。
                  </p>
                )}
              </div>
            </div>
            {finished && <MergeEntry {...{ actor, test, compare, records, project, group: initial }} />}
            <div className="eg-stats">
              {(
                [
                  ['', '全部场景', records.length],
                  ['active', '排队及执行中', active],
                  ['ready', '已通过', passed],
                  ['blocked', '异常拦截', blocked],
                  ['other', '失败及停止', failed],
                ] as const
              ).map(([key, label, n]) => (
                <button key={key} aria-pressed={key === scope} onClick={() => filter(key)}>
                  <span>{label}</span>
                  <b>{n}</b>
                </button>
              ))}
            </div>
            <div className="eg-row">
              <input
                type="search"
                aria-label="筛选联调组结果"
                value={q}
                onChange={(e) => find(e.target.value)}
                placeholder="查场景、目标或执行提示"
              />
              <small>{rows.length} 个场景 · 通过只代表本次联调未拦截，请继续进行质量校验和报送比对。</small>
            </div>
            {stopping && (
              <div className="eg-warn">将停止本组排队或正在执行的场景。已经完成的结果和异常保留。</div>
            )}
            <div className="eg-scroll eg-runs">
              <table>
                <thead>
                  <tr>
                    <th>目标与场景</th>
                    <th>输入及筛选</th>
                    <th>状态</th>
                    <th>结果行</th>
                    <th>异常</th>
                    <th>后续处理</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id}>
                      <td>
                        <strong>
                          {r.scene} · {r.name}
                        </strong>
                        <small>
                          {r.target} {r.demo ? '· 合成演练' : ''}
                        </small>
                      </td>
                      <td>
                        <details>
                          <summary>
                            {r.inputs.length} 张源表{r.cached > 0 ? ' · 复用 ' + r.cached + ' 张' : ''}
                          </summary>
                          {r.inputs.map((b) => (
                            <small key={b.key}>
                              {b.key} ← {b.name} · {b.sha.slice(0, 10)}
                            </small>
                          ))}
                          <code>{r.where || '全部主表记录'}</code>
                        </details>
                      </td>
                      <td>
                        <span className={'eg-status ' + r.state}>{status(r.state, r.demo)}</span>
                        <small>{r.step}</small>
                      </td>
                      <td>{activeRun(r) ? '—' : count(r.rows)}</td>
                      <td>{r.issues ? count(r.issues) : '—'}</td>
                      <td>
                        <button className="link" disabled={busy} onClick={() => result(r.id)}>
                          {r.state === 'blocked' ? '查看异常' : r.state === 'ready' ? '查看产出' : '查看联调'}
                          <ArrowRight size={13} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!rows.length && <p className="eg-empty">没有符合筛选的场景。</p>}
            </div>
          </>
        )}
      </section>
    </Overlay>
  )
}

function History({ project, open }: { project: string; open: (k: string) => void }) {
  const [items, show] = useState<Past[]>()
  const [error, fail] = useState('')
  useEffect(() => {
    let live = true
    extract<Past[]>(project, 'groupList')
      .then((v) => {
        if (live) show(v)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project])
  if (error)
    return (
      <div className="bw-error" role="alert">
        {error}
      </div>
    )
  if (!items) return <Spinner />
  if (!items.length) return <div className="eg-empty">此项目还没有联调组。</div>
  return (
    <div className="eg-review">
      <small>按提交时间列出当前项目最近 100 组。再次进入时可回看原组中所有场景。</small>
      <div className="eg-scroll eg-runs">
        <table>
          <thead>
            <tr>
              <th>工作簿与报送日</th>
              <th>经办及分组依据</th>
              <th>进度</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {items.map((x) => (
              <tr key={x.id}>
                <td>
                  V{x.version} · {x.date}
                  <small>
                    {x.id.slice(0, 8).toUpperCase()} · {formatTime(x.created)}
                  </small>
                </td>
                <td>
                  {x.note}
                  <small>{x.actor}</small>
                </td>
                <td>
                  通过 {x.ready} / {x.total}
                  <small>
                    未完成 {x.active} · 拦截 {x.blocked} · 失败或停止{' '}
                    {x.total - x.active - x.blocked - x.ready}
                  </small>
                </td>
                <td>
                  <button className="link" onClick={() => open(x.id)}>
                    查看联调组
                    <ArrowRight size={14} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function LoanPractice({ project, fail }: { project: string; fail: (s: string) => void }) {
  const [busy, wait] = useState(false)
  return (
    <button
      type="button"
      className="link"
      disabled={busy}
      onClick={async () => {
        wait(true)
        try {
          await exportFile(project, 'groupLab', {})
        } catch (e) {
          fail((e as Error).message)
        } finally {
          wait(false)
        }
      }}
    >
      <Download size={14} />
      下载贷款演练包
    </button>
  )
}

export default function ExtractGroups({
  test,
  compare,
  project,
  actor,
  book,
  date,
  current,
  close,
  result,
  refresh,
}: Props) {
  const { can } = useAccess()
  const [history, past] = useState(!can('batch') || book.ready < 2)
  const [q, find] = useState('')
  const [keys, choose] = useState<string[]>([])
  const [plan, preview] = useState<SharedPlan>()
  const [id, open] = useState('')
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [include, all] = useState(false)
  const [picked, only] = useState(false)
  const rows = book.scenes.filter(
    (r) =>
      (include || r.ready) &&
      (!picked || keys.includes(r.id)) &&
      [r.id, r.name, r.owner, r.target, r.label].join(' ').toLowerCase().includes(q.toLowerCase().trim()),
  )
  const matches = rows.filter((r) => r.ready && !keys.includes(r.id)).slice(0, 50 - keys.length)
  function select(ids: string[]) {
    choose(ids)
    fail('')
    if (!ids.length) only(false)
  }
  async function build() {
    wait(true)
    fail('')
    try {
      const input = { version: book.version, digest: book.digest, metaTag: book.metaTag, date, scenes: keys }
      preview(await extract<SharedPlan>(project, 'groupPlan', input))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  if (id)
    return (
      <Activity
        {...{ project, initial: id, result, close, refresh, actor, test, compare }}
        back={() => {
          open('')
          past(true)
        }}
      />
    )
  if (plan)
    return (
      <ExtractSource
        project={project}
        actor={actor}
        book={book}
        scene={plan}
        date={date}
        close={() => preview(undefined)}
        started={(key) => {
          preview(undefined)
          open(key)
          refresh()
        }}
      />
    )
  return (
    <Overlay
      title={history ? '历史联调组' : '批量联调'}
      size="results eg-box"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <span role="alert" className="eg-warn">
              {error}
            </span>
          )}
          {!busy && <LoanPractice {...{ project, fail }} />}
          <button className="secondary" disabled={busy} onClick={close}>
            关闭批量联调
          </button>
          {history ? (
            can('batch') && (
              <button className="primary" onClick={() => past(false)}>
                <Layers size={15} />
                新建联调组
              </button>
            )
          ) : (
            <button className="primary" disabled={busy || keys.length < 2} onClick={build}>
              {busy ? <Spinner /> : <ArrowRight size={15} />}合并来源 · {keys.length} 场
            </button>
          )}
        </>
      }
    >
      {history ? (
        <History project={project} open={open} />
      ) : (
        <div className="eg-review">
          <div className="eg-note">
            <FolderOpen size={19} />
            <div>
              <b>
                工作簿 V{book.version} · {date}
              </b>
              <p>
                可联调 {book.ready} / {book.scenes.length}{' '}
                场。同一系统的同一物理表共用一次文件及列绑定。不同日期、分区或文件请分组提交。每组 2 至 50
                场。
              </p>
              {!current && <small className="eg-warn">仅使用选定归档版本，请核对新版本和未保存编辑。</small>}
            </div>
            <button
              className="secondary eg-end"
              disabled={busy}
              onClick={() => {
                past(true)
                fail('')
              }}
            >
              <Clock3 size={15} />
              历史联调组
            </button>
          </div>
          <div className="eg-row">
            <input
              type="search"
              aria-label="筛选批量联调场景"
              value={q}
              disabled={busy}
              onChange={(e) => find(e.target.value)}
              placeholder="目标表、场景或负责人"
            />
            <label className="eg-ack">
              <input
                type="checkbox"
                disabled={busy}
                checked={include}
                onChange={(e) => all(e.target.checked)}
              />
              显示待整改
            </label>
            <label className="eg-ack">
              <input
                type="checkbox"
                disabled={busy || !keys.length}
                checked={picked}
                onChange={(e) => only(e.target.checked)}
              />
              仅看已选
            </label>
            <button
              className="link eg-end"
              disabled={busy || !matches.length}
              onClick={() => select([...keys, ...matches.map((r) => r.id)])}
            >
              <Check size={15} />
              选入筛选结果 · {matches.length} 场
            </button>
            <button className="link" disabled={busy || !keys.length} onClick={() => select([])}>
              清空选择
            </button>
          </div>
          <div className="eg-scroll eg-runs">
            <table>
              <thead>
                <tr>
                  <th>选择</th>
                  <th>目标表与场景</th>
                  <th>字段</th>
                  <th>负责人</th>
                  <th>筛选范围与提示</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className={keys.includes(r.id) ? 'eg-on' : ''}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={'选择场景 ' + r.id}
                        checked={keys.includes(r.id)}
                        disabled={!r.ready || busy || (!keys.includes(r.id) && keys.length >= 50)}
                        onChange={(e) =>
                          select(e.target.checked ? [...keys, r.id] : keys.filter((k) => k !== r.id))
                        }
                      />
                    </td>
                    <td>
                      <b>
                        {r.id} · {r.name}
                      </b>
                      <small>
                        {r.target} · {r.label}
                      </small>
                    </td>
                    <td>{r.total}</td>
                    <td>{r.owner || '—'}</td>
                    <td>
                      {r.filter || '全部主表记录'}
                      {!r.ready ? (
                        <small className="eg-warn">{r.reason}</small>
                      ) : (
                        r.warnings > 0 && <small>{r.warnings} 项提示</small>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!rows.length && <p className="eg-empty">没有符合筛选的场景。先处理全簿检查中的阻断项。</p>}
          </div>
          <small>
            已选 {keys.length} 场 · 当前列表 {rows.length} 场。更改搜索条件会保留其他已选项。
          </small>
        </div>
      )}
    </Overlay>
  )
}
