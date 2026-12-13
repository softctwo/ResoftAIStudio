import { useEffect, useState } from 'react'
import {
  ArrowRight,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FileSpreadsheet,
  ShieldCheck,
  ListFilter,
  RefreshCw,
  Search,
  UsersRound,
} from 'lucide-react'
import { useAccess } from './Access'
import { Spinner } from './common'
import { count } from './batch'
import { qa, type Governance, type Detail, type QualityProps } from './quality'
import { assignable, overdue, tone, unitName, type Board, type Group, type Proposal } from './govern'
import { DispatchDialog } from './GovernDispatch'
import { GovernTask } from './GovernTask'
import { GovernReview } from './GovernReview'
import { GovernExchange } from './GovernExchange'
import './govern.css'

type Props = Pick<QualityProps, 'project' | 'actor' | 'model' | 'visit'> & {
  run: Detail
  choose: (id: string) => void
  update: (summary: Governance | null) => void
}
type Dialog =
  | { kind: 'preview'; proposal: Proposal }
  | { kind: 'dispatch'; groups: Group[] }
  | { kind: 'task'; code: string }
  | { kind: 'review'; groups: Group[] }
  | { kind: 'exchange'; groups: Group[]; selected: boolean }

export function GovernBoard({ project, actor, run, visit, model, choose, update }: Props) {
  const [state, set] = useState<Board>()
  const [revision, reload] = useState(0)
  const [message, inform] = useState('')
  const [error, fail] = useState('')
  const [busy, pending] = useState(false)
  const [field, dimension] = useState('')
  const [modal, open] = useState<Dialog>()
  const access = useAccess()
  useEffect(() => {
    let cancelled = false
    qa<Board>(project, 'govList', { id: run.id })
      .then((r) => {
        if (cancelled) return
        dimension(r.board?.dimension ?? r.suggested)
        set(r)
        update(
          r.board
            ? { run: r.board.run, total: r.rows.length, pending: r.rows.length - (r.counts['已核验'] || 0) }
            : null,
        )
      })
      .catch((e) => {
        if (!cancelled) fail(e.message)
      })
    return () => {
      cancelled = true
    }
  }, [project, run.id, revision, update])
  const refresh = (msg = '') => {
    open(undefined)
    fail('')
    inform(msg)
    set(undefined)
    reload((v) => v + 1)
  }
  const preview = async () => {
    if (!state) return
    fail('')
    inform('')
    pending(true)
    try {
      open({
        kind: 'preview',
        proposal: await qa<Proposal>(project, 'govPreview', { id: state.latest, dimension: field }),
      })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      pending(false)
    }
  }
  if (!state)
    return error ? (
      <div className="qa-line">
        <span className="form-error">{error}</span>
        <button className="secondary" onClick={() => refresh()}>
          刷新整改清单
        </button>
      </div>
    ) : (
      <Spinner />
    )
  const isCurrent = run.id === state.latest
  const ready = isCurrent && state.board && !state.next
  const unstarted = !state.board
  const readonly = !access.can('issue')
  const empty = !run.issues && unstarted
  return (
    <div className="qa-stack gv">
      {message && (
        <span className="qa-line gv-success" role="status">
          <CheckCircle2 size={15} />
          {message}
        </span>
      )}
      <div className={'qa-bar ' + (!ready ? 'gv-start' : '')}>
        <div className="gv-title">
          <span className="gv-mark">
            <UsersRound size={19} />
          </span>
          <div>
            <b>
              {!isCurrent
                ? '请到最新一轮处理整改'
                : empty
                  ? '本轮没有待分派的异常'
                  : unstarted
                    ? '将规则问题分到责任单位'
                    : state.next
                      ? '有新的复测底稿'
                      : '整改清单'}
            </b>
            <p>
              {!isCurrent
                ? '同一份计划共用一张清单，历史轮次只保留当时的底稿。'
                : empty
                  ? '后续复测出现异常时，可按机构、责任部门或规则建立清单。'
                  : unstarted
                    ? '保留规则总单，按实际命中记录分组，逐组收集依据并追踪到原业务键。'
                    : state.next
                      ? '从第 ' + state.next + ' 轮开始按顺序核对，到第 ' + state.revision + ' 轮后恢复编辑。'
                      : '按' +
                        (field ? '「' + field + '」和' : '') +
                        '规则追踪 · 第 ' +
                        state.revision +
                        ' 轮 · ' +
                        count(state.counts.current || 0) +
                        ' 项异常，其中 ' +
                        count(state.counts.alerts || 0) +
                        ' 项阻断'}
            </p>
          </div>
        </div>
        <div className="qa-line gv-actions">
          {!isCurrent ? (
            <button className="secondary" onClick={() => choose(state.latest)}>
              前往第 {state.revision} 轮<ArrowRight size={15} />
            </button>
          ) : (
            !empty &&
            !!state.next &&
            (readonly ? (
              <small>需问题处理权限才能分组或同步</small>
            ) : (
              <>
                {unstarted && (
                  <select
                    aria-label="选择分组字段"
                    value={field}
                    disabled={busy}
                    onChange={(e) => {
                      dimension(e.target.value)
                      fail('')
                    }}
                  >
                    <option value="">仅按规则分派</option>
                    {state.allowed.map((k) => (
                      <option key={k} value={k}>
                        {k}
                      </option>
                    ))}
                  </select>
                )}
                <button className="primary" disabled={busy} onClick={preview}>
                  {busy ? <Spinner /> : <ListFilter size={15} />}
                  {unstarted ? '预览分组' : '核对第 ' + state.next + ' 轮'}
                </button>
              </>
            ))
          )}
          {isCurrent && (
            <button
              className="icon-btn"
              title="刷新整改清单"
              aria-label="刷新整改清单"
              disabled={busy}
              onClick={() => refresh()}
            >
              <RefreshCw size={15} />
            </button>
          )}
        </div>
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {isCurrent && !state.chain && !empty && (
        <div className="qa-warn">
          本测试序列业务键覆盖不全，暂不具备逐键核验条件。请先检查空键、重复、缺行与跳过项，必要时修正后以新计划重新测试。
        </div>
      )}
      {isCurrent && unstarted && !empty && !readonly && (
        <small>
          请选用机构号、部门或来源系统等低基数字段。空值将单列，编码保留前导零。请勿使用个人标识、合同号或明细编号。
        </small>
      )}
      {ready && <List state={state} visit={visit} open={open} />}
      {modal &&
        (modal.kind === 'review' ? (
          <GovernReview
            project={project}
            actor={actor}
            state={state}
            groups={modal.groups}
            close={() => open(undefined)}
            refresh={refresh}
          />
        ) : modal.kind === 'exchange' ? (
          <GovernExchange
            project={project}
            actor={actor}
            state={state}
            groups={modal.groups}
            selected={modal.selected}
            close={() => open(undefined)}
            refresh={refresh}
          />
        ) : modal.kind === 'task' ? (
          <GovernTask
            project={project}
            actor={actor}
            state={state}
            code={modal.code}
            model={model}
            visit={visit}
            assign={(g) => open({ kind: 'dispatch', groups: [g] })}
            close={() => open(undefined)}
            refresh={refresh}
          />
        ) : (
          <DispatchDialog
            project={project}
            actor={actor}
            state={state}
            proposal={modal.kind === 'preview' ? modal.proposal : undefined}
            groups={modal.kind === 'dispatch' ? modal.groups : []}
            close={() => open(undefined)}
            refresh={refresh}
          />
        ))}
    </div>
  )
}

const SIZE = 50
function List({
  state,
  visit,
  open,
}: {
  state: Board
  visit: (id: string) => void
  open: (dialog: Dialog) => void
}) {
  const [phase, filter] = useState('')
  const [query, search] = useState('')
  const [page, turn] = useState(0)
  const [selected, pick] = useState<string[]>([])
  const rights = useAccess()
  const can = rights.can('issue')
  const field = state.board!.dimension
  const term = query.trim().toLowerCase()
  const rows = state.rows.filter(
    (t) =>
      (!phase ||
        (phase === '已逾期'
          ? overdue(t, state.today)
          : phase === '已复发'
            ? t.reopened > 0
            : t.status === phase)) &&
      (!term ||
        [t.owner, t.field, t.rule, t.cause, unitName(field, t.unit)].some((k) =>
          k.toLowerCase().includes(term),
        )),
  )
  const options = rows.filter(assignable)
  const review = rows.filter((g) => g.status === '待复测')
  const active = new Set(selected)
  const chosen = options.filter((t) => active.has(t.code))
  const reset = () => {
    turn(0)
    pick([])
  }
  const phases = ['', ...state.phases, '已逾期', '已复发']
  const numbers = [
    state.rows.length,
    ...state.phases.map((v) => state.counts[v]),
    state.counts.overdue,
    state.rows.filter((t) => t.reopened).length,
  ]
  return (
    <>
      <div className="gv-switch">
        {phases.map((k, i) => (
          <button
            key={k}
            className={phase === k ? 'active' : ''}
            aria-pressed={phase === k}
            onClick={() => {
              filter(k)
              reset()
            }}
          >
            {k || '全部分组'}
            <b>{count(numbers[i] || 0)}</b>
          </button>
        ))}
      </div>
      <div className="qa-bar">
        <label className="gv-search">
          <Search size={15} />
          <input
            aria-label="筛选整改清单"
            placeholder="机构、规则、字段、责任人或原因"
            value={query}
            onChange={(e) => {
              search(e.target.value)
              reset()
            }}
          />
        </label>
        <div className="qa-line">
          <button
            className="secondary"
            onClick={() =>
              open({
                kind: 'exchange',
                groups: (chosen.length ? chosen : rows).filter((t) => t.status === '整改中'),
                selected: !!chosen.length,
              })
            }
          >
            <FileSpreadsheet size={14} />
            Excel 协作
          </button>
          {can && (
            <>
              {rights.can('accept') && review.length > 0 && (
                <button className="primary" onClick={() => open({ kind: 'review', groups: review })}>
                  <ShieldCheck size={15} />
                  批量核验 {review.length} 组
                </button>
              )}
              {!!options.length && <small>选中 {chosen.length} 组</small>}
              <button
                className="secondary"
                disabled={!chosen.length}
                onClick={() => open({ kind: 'dispatch', groups: chosen })}
              >
                <UsersRound size={14} />
                批量分派
              </button>
            </>
          )}
        </div>
      </div>
      {!rows.length ? (
        <p>没有符合条件的整改项。</p>
      ) : (
        <div className="qa-scroll gv-grid">
          <table>
            <thead>
              <tr>
                {can && (
                  <th>
                    <input
                      type="checkbox"
                      aria-label="选择筛选范围内全部可分派项"
                      checked={!!options.length && chosen.length === options.length}
                      disabled={!options.length}
                      onChange={(e) => pick(e.target.checked ? options.map((t) => t.code) : [])}
                    />
                  </th>
                )}
                <th>{field || '责任范围'}</th>
                <th>规则与字段</th>
                <th>分派时 → 本轮</th>
                <th>责任人</th>
                <th>计划完成日</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(page * SIZE, (page + 1) * SIZE).map((t) => (
                <tr key={t.code} className={active.has(t.code) ? 'qa-target' : ''}>
                  {can && (
                    <td>
                      <input
                        type="checkbox"
                        aria-label={'选择 ' + unitName(field, t.unit) + ' ' + t.rule}
                        disabled={!assignable(t)}
                        checked={active.has(t.code)}
                        onChange={(e) =>
                          pick(
                            e.target.checked ? [...selected, t.code] : selected.filter((k) => k !== t.code),
                          )
                        }
                      />
                    </td>
                  )}
                  <td className="gv-unit">
                    <b>{unitName(field, t.unit)}</b>
                    {!!t.reopened && <small>复发 {t.reopened} 次</small>}
                  </td>
                  <td>
                    <button className="link" title="打开规则总单" onClick={() => visit(t.ticket)}>
                      {t.rule}
                    </button>{' '}
                    {t.field}
                    <small>{t.level}</small>
                  </td>
                  <td>
                    <span className="gv-delta">
                      {count(t.initial)}
                      <ArrowRight size={13} />
                      <b className={t.current ? 'gv-alert' : 'gv-success'}>{count(t.current)}</b>
                    </span>
                    {!!t.unknown && <small>未对齐 {t.unknown}</small>}
                  </td>
                  <td>{t.owner || '—'}</td>
                  <td className={overdue(t, state.today) ? 'gv-alert' : ''}>
                    {t.due || '—'}
                    {overdue(t, state.today) && <small>逾期</small>}
                  </td>
                  <td>
                    <span className={tone(t)}>{t.status}</span>
                    <small>{t.cause}</small>
                  </td>
                  <td>
                    <button className="link" onClick={() => open({ kind: 'task', code: t.code })}>
                      {t.status === '整改中' && can
                        ? '填写反馈'
                        : t.status === '待复测' && rights.can('accept')
                          ? '查看复测'
                          : '查看详情'}
                    </button>
                    {can && assignable(t) && (
                      <button className="link" onClick={() => open({ kind: 'dispatch', groups: [t] })}>
                        {t.owner ? '改派' : '分派'}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="qa-bar">
        <small>
          共 {count(rows.length)} 组 · 点击规则编号查看总单。勾选表头将选中筛选范围内所有可分派项。
        </small>
        {rows.length > SIZE && (
          <div className="qa-line">
            <button aria-label="上一页" disabled={!page} onClick={() => turn(page - 1)}>
              <ChevronLeft size={15} />
            </button>
            {page + 1} / {Math.ceil(rows.length / SIZE)}
            <button
              aria-label="下一页"
              disabled={(page + 1) * SIZE >= rows.length}
              onClick={() => turn(page + 1)}
            >
              <ChevronRight size={15} />
            </button>
          </div>
        )}
      </div>
    </>
  )
}
