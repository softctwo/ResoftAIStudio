import { useEffect, useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronRight,
  CircleAlert,
  ClipboardCheck,
  Copy,
  Download,
  FileSpreadsheet,
  FlaskConical,
  Focus,
  ListChecks,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Square,
  Table2,
} from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { formatTime } from './domain'
import { count } from './batch'
import { qa, working, checks, downloadQa, type Run, type Detail, type QualityProps } from './quality'
import { QualityWizard, type Start } from './QualityWizard'
import { EvidenceRows } from './QualityRows'
import './quality.css'

function Confirm({
  project,
  actor,
  run,
  mode,
  close,
  done,
}: {
  project: string
  actor: string
  run: Detail
  mode: string
  close: () => void
  done: (msg: string) => void
}) {
  const [person, name] = useState(actor)
  const [note, fill] = useState('')
  const [yes, agree] = useState(false)
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const access = useAccess()
  const review = mode === 'close',
    cancel = mode === 'stop'
  const todo = run.tickets.filter((v) => v.status === '待复测')
  async function submit() {
    wait(true)
    fail('')
    try {
      if (review) {
        const result = await qa<{ changed: number }>(project, 'close', {
          id: run.id,
          actor: person,
          note,
          confirmed: yes,
          versions: Object.fromEntries(run.tickets.map((v) => [v.id, v.version])),
        })
        done('已确认关闭 ' + result.changed + ' 张问题单')
      } else if (cancel) {
        await qa(project, 'stop', { id: run.id })
        done('停止请求已提交')
      } else {
        await downloadQa(project, 'download', run.id)
        close()
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={review ? '确认复测结论' : cancel ? '停止当前测试' : '导出项目内部底稿'}
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={busy || (!cancel && !yes) || (review && (!person.trim() || !note.trim()))}
            onClick={submit}
          >
            {busy ? (
              <Spinner />
            ) : review ? (
              <Check size={15} />
            ) : cancel ? (
              <Square size={13} />
            ) : (
              <Download size={15} />
            )}
            {review ? '确认关闭 ' + todo.length + ' 单' : cancel ? '停止测试' : '下载 ZIP'}
          </button>
        </>
      }
    >
      <div className="qa qa-stack">
        <b>
          {run.name} · 第 {run.revision} 轮
        </b>
        {cancel ? (
          <p>此次执行将停止，保留测试记录和材料，不产生部分结论。</p>
        ) : review ? (
          <>
            <div className="qa-note">
              业务键逐笔覆盖，当前未检出异常。以下待复测问题将一并关闭，保留首次证据和历次处理记录。
            </div>
            <div className="qa-close-list">
              {todo.map((t) => (
                <div key={t.id}>
                  {t.title}　·　{t.owner}
                </div>
              ))}
            </div>
            <label>
              复核人
              <input
                disabled={access.team}
                value={person}
                maxLength={40}
                onChange={(e) => name(e.target.value)}
              />
            </label>
            <label>
              复测结论
              <textarea
                value={note}
                rows={3}
                placeholder="记录修复措施、核对范围和验证依据"
                maxLength={1000}
                onChange={(e) => fill(e.target.value)}
              />
            </label>
          </>
        ) : (
          <div className="qa-warn">
            内含检查规则、执行结果、关联问题、逐行异常及复测记录。业务键和触发值可能包含客户信息，仅限获准的项目成员使用。
          </div>
        )}
        {!cancel && (
          <label className="qa-consent">
            <input type="checkbox" checked={yes} onChange={(e) => agree(e.target.checked)} />
            {review ? '已核实业务范围、异常清单及修复依据' : '已获准导出并妥善保管本项目内部底稿'}
          </label>
        )}
        {error && <div className="form-error">{error}</div>}
      </div>
    </Overlay>
  )
}

function Outcome({
  project,
  run,
  visit,
  open,
  start,
  prompt,
  choose,
  download,
}: Pick<QualityProps, 'project' | 'visit' | 'open'> & {
  run: Detail
  start: (s: Start) => void
  prompt: (s: string) => void
  choose: (s: string) => void
  download: () => void
}) {
  const [tab, view] = useState('rules')
  const [rule, select] = useState('')
  const [viewKey, reset] = useState(0)
  const [change, filter] = useState('')
  const access = useAccess()
  const s = run.summary!,
    c = s.coverage,
    plan = run.config.plan
  const latest = run.latest === run.id
  const linked = run.tickets.filter((t) => t.status !== '已关闭')
  const canClose =
    latest &&
    !s.issues &&
    !s.unchecked &&
    c.covered &&
    access.can('accept') &&
    linked.some((t) => t.status === '待复测')
  const inspect = (rule = '', change = '') => {
    select(rule)
    filter(change)
    reset((v) => v + 1)
    view('rows')
  }
  const values = [
    ['实际检查', count(s.rows), '条记录'],
    ['触发异常', count(s.bad), '条记录'],
    ['阻断问题', count(s.blockers), '项'],
    ['待闭环', count(linked.length), '张问题单'],
  ]
  return (
    <>
      <div className="qa-bar">
        <div className="qa-caption">
          <h2>
            <span
              className={
                'qa-tag ' + (s.issues ? 'bad' : s.unchecked || (!c.chain && run.parent) ? 'watch' : 'ok')
              }
            >
              {s.issues ? '待复核' : s.unchecked || (!c.chain && run.parent) ? '覆盖不足' : '未检出异常'}
            </span>{' '}
            {run.file}
          </h2>
          <small>
            {run.actor}　·　{formatTime(run.created)}　·　业务键 {plan.keys.join(' + ') || '未指定'}　·　
            <span title={run.config.sha}>SHA-256 {run.config.sha.slice(0, 12)}</span>
          </small>
        </div>
        <div className="qa-line">
          {access.can('batch') && (
            <button className="secondary" onClick={() => start({ copy: run })}>
              <Copy size={15} />
              复用计划
            </button>
          )}
          {access.can('internal') && (
            <button className="secondary" onClick={() => prompt('download')}>
              <Download size={15} />
              内部底稿
            </button>
          )}
          {access.can('batch') && latest && (
            <button className="primary" onClick={() => start({ parent: run })}>
              <RotateCcw size={15} />
              发起复测
            </button>
          )}
          {!latest && run.latest && (
            <button className="primary" onClick={() => choose(run.latest)}>
              最新轮次
              <ArrowRight size={15} />
            </button>
          )}
        </div>
      </div>
      <div className="qa-metrics">
        {values.map(([label, value, unit], i) => (
          <div key={label}>
            <span>{label}</span>
            <div>
              <strong>{value}</strong>
              <small>{unit}</small>
            </div>
            {i === 0 ? (
              <small>{count(s.evaluated)} 次规则检查</small>
            ) : i === 1 ? (
              <small>共 {count(s.issues)} 项异常</small>
            ) : i === 2 ? (
              <small>另有 {count(s.issues - s.blockers)} 项提示</small>
            ) : (
              <small>{run.tickets.length - linked.length} 张已关闭</small>
            )}
          </div>
        ))}
      </div>
      {run.parent && (
        <div className="qa-comparison">
          <div className="qa-line">
            <b>较上轮</b>
            <strong>
              {count(c.prior)} → {count(s.issues)}
            </strong>
            {Object.entries(s.changes).map(([k, n]) => (
              <button key={k} className="qa-chip" onClick={() => inspect('', k)}>
                {k} {count(n)} <ChevronRight size={13} />
              </button>
            ))}
          </div>
          <div className="qa-line">
            <span className={'qa-tag ' + (c.covered ? 'ok' : 'watch')}>
              {c.covered ? '业务键覆盖完整' : '覆盖不足'}
            </span>
            <small>
              新增键 {count(c.added)}　缺失键 {count(c.removed)}　未对齐行 {count(c.unknown)}　跳过旧异常{' '}
              {count(c.skipped)}
            </small>
          </div>
        </div>
      )}
      {!!(s.unchecked || !c.chain) && (
        <div className="qa-warn">
          {s.unchecked ? s.unchecked + ' 条规则没有可执行的样本。 ' : ''}
          {!c.chain
            ? '未设业务键、存在空键或重复键，或历次复测缺行、跳过异常。请逐项核实，暂不可批量关闭。'
            : ''}
        </div>
      )}
      {canClose && (
        <div className="qa-verify">
          <ShieldCheck size={22} />
          <div>
            <b>复测已覆盖全部原业务键</b>
            <p>确认处理措施和证据后，可关闭状态为「待复测」的关联问题。</p>
          </div>
          <button className="primary" onClick={() => prompt('close')}>
            确认复测
          </button>
        </div>
      )}
      <div className="qa-tabs">
        <div>
          {[
            ['rules', '规则执行', run.rules],
            ['rows', '异常与复测', Object.values(s.changes).reduce((a, b) => a + b, 0)],
            ['tasks', '关联问题', run.tickets.length],
          ].map(([v, text, n]) => (
            <button
              key={v}
              className={v === tab ? 'selected' : ''}
              onClick={() => {
                if (v === 'rows') inspect()
                else view(String(v))
              }}
            >
              {text} <small>{count(Number(n))}</small>
            </button>
          ))}
        </div>
        <div>
          {access.can('internal') && (
            <button className="link" onClick={download}>
              <FileSpreadsheet size={15} />
              导出规则
            </button>
          )}
          <button className="link" onClick={() => open(run.id)}>
            成果摘要
            <ArrowUpRight size={14} />
          </button>
        </div>
      </div>
      {tab === 'rules' ? (
        <>
          <div className="qa-scroll">
            <table>
              <thead>
                <tr>
                  {[
                    '编号',
                    '检查字段',
                    '规则与参数',
                    '级别',
                    '已检查',
                    '跳过',
                    '异常',
                    '通过率',
                    '检查口径',
                  ].map((v) => (
                    <th key={v}>{v}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {plan.rules.map((r, i) => {
                  const result = s.counts[i]
                  const rate = result.checked
                    ? Math.floor(((result.checked - result.failed) / result.checked) * 10000) / 100
                    : 0
                  return (
                    <tr key={r.id}>
                      <td>
                        <b>{r.id}</b>
                      </td>
                      <td>{r.field}</td>
                      <td>
                        <span className="qa-cut" title={r.arg}>
                          {checks[r.check]?.[0]} {r.arg}
                        </span>
                      </td>
                      <td>
                        <span className={'qa-tag ' + (r.level === '阻断' ? 'hold' : 'watch')}>{r.level}</span>
                      </td>
                      <td>{count(result.checked)}</td>
                      <td>{count(result.skipped)}</td>
                      <td>
                        {result.failed ? (
                          <button className="qa-find" onClick={() => inspect(r.id)}>
                            {count(result.failed)} <ChevronRight size={13} />
                          </button>
                        ) : (
                          '0'
                        )}
                      </td>
                      <td>
                        <div className="qa-rate">
                          <i>
                            <span style={{ width: rate + '%' }} />
                          </i>
                          {result.checked ? rate + '%' : '—'}
                        </div>
                      </td>
                      <td>{r.message}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <small>
            规则依据　{plan.scope || '未填写'}　·　通过率只计入已检查的记录。点击异常数量可定位触发行。
          </small>
        </>
      ) : tab === 'rows' ? (
        <EvidenceRows
          key={viewKey}
          project={project}
          run={run}
          rule={rule}
          change={change}
          setRule={select}
          setChange={filter}
        />
      ) : run.tickets.length ? (
        <div className="qa-scroll">
          <table>
            <thead>
              <tr>
                {['规则', '问题', '分类', '责任人', '上轮', '本轮', '状态', '操作'].map((k) => (
                  <th key={k}>{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {run.tickets.map((t) => (
                <tr key={t.id}>
                  <td>{t.rule}</td>
                  <td>{t.title}</td>
                  <td>{t.category}</td>
                  <td>{t.owner}</td>
                  <td>{count(t.prior)}</td>
                  <td>{count(t.count)}</td>
                  <td>
                    <span className={'qa-tag ' + (t.status === '已关闭' ? 'ok' : 'watch')}>{t.status}</span>
                  </td>
                  <td>
                    <button className="link" onClick={() => visit(t.id)}>
                      打开问题
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="qa-nothing">本计划尚未检出需登记的问题。</p>
      )}
    </>
  )
}

export default function QualityDesk(props: QualityProps) {
  const { project, actor, focus, revision, kind, changed } = props
  const [runs, list] = useState<Run[]>()
  const [id, choose] = useState(focus?.id || '')
  const [current, select] = useState<Detail>()
  const [start, wizard] = useState<Start | undefined>(focus?.source ? { source: focus.source } : undefined)
  const [mode, prompt] = useState('')
  const [error, fail] = useState('')
  const [message, say] = useState('')
  const [tick, set] = useState(0)
  const access = useAccess()
  const can = access.can('batch')
  const [exporting, wait] = useState(false)
  const reload = () => set((v) => v + 1)
  useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    const refresh = async (poll = false) => {
      try {
        const rows = await qa<Run[]>(project, 'runs', { kind })
        if (!alive) return
        list(rows)
        const selected = id || rows[0]?.id
        const view = selected ? await qa<Detail>(project, 'detail', { id: selected }) : undefined
        if (!alive) return
        select(view)
        if (rows.some(working) || (view && working(view))) timer = setTimeout(() => refresh(true), 1000)
        else if (poll) changed()
      } catch (e) {
        if (alive) fail((e as Error).message)
      }
    }
    void refresh()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [project, id, kind, revision, tick])
  const open = (v: string) => {
    fail('')
    say('')
    choose(v)
    reload()
  }
  const run = !id || current?.id === id ? current : undefined
  async function download(op: 'template' | 'rules') {
    wait(true)
    fail('')
    try {
      await downloadQa(project, op, run?.id)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const action = can && (
    <button className="primary" onClick={() => wizard({})}>
      <Plus size={15} />
      {kind === 'test' ? '新建单表测试' : '新建合规校验'}
    </button>
  )
  const demo = can && (
    <button className="secondary" onClick={() => wizard({ example: true })}>
      <FlaskConical size={15} />
      演练复测流程
    </button>
  )
  const template = (
    <button className="link" disabled={exporting} onClick={() => download('template')}>
      <FileSpreadsheet size={15} />
      规则模板
    </button>
  )
  return (
    <div className="qa qa-panel qa-stack">
      {error && (
        <div role="alert" className="form-error">
          {error}{' '}
          <button className="link" onClick={() => open(id)}>
            刷新
          </button>
        </div>
      )}
      {message && <div className="qa-note">{message}</div>}
      {!runs && !error ? (
        <Spinner />
      ) : runs && !runs.length && !run && !id ? (
        <div className="qa-start">
          <div className="qa-intro">
            <div className="qa-symbol">
              <ListChecks size={26} />
            </div>
            <div>
              <h2>{kind === 'test' ? '用一份明细表完成整轮测试' : '逐行核验指定的合规规则'}</h2>
              <p>从客户字典或 Mapping 生成检查建议。按规则归集问题，保留每条异常的源行和复测记录。</p>
              <div className="qa-line">
                {action}
                {demo}
                {template}
              </div>
            </div>
          </div>
          <div className="qa-path">
            <div>
              <Table2 size={20} />
              <h3>01　绑定明细</h3>
              <p>选择项目材料、上传文件或复用 ETL 结果。单次最多 100 万行。</p>
            </div>
            <div>
              <Focus size={20} />
              <h3>02　设置规则</h3>
              <p>导入 Excel 或编辑 16 类检查项。业务键用于识别同一笔记录。</p>
            </div>
            <div>
              <ClipboardCheck size={20} />
              <h3>03　复测与留痕</h3>
              <p>跟踪新增、持续和复发。保留源行、规则快照和每轮处置记录。</p>
            </div>
          </div>
        </div>
      ) : (
        <>
          <div className="qa-bar">
            <div className="qa-line qa-pick">
              <select
                aria-label="测试记录"
                value={id || runs?.[0]?.id || ''}
                onChange={(e) => open(e.target.value)}
              >
                {run && !runs?.some((x) => x.id === run.id) && (
                  <option value={run.id}>
                    {run.name} · R{run.revision}
                  </option>
                )}
                {runs?.map((r) => (
                  <option value={r.id} key={r.id}>
                    {r.name} · R{r.revision} · {formatTime(r.created)}
                  </option>
                ))}
              </select>
              <button className="icon-btn" aria-label="刷新单表测试" onClick={() => open(id)}>
                <RefreshCw size={15} />
              </button>
            </div>
            <div className="qa-line">
              {template}
              {demo}
              {action}
            </div>
          </div>
          {!run ? (
            !error && <Spinner />
          ) : (
            <>
              <div className="qa-series">
                {run.series.map((v) => (
                  <button key={v.id} onClick={() => open(v.id)} className={v.id === run.id ? 'active' : ''}>
                    <b>R{v.revision}</b>{' '}
                    {v.state === 'ready'
                      ? count(v.issues) + ' 项异常'
                      : v.state === 'failed'
                        ? '失败'
                        : v.state === 'cancelled'
                          ? '已停止'
                          : '处理中'}
                  </button>
                ))}
              </div>
              {run.summary ? (
                <Outcome
                  key={run.id}
                  run={run}
                  {...props}
                  start={wizard}
                  prompt={prompt}
                  choose={open}
                  download={() => download('rules')}
                />
              ) : (
                <div className="qa-blank">
                  {working(run) ? <Spinner /> : <CircleAlert size={26} />}
                  <b>{run.step}</b>
                  <small>
                    {run.file}　·　已读取 {count(run.processed)} 行
                  </small>
                  {can &&
                    (working(run) ? (
                      <button
                        className="secondary"
                        disabled={run.state === 'stopping'}
                        onClick={() => prompt('stop')}
                      >
                        <Square size={13} />
                        停止任务
                      </button>
                    ) : (
                      <div className="qa-line">
                        {run.latest && (
                          <button className="secondary" onClick={() => open(run.latest)}>
                            返回上次测试
                          </button>
                        )}
                        <button className="secondary" onClick={() => wizard({ copy: run })}>
                          复用计划
                        </button>
                      </div>
                    ))}
                </div>
              )}
            </>
          )}
        </>
      )}
      {start && (
        <QualityWizard
          project={project}
          actor={actor}
          kind={kind}
          start={start}
          close={() => wizard(undefined)}
          done={(v) => {
            wizard(undefined)
            open(v)
            changed()
          }}
        />
      )}
      {mode && run && (
        <Confirm
          project={project}
          actor={actor}
          mode={mode}
          run={run}
          close={() => prompt('')}
          done={(text) => {
            prompt('')
            say(text)
            reload()
            changed()
          }}
        />
      )}
    </div>
  )
}
