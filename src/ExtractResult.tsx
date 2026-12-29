import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Download,
  FileWarning,
  History,
  LockKeyhole,
  RotateCcw,
  Search,
  Square,
  TriangleAlert,
} from 'lucide-react'
import { api, formatTime, type Ticket } from './domain'
import { CompositionProof, Coverage } from './CompositionProof'
import { useAccess } from './Access'
import { CLOSE_TEAM, standaloneCloseBlocked } from './issueClose'
import { pairsLabel } from './MappingJoin'
import { count } from './batch'
import { Overlay, Spinner } from './common'
import {
  activeRun,
  extract,
  exportFile,
  status,
  type DeskProps,
  type Group,
  type RunDetail,
  type RunHead,
} from './extract'

type RecordRow = {
  n: number
  line: number
  refs: number[]
  values: string[]
  origin: string
  field: string
  reason: string
  actual: string
}
type Evidence = { items: RecordRow[]; total: number; page: number; size: number }
export function RunHistory({ project, pick }: { project: string; pick: (id: string) => void }) {
  const [items, load] = useState<RunHead[]>()
  const [q, search] = useState('')
  const [error, fail] = useState('')
  useEffect(() => {
    let active = true,
      timer = 0
    async function update() {
      try {
        const results = await extract<RunHead[]>(project, 'runs')
        if (active) {
          load(results)
          if (results.some(activeRun)) timer = window.setTimeout(update, 1500)
        }
      } catch (e) {
        if (active) fail((e as Error).message)
      }
    }
    void update()
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [project])
  const rows = items?.filter((r) =>
    [r.id, r.family, r.name, r.target, r.actor, r.date, r.scene, r.group?.id, r.group?.note, 'V' + r.version]
      .join(' ')
      .toLowerCase()
      .includes(q.trim().toLowerCase()),
  )
  return (
    <div className="ex-history">
      <div className="ex-tools">
        <label>
          <Search size={15} />
          <input
            value={q}
            maxLength={140}
            onChange={(e) => search(e.target.value)}
            placeholder="输入目标表、场景、版本或经办人"
          />
        </label>
        <small>显示最近 150 次联调，全部记录可从任务中心回查</small>
      </div>
      {error && <div className="bw-error">{error}</div>}
      {!items && !error ? (
        <Spinner />
      ) : !rows?.length ? (
        <div className="ex-empty">
          <History size={27} />
          当前没有匹配的联调记录
        </div>
      ) : (
        <div className="ex-grid">
          <table>
            <thead>
              <tr>
                <th>目标表 / 场景</th>
                <th>工作簿</th>
                <th>报送日</th>
                <th>执行状态</th>
                <th>投影行数</th>
                <th>异常项</th>
                <th>经办人 / 时间</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} onClick={() => pick(r.id)}>
                  <td>
                    <button className="link">{r.target}</button>
                    <small>
                      {r.demo ? '合成演练 · ' : ''}
                      {r.scene} · {r.name}
                      {r.group &&
                        ' · 组 ' +
                          r.group.id.slice(0, 8).toUpperCase() +
                          ' ' +
                          r.group.index +
                          '/' +
                          r.group.count}
                    </small>
                  </td>
                  <td>
                    V{r.version}
                    <small>
                      {r.family.slice(0, 8).toUpperCase()} · 第 {r.round} 轮
                    </small>
                  </td>
                  <td>{r.date}</td>
                  <td>
                    <span className={'ex-pill ' + r.state}>{status(r.state, r.demo)}</span>
                  </td>
                  <td>{count(r.rows)}</td>
                  <td>{count(r.issues)}</td>
                  <td>
                    {r.actor}
                    <small>{formatTime(r.created)}</small>
                  </td>
                  <td>
                    <ChevronRight size={15} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
type Gap =
  | { index: number; kind: 'missingKey' | 'noMatch'; title: string }
  | { index: number; kind: 'empty' | 'unknown' | 'unmatched'; title: string; applied: true }
function Rows({
  gap,
  project,
  run,
  issues,
  group,
  reset,
}: {
  project: string
  run: RunDetail
  issues: boolean
  gap?: Gap
  group?: Group
  reset: () => void
}) {
  const [result, set] = useState<Evidence>()
  const [error, fail] = useState('')
  const [page, go] = useState(1)
  const [q, search] = useState('')
  const [busy, wait] = useState(false)
  useEffect(() => {
    let current = true
    wait(true)
    const timer = window.setTimeout(
      () => {
        extract<Evidence>(project, 'records', {
          id: run.id,
          issues,
          page,
          q,
          ...(gap
            ? 'applied' in gap
              ? { appliedIndex: gap.index, appliedKind: gap.kind }
              : { gapSource: gap.index, gapType: gap.kind }
            : {}),
          field: group?.field,
          reason: group?.reason,
          origin: group?.origin,
        })
          .then((r) => {
            if (current) {
              set(r)
              fail('')
            }
          })
          .catch((e) => {
            if (current) fail(e.message)
          })
          .finally(() => {
            if (current) wait(false)
          })
      },
      q ? 220 : 0,
    )
    return () => {
      current = false
      window.clearTimeout(timer)
    }
  }, [project, run.id, issues, page, q, group, gap])
  const pages = result ? Math.max(1, Math.ceil(result.total / result.size)) : 1
  return (
    <>
      <div className="ex-tools">
        <label>
          <Search size={15} />
          <input
            value={q}
            onChange={(e) => {
              search(e.target.value)
              go(1)
            }}
            maxLength={128}
            placeholder={issues ? '按源行或异常值搜索' : '按源行或组合键搜索'}
          />
        </label>
        {(group || gap) && (
          <button className="link" onClick={reset}>
            清除筛选 · {group?.field || gap?.title}
          </button>
        )}
        {busy && <Spinner />}
        {result && (
          <div className="ex-pager">
            <small>共 {count(result.total)} 项</small>
            <button title="上一页" disabled={busy || page <= 1} onClick={() => go(page - 1)}>
              <ChevronLeft size={15} />
            </button>
            {page} / {pages}
            <button title="下一页" disabled={busy || page >= pages} onClick={() => go(page + 1)}>
              <ChevronRight size={15} />
            </button>
          </div>
        )}
      </div>
      {error && (
        <div role="alert" className="bw-error">
          {error}
        </div>
      )}
      <div className="ex-grid ex-evidence" aria-busy={busy}>
        <table>
          <thead>
            <tr>
              {(issues
                ? ['源表', '源行', '字段', '拦截原因', '异常值', '投影序号']
                : [
                    '投影序号',
                    ...run.summary.sources.map(
                      (t) => t.table + (t.role === '明细' ? ' · 组首行' : ' · 源行'),
                    ),
                    ...run.summary.headers,
                  ]
              ).map((h, i) => (
                <th key={i}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {result?.items.map((r, i) => (
              <tr key={i}>
                {issues ? (
                  <>
                    <td>{r.origin}</td>
                    <td>{r.line || '—'}</td>
                    <td>{r.field}</td>
                    <td>{r.reason}</td>
                    <td title={r.actual}>{r.actual || '∅'}</td>
                    <td>{r.n || '—'}</td>
                  </>
                ) : (
                  <>
                    <td>
                      {count(r.n)}{' '}
                      {run.state === 'ready' && run.config.combined && (
                        <CompositionProof project={project} run={run.id} record={r.n} />
                      )}
                    </td>
                    {r.refs.map((v, k) => (
                      <td key={k}>{v ?? '—'}</td>
                    ))}
                    {r.values.map((v, k) => (
                      <td key={'v' + k} title={v}>
                        {v || '∅'}
                      </td>
                    ))}
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        {result && !result.items.length && <div className="ex-empty">没有符合条件的记录</div>}
      </div>
      <small className="ex-note">
        {issues ? '异常值最多展示 2048 字。' : '单元格预览最多显示 240 字。'}∅
        表示空值，源行对应原始文件，含表头。
      </small>
    </>
  )
}
function Trace({ run }: { run: RunDetail }) {
  const { config: c } = run
  return (
    <div className="ex-trace">
      <div>
        <strong>
          {c.workbook} · V{run.version}
        </strong>
        <small>工作簿 SHA-256　{c.digest}</small>
        <small>执行证据 SHA-256　{run.sha || '未生成'}</small>
        {c.metadata?.map((v) => (
          <small key={v.id}>
            客户字典 · {v.system} V{v.version}　{v.digest}
          </small>
        ))}
        {!!c.warningCount && <small>工作簿有 {c.warningCount} 条检查提示，见全簿检查对应版本。</small>}
        {run.output && <small>输出材料 SHA-256　{run.output.sha}</small>}
      </div>
      {c.bindings.map((b, i) => (
        <div key={b.key}>
          <b>
            {run.summary.sources?.[i]?.table || b.key}　←　{b.name}
          </b>
          <small>
            {b.source.sheet || '文本表格'} · 表头第 {b.source.header} 行　·　读取{' '}
            {count(run.summary.sources?.[i]?.rows)} 行　·　参与投影 {count(run.summary.sources?.[i]?.matched)}{' '}
            次
            {run.summary.sources?.[i]?.stage === 'reuse'
              ? ' · 复用组内只读数据'
              : run.summary.sources?.[i]?.stage === 'first'
                ? ' · 首次装载组内数据'
                : ''}
          </small>
          <small>SHA-256　{b.sha}</small>
          <details>
            <summary>字段对应 · {Object.keys(b.columns).length}</summary>
            <p>
              {Object.entries(b.columns).map(([col, v]) => (
                <span key={col}>
                  {col} ← {v}
                </span>
              ))}
            </p>
          </details>
        </div>
      ))}
      <pre>{c.sql}</pre>
    </div>
  )
}
type Props = Pick<
  DeskProps,
  'test' | 'compare' | 'edit' | 'refresh' | 'message' | 'actor' | 'caseRefresh'
> & {
  pick: (id: string) => void
} & { project: string; id: string; back: () => void; rerun: (r: RunDetail) => void }
export function ExtractResult({
  id,
  project,
  actor,
  caseRefresh,
  pick,
  back,
  rerun,
  compare,
  test,
  edit,
  refresh,
  message,
}: Props) {
  const access = useAccess()
  const [run, set] = useState<RunDetail>()
  const [view, show] = useState('')
  const [group, filter] = useState<Group>()
  const [gap, focusGap] = useState<Gap>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [revision, reload] = useState(0)
  const [closing, confirmClose] = useState(false)
  const [note, write] = useState('')
  const [who, name] = useState(actor)
  const [confirm, approve] = useState(false)
  const [closeError, refuse] = useState('')
  const [download, ask] = useState('')
  const [accepted, ack] = useState(false)
  useEffect(() => {
    let live = true,
      timer = 0
    async function load() {
      try {
        const info = await extract<RunDetail>(project, 'detail', { id })
        if (!live) return
        set(info)
        fail('')
        if (activeRun(info)) timer = window.setTimeout(load, 900)
        else {
          show((prev) => prev || (info.issues ? '异常分组' : info.output ? '投影明细' : '执行依据'))
          void refresh().catch(() => message('任务已完成，请刷新项目概要'))
        }
      } catch (e) {
        if (live) fail((e as Error).message)
      }
    }
    void load()
    return () => {
      live = false
      window.clearTimeout(timer)
    }
  }, [project, id, caseRefresh, revision])
  async function closeCases() {
    if (!run) return
    wait(true)
    refuse('')
    try {
      const versions = Object.fromEntries(run.tickets.map((t) => [t.id, t.version]))
      const res = await extract<{ changed: number }>(project, 'close', {
        id,
        versions,
        actor: who,
        note,
        confirmed: confirm,
      })
      message('已按复测结果关闭 ' + res.changed + ' 项问题')
      confirmClose(false)
      reload((v) => v + 1)
      show('复测变化')
    } catch (e) {
      refuse((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function stop() {
    wait(true)
    try {
      await extract(project, 'stop', { id })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function openTicket(key: string) {
    try {
      edit(await api<Ticket>('case-detail', { project, id: key }))
    } catch (e) {
      fail((e as Error).message)
    }
  }
  async function save() {
    wait(true)
    try {
      await exportFile(project, 'download', { id, artifact: download, confirmed: accepted })
      ask('')
      ack(false)
    } catch (e) {
      message((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const done = run && ['blocked', 'ready'].includes(run.state)
  const changes = run?.summary.comparison
  const latest = run?.id === run?.latest
  const awaiting = run?.tickets.filter((t) => t.status === '待复测').length || 0
  const closable = latest && access.can('issue') && run?.state === 'ready' && changes?.covered && awaiting > 0
  const applied = run?.summary.substitutions || []
  const totals = applied.reduce((n, a) => n + a.empty + a.unknown + a.unmatched, 0)
  const links = (run?.rows && run.summary.sources?.slice(1).filter((s) => s.join)) || []
  const gaps = links.reduce((total, s) => total + (s.missingKey || 0) + (s.noMatch || 0), 0)
  const options = run
    ? [
        ...(changes ? ['复测变化'] : []),
        ...(run.issues ? ['异常分组', '原始异常'] : []),
        ...(run.rows ? ['投影明细'] : []),
        ...(run.config.combined && run.summary.sources?.some((s) => s.system) ? ['分路核对'] : []),
        ...(links.length ? ['关联覆盖'] : []),
        ...(applied.length ? ['默认与备用'] : []),
        '执行依据',
      ]
    : []
  return (
    <div className="ex-result">
      <div className="ex-back">
        <button className="link" onClick={back}>
          <ArrowLeft size={14} />
          联调记录
        </button>
        <small>
          {run && 'V' + run.version + ' · ' + run.date + ' · ' + run.actor + ' · ' + formatTime(run.created)}
        </small>
      </div>
      {error && <div className="bw-error">{error}</div>}
      {!run && !error && <Spinner />}
      {run && (
        <>
          <div className="ex-run-head">
            <div>
              <h3>
                {run.demo && '演练 · '}
                {run.target} <span className={'ex-pill ' + run.state}>{status(run.state, run.demo)}</span>
              </h3>
              <small>
                {run.scene} · {run.name}　{run.family.slice(0, 8).toUpperCase()} · 第 {run.round} 轮
                {run.group && (
                  <span title={run.group.note}>
                    　联调组 {run.group.id.slice(0, 8).toUpperCase()} · {run.group.index}/{run.group.count}
                  </span>
                )}
              </small>
            </div>
            <div className="rp-buttons">
              {activeRun(run) ? (
                access.can('batch') && (
                  <button className="secondary" disabled={busy || run.state === 'stopping'} onClick={stop}>
                    <Square size={14} />
                    停止
                  </button>
                )
              ) : (
                <>
                  {!latest && run.latest && (
                    <button className="link" onClick={() => pick(run.latest)}>
                      查看最新轮次
                      <ArrowUpRight size={14} />
                    </button>
                  )}
                  {access.can('batch') && (latest || !done) && (
                    <button className="secondary" onClick={() => rerun(run)}>
                      <RotateCcw size={14} />
                      {done ? '换源复测' : '重新联调'}
                    </button>
                  )}
                  {done && access.can('internal') && (
                    <button className="secondary" onClick={() => ask(run.issues ? 'issues' : 'output')}>
                      <Download size={14} />
                      {run.issues ? '导出异常' : '导出输出表'}
                    </button>
                  )}
                  {access.can('batch') && run.output && (
                    <button className="secondary" onClick={() => test(run.output!)}>
                      单表测试
                    </button>
                  )}
                  {access.can('batch') && run.output && (
                    <button
                      className="primary"
                      onClick={() =>
                        compare({
                          left: run.output!,
                          right: run.history || undefined,
                          date: run.date,
                          extractId: id,
                          name: ('联调 · ' + run.target + ' · ' + run.date).slice(0, 90),
                        })
                      }
                    >
                      发起交付核对
                      <ArrowRight size={15} />
                    </button>
                  )}
                </>
              )}
            </div>
          </div>
          {activeRun(run) ? (
            <div className="ex-empty">
              <Spinner />
              {run.step}　{count(run.processed)}
              <small>由服务端沙箱执行，可在联调记录中继续查看。</small>
            </div>
          ) : (
            <>
              {done ? (
                <div className={'ex-verdict ' + run.state}>
                  {run.issues ? <FileWarning size={18} /> : <CheckCircle2 size={18} />}
                  <span>
                    主表 {count(run.summary.sources[0].rows)} 行　·　过滤 {count(run.summary.excluded)}{' '}
                    行　·　投影 {count(run.rows)} 行
                  </span>
                  <strong>
                    {run.issues
                      ? count(run.issues) + ' 项异常，已拦截输出'
                      : run.demo
                        ? '合成夹具通过，只证明规则形状，不能当作项目材料已核对'
                        : '项目材料通过，已归档到项目材料'}
                  </strong>
                </div>
              ) : (
                <div className="bw-error">
                  <TriangleAlert size={15} />
                  {run.step}
                </div>
              )}
              {run.reviewNote && (
                <div className="ex-warn">
                  <TriangleAlert size={15} />
                  {run.reviewNote}。本次联调结果标记为未独立复核，不能当作口径已验收。
                </div>
              )}
              {changes && (
                <div className="ex-regression">
                  <button className="link" onClick={() => pick(run.parent)}>
                    上一轮
                    <ArrowUpRight size={14} />
                  </button>
                  <span>
                    异常 {count(changes.previous)} → {count(run.issues)}　·　新增 {count(changes.added)}{' '}
                    个主键　·　减少 {count(changes.removed)} 个
                  </span>
                  {!changes.covered && <b>覆盖有缺口，需逐项复核</b>}
                  {closable && standaloneCloseBlocked(access.team, project) && <b>{CLOSE_TEAM}</b>}
                  {closable && !standaloneCloseBlocked(access.team, project) && (
                    <button
                      className="link"
                      disabled={busy}
                      onClick={() => {
                        confirmClose(true)
                        approve(false)
                        write('')
                        refuse('')
                      }}
                    >
                      确认复测 · {awaiting} 项
                    </button>
                  )}
                </div>
              )}
              <div className="ex-view">
                {options.map((v) => (
                  <button
                    key={v}
                    aria-pressed={view === v}
                    onClick={() => {
                      show(v)
                      focusGap(undefined)
                      filter(undefined)
                    }}
                  >
                    {v}
                    {v === '默认与备用' && totals > 0 && <b className="mj-gap-count">{count(totals)} 次</b>}
                    {v === '关联覆盖' && gaps > 0 && <b className="mj-gap-count">{count(gaps)} 未命中</b>}
                  </button>
                ))}
              </div>
              {view === '默认与备用' ? (
                <div className="ex-grid mj-coverage">
                  <small className="ex-note">
                    按实际取值的单元格统计。关联缺失单列，不重复计入源值为空。点击次数可逐笔核对是否符合业务依据。
                  </small>
                  <table>
                    <thead>
                      <tr>
                        {[
                          '目标 / 来源',
                          '取值方式',
                          '默认值或备用字段',
                          '源值为空',
                          '字典未知码',
                          '关联缺失',
                        ].map((t) => (
                          <th key={t}>{t}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {applied.map((item) => (
                        <tr key={item.index}>
                          <td>
                            <b>{item.target}</b>
                            <small>
                              {item.source} · 第 {item.row} 行
                            </small>
                          </td>
                          <td>{item.mode}</td>
                          <td>{item.value}</td>
                          {(['empty', 'unknown', 'unmatched'] as const).map((kind, i) => {
                            const title = item.target + ' ' + ['源值为空', '字典未知码', '关联缺失'][i]
                            return (
                              <td key={kind}>
                                {item[kind] ? (
                                  <button
                                    type="button"
                                    className="link"
                                    aria-label={title}
                                    onClick={() => {
                                      filter(undefined)
                                      focusGap({ applied: true, index: item.index, kind, title })
                                      show('投影明细')
                                    }}
                                  >
                                    {count(item[kind])}
                                    <ChevronRight size={14} />
                                  </button>
                                ) : (
                                  '0'
                                )}
                              </td>
                            )
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : view === '关联覆盖' ? (
                <div className="ex-grid mj-coverage">
                  <small className="ex-note">
                    按过滤后主表的 {count(run.rows)}{' '}
                    行分别计算。空键与有键未命中可点开查看。可空字段未命中不自动判定为数据错误。
                  </small>
                  <table>
                    <thead>
                      <tr>
                        {['关联表 / 条件', '读取行数', '命中主表行', '命中率', '主表缺键', '有键未命中'].map(
                          (t) => (
                            <th key={t}>{t}</th>
                          ),
                        )}
                      </tr>
                    </thead>
                    <tbody>
                      {links.map((s, i) => (
                        <tr key={s.table}>
                          <td>
                            <b>{s.table}</b>
                            <small>{pairsLabel(s.join || [])}</small>
                          </td>
                          <td>{count(s.rows)}</td>
                          <td>{count(s.matched)}</td>
                          <td>
                            {s.matched === run.rows
                              ? '100%'
                              : (s.matched * 100) / run.rows > 99.99
                                ? '>99.99%'
                                : ((s.matched * 100) / run.rows).toFixed(2) + '%'}
                          </td>
                          {(['missingKey', 'noMatch'] as const).map((kind) => (
                            <td key={kind}>
                              {s[kind] ? (
                                <button
                                  type="button"
                                  className="link"
                                  aria-label={s.table + (kind === 'missingKey' ? ' 主表缺键' : ' 有键未命中')}
                                  onClick={() => {
                                    filter(undefined)
                                    focusGap({
                                      index: i + 1,
                                      kind,
                                      title: s.table + (kind === 'missingKey' ? ' 主表缺键' : ' 有键未命中'),
                                    })
                                    show('投影明细')
                                  }}
                                >
                                  {count(s[kind])}
                                  <ChevronRight size={14} />
                                </button>
                              ) : (
                                '0'
                              )}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : view === '复测变化' && changes ? (
                <div className="ex-grid">
                  <small className="ex-note">
                    上轮投影 {count(changes.priorRows)} 行，本轮 {count(run.rows)}{' '}
                    行。按主键去重后计算增减，空主键上轮 {changes.priorMissing} 行，本轮 {changes.missing}{' '}
                    行。台账状态为当前进展。
                  </small>
                  <table>
                    <thead>
                      <tr>
                        <th>源表 / 字段</th>
                        <th>检查项</th>
                        <th>上轮异常</th>
                        <th>本轮异常</th>
                        <th>责任人</th>
                        <th>台账状态</th>
                      </tr>
                    </thead>
                    <tbody>
                      {run.tickets.map((t) => (
                        <tr key={t.id} onClick={() => void openTicket(t.id)}>
                          <td>
                            {t.origin}
                            <small>{t.field}</small>
                          </td>
                          <td title={t.reason}>{t.reason}</td>
                          <td>{count(t.prior)}</td>
                          <td>{count(t.count)}</td>
                          <td>{t.owner}</td>
                          <td>
                            <button className="link">
                              {t.status}
                              <ArrowUpRight size={13} />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {!run.tickets.length && <div className="ex-empty">此轮及前序联调没有检出异常</div>}
                </div>
              ) : view === '分路核对' ? (
                <Coverage run={run} />
              ) : view === '执行依据' ? (
                <Trace run={run} />
              ) : view === '异常分组' ? (
                <div className="ex-grid">
                  <table>
                    <thead>
                      <tr>
                        <th>检查项</th>
                        <th>源表 / 字段</th>
                        <th>首个源行</th>
                        <th>异常项</th>
                        <th>问题台账</th>
                      </tr>
                    </thead>
                    <tbody>
                      {run.summary.groups.map((g, i) => (
                        <tr
                          key={i}
                          onClick={() => {
                            filter(g)
                            show('原始异常')
                          }}
                        >
                          <td>
                            <button className="link">
                              {g.reason}
                              <ChevronRight size={14} />
                            </button>
                          </td>
                          <td>
                            {g.origin}
                            <small>{g.field}</small>
                          </td>
                          <td>{g.line || '—'}</td>
                          <td>{count(g.count)}</td>
                          <td>
                            {run.tickets[i] && (
                              <button
                                className="link"
                                onClick={(e) => {
                                  e.stopPropagation()
                                  void openTicket(run.tickets[i].id)
                                }}
                              >
                                {run.tickets[i].status}
                                <ArrowUpRight size={14} />
                              </button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                done &&
                view && (
                  <Rows
                    project={project}
                    run={run}
                    key={view + JSON.stringify(group || gap)}
                    gap={gap}
                    issues={view === '原始异常'}
                    group={group}
                    reset={() => {
                      filter(undefined)
                      focusGap(undefined)
                    }}
                  />
                )
              )}
            </>
          )}
          {closing && (
            <Overlay
              title="确认源表联调复测"
              size="wide"
              onClose={() => {
                if (!busy) confirmClose(false)
              }}
              footer={
                <>
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => {
                      confirmClose(false)
                      reload((v) => v + 1)
                    }}
                  >
                    取消
                  </button>
                  <button
                    className="primary"
                    disabled={!confirm || busy || !who.trim() || !note.trim()}
                    onClick={closeCases}
                  >
                    确认关闭 {awaiting} 项
                  </button>
                </>
              }
            >
              <div className="bw bc-form">
                <div className="bw-note">
                  第 {run.round}{' '}
                  轮已通过，历史主键均有覆盖。仍须人工确认修复是否符合业务口径。记录会保留原始异常和本轮任务号。
                </div>
                {run.tickets
                  .filter((t) => t.status === '待复测')
                  .map((t) => (
                    <div key={t.id}>
                      <b>{t.title}</b>
                      <small>
                        {t.owner} · {t.status}
                      </small>
                    </div>
                  ))}
                <label>
                  复核人
                  <input
                    value={who}
                    maxLength={40}
                    disabled={access.team || busy}
                    onChange={(e) => name(e.target.value)}
                  />
                </label>
                <label>
                  修复依据和复核结论
                  <textarea rows={3} maxLength={1000} value={note} onChange={(e) => write(e.target.value)} />
                </label>
                <label className="bw-check">
                  <input type="checkbox" checked={confirm} onChange={(e) => approve(e.target.checked)} />
                  已核实取数范围、主键和以上每组异常的修复情况
                </label>
                {closeError && (
                  <div className="bw-error" role="alert">
                    {closeError}
                  </div>
                )}
              </div>
            </Overlay>
          )}
          {download && (
            <Overlay
              title={download === 'issues' ? '导出异常清单' : '导出输出表'}
              onClose={() => {
                if (!busy) {
                  ask('')
                  ack(false)
                }
              }}
              footer={
                <>
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => {
                      ask('')
                      ack(false)
                    }}
                  >
                    取消
                  </button>
                  <button className="primary" disabled={!accepted || busy} onClick={save}>
                    {busy ? <Spinner /> : <Download size={14} />}下载 CSV
                  </button>
                </>
              }
            >
              <div className="bw bc-form">
                <div className="bw-note">
                  <LockKeyhole size={15} />
                  文件包含项目明细。疑似公式前会添加单引号，请使用文本方式导入。工作台内核对保留原始值。
                </div>
                <label className="bw-check">
                  <input type="checkbox" checked={accepted} onChange={(e) => ack(e.target.checked)} />
                  已获准导出并按项目要求保管
                </label>
              </div>
            </Overlay>
          )}
        </>
      )}
    </div>
  )
}
