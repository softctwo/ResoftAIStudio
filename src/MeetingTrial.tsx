import { useEffect, useRef, useState } from 'react'
import {
  BookOpenCheck,
  ChevronRight,
  Download,
  FileSpreadsheet,
  FlaskConical,
  RefreshCw,
  Sparkles,
  Upload,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import TrialSeed from './TrialSeed'
import TrialProbe from './TrialProbe'
import { TrialCases } from './TrialCases'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { payload, toFile } from './meeting'
import {
  type DeskProps,
  type Saved,
  type Trial,
  type TrialRef,
  type Preview,
  type ImportMode,
  type Tip,
  workbook,
} from './trial'
import { Checks, Difference } from './TrialChecks'
import './trial.css'

export function MeetingTrial(props: DeskProps) {
  const [opened, show] = useState(false)
  const [start, point] = useState<string>()
  const [board, showBoard] = useState(false)
  const h = props.reference
  const status = h ? (h.current ? h.state : '待重验') : '未执行'
  const tag = h?.demo ? '合成演练' : '业务样例'
  return (
    <section className="mt-card tv-panel">
      <div className="mt-card-head">
        <div>
          <BookOpenCheck size={18} />
          <h2>业务样例验算</h2>
        </div>
        <span className={'mt-label ' + (status === '通过' ? 'good' : h ? 'warn' : '')}>{status}</span>
      </div>
      {h ? (
        <div>
          <b>
            第 {h.number} 轮 · {tag} · 符合 {h.stats.passed}/{h.stats.total}
          </b>
          <small>
            {h.stats.checked} 格核对　{h.stats.changed} 格差异　{h.actor}
          </small>
        </div>
      ) : (
        <small>用业务独立复算的样例试跑待审映射，核实应纳入、应排除和应拦截的记录。</small>
      )}
      <button
        className="secondary"
        onClick={() => {
          point(undefined)
          show(true)
        }}
      >
        <FlaskConical size={15} />
        {h ? '查看验算底稿' : '验算业务样例'}
        <ChevronRight size={14} />
      </button>
      {props.status && (
        <small>
          本组 {props.status.total} 项验算问题 · {props.status.pending} 项待核实
        </small>
      )}
      {h && (
        <button className="secondary" onClick={() => showBoard(true)}>
          验算问题 <ChevronRight size={14} />
        </button>
      )}
      {board && h && (
        <TrialCases
          {...props}
          reference={h}
          close={() => showBoard(false)}
          inspect={(id) => {
            point(id)
            show(true)
          }}
        />
      )}
      {opened && <TrialWindow {...props} initial={start} close={() => show(false)} />}
    </section>
  )
}

function Stats({ h }: { h: TrialRef }) {
  const s = h.stats
  return (
    <div className="tv-stats">
      <div>
        <span>本轮结论</span>
        <strong className={h.state === '通过' ? 'tv-good' : 'tv-bad'}>{h.state}</strong>
      </div>
      <div>
        <span>样例符合</span>
        <strong>
          {s.passed}
          <i> / {s.total} 项</i>
        </strong>
      </div>
      <div>
        <span>字段差异</span>
        <strong className={s.changed ? 'tv-bad' : ''}>
          {s.changed}
          <i> / {s.checked} 格</i>
        </strong>
      </div>
      <div title="至少一次非空且与预期一致">
        <span>非空值核实</span>
        <strong>
          {s.covered}
          <i> / {s.fields} 列</i>
        </strong>
      </div>
      <div>
        <span>应纳入 / 排除 / 拦截</span>
        <strong>
          {s.included} <i>/</i> {s.excluded} <i>/</i> {s.rejected}
        </strong>
      </div>
    </div>
  )
}

type Guide = { mode: string; items: Tip[] }
function TrialWindow({
  initial,
  project,
  call,
  target,
  model,
  reference,
  session,
  onSave,
  onField,
  close,
}: DeskProps & { initial?: string; close: () => void }) {
  const { can } = useAccess()
  const [busy, working] = useState(!!reference)
  const [error, fail] = useState('')
  const [trial, current] = useState<Trial>()
  const [history, list] = useState<TrialRef[]>([])
  const [preview, inspect] = useState<Preview>()
  const [request, choose] = useState<ImportMode>()
  const [source, name] = useState('')
  const [confirmed, agree] = useState(false)
  const [page, view] = useState<'upload' | 'cases' | 'ideas'>(reference ? 'cases' : 'upload')
  const [tips, prioritize] = useState<Guide>()
  const file = useRef<HTMLInputElement>(null)
  const anchor = useRef<HTMLDivElement>(null)
  const canRun = session && can('analysis')
  const practice = target === 'RPT_LOAN_TRACE' || target === 'RPT_LOAN_REL'
  const active = trial?.header
  const preparing = page === 'upload'
  const start = initial || reference?.id
  function reset() {
    inspect(undefined)
    choose(undefined)
    agree(false)
    name('')
    fail('')
  }
  function display(v: Trial) {
    reset()
    current(v)
    prioritize(undefined)
    view('cases')
  }
  function work(task: () => Promise<void>) {
    if (busy) return
    working(true)
    fail('')
    void task()
      .catch((e) => fail((e as Error).message))
      .finally(() => working(false))
  }
  useEffect(() => {
    if (!start || trial) return
    let ok = true
    void Promise.all([
      call<Trial>('trialDetail', { trialId: start }),
      call<{ items: TrialRef[] }>('trialList', { trialId: start }),
    ])
      .then(([detail, all]) => {
        if (ok) {
          display(detail)
          list(all.items)
        }
      })
      .catch((e) => {
        if (ok) fail(e.message)
      })
      .finally(() => {
        if (ok) working(false)
      })
    return () => {
      ok = false
    }
  }, [start, call, trial])
  useEffect(() => {
    anchor.current?.closest('.dialog-body')?.scrollTo({ top: 0 })
  }, [page, preview, active?.id])
  function load(id: string) {
    work(async () => display(await call<Trial>('trialDetail', { trialId: id })))
  }
  async function preflight(mode: ImportMode, label: string) {
    if (!session) return
    reset()
    const x = await call<Preview>('trialInspect', { ...payload(session), ...mode })
    choose(mode)
    inspect(x)
    name(label)
    view('upload')
  }
  function run() {
    if (!preview || !request || !session || !confirmed) return
    work(async () => {
      const output = await call<Saved>('trialRun', {
        ...payload(session),
        ...request,
        confirmed,
        token: preview.token,
      })
      display(output.trial)
      list((prev) => [output.trial.header, ...prev])
      onSave?.(output)
    })
  }
  function exportFile(op: 'trialData' | 'trialReport') {
    if (!active) return
    work(() =>
      workbook(
        project,
        op,
        { trialId: active.id },
        (op === 'trialData' ? '业务样例' : '验算底稿') + '-' + target + '-N' + active.number,
      ),
    )
  }
  const back =
    onField && active?.id === reference?.id && reference?.current
      ? (field: string) => {
          close()
          onField(field)
        }
      : undefined
  return (
    <Overlay
      title={
        <>
          <FlaskConical size={19} />
          业务样例验算 <small>{target}</small>
        </>
      }
      size="tv-window"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="tv-error">
              {error}
            </div>
          )}
          {busy && (
            <div className="tv-wait">
              <Spinner />
              正在处理…
            </div>
          )}
          {!preparing && active && can('internal') && (
            <div className="tv-download">
              <button className="link" disabled={busy} onClick={() => exportFile('trialData')}>
                <Download size={15} />
                样例 Excel
              </button>
              <button className="link" disabled={busy} onClick={() => exportFile('trialReport')}>
                <Download size={15} />
                验算底稿
              </button>
            </div>
          )}
          {preparing && preview && (
            <button className="link" disabled={busy} onClick={reset}>
              重新选择
            </button>
          )}
          <button className="secondary" disabled={busy} onClick={close}>
            返回访谈
          </button>
          {preparing && preview && (
            <button className="primary" disabled={busy || !confirmed} onClick={run}>
              <FlaskConical size={15} />
              验算并留档
            </button>
          )}
          {!preparing && canRun && (
            <button
              className="primary"
              disabled={busy}
              onClick={() => {
                reset()
                view('upload')
              }}
            >
              新一轮验算
              <ChevronRight size={14} />
            </button>
          )}
        </>
      }
    >
      <div ref={anchor} className="tv-body">
        {trial && active && (
          <div className="tv-bar">
            <div className="tv-tabs">
              <button
                disabled={busy}
                aria-pressed={page === 'cases'}
                onClick={() => {
                  reset()
                  view('cases')
                }}
              >
                核对结果
              </button>
              <button
                disabled={busy}
                aria-pressed={page === 'ideas'}
                onClick={() => {
                  reset()
                  view('ideas')
                }}
              >
                补测研判 <em>{trial.result.guide.length}</em>
              </button>
            </div>
            <select
              disabled={busy}
              aria-label="查看验算轮次"
              value={active.id}
              onChange={(e) => load(e.target.value)}
            >
              {history.map((h) => (
                <option key={h.id} value={h.id}>
                  第 {h.number} 轮 · {h.state} · {formatTime(h.created)}
                </option>
              ))}
            </select>
            {active.id !== start && <b className="tv-bad">查阅其他轮次</b>}
          </div>
        )}
        {preparing && !preview && session && (
          <>
            <div className="tv-entry">
              <div className="tv-info">
                <b>准备独立业务样例</b>
                <p>每列代表一条记录。主表与关联表分别填写，采用映射中的业务键进行匹配。</p>
                <ol>
                  <li>
                    <b>登记范围</b>
                    <small>填写样例报告日、预期确认人和独立依据。</small>
                  </li>
                  <li>
                    <b>声明处理结果</b>
                    <small>至少一条纳入。存在筛选时补充排除反例。应拦截时指定异常字段和原因。</small>
                  </li>
                  <li>
                    <b>录入输入和目标预期</b>
                    <small>每个目标独立复算，保留前导零。用【空】标识空值。只用合成或脱敏数据。</small>
                  </li>
                </ol>
                <TrialSeed {...{ project, session, call, model }} />
                {can('internal') && (
                  <button
                    disabled={busy}
                    className="secondary"
                    onClick={() =>
                      work(() =>
                        workbook(project, 'trialTemplate', payload(session), '业务样例模板-' + target),
                      )
                    }
                  >
                    <Download size={15} />
                    下载验算模板
                  </button>
                )}
              </div>
              <div className="tv-file">
                <input
                  type="file"
                  accept=".xlsx"
                  hidden
                  ref={file}
                  aria-label="导入业务样例文件"
                  disabled={busy}
                  onChange={(e) => {
                    const f = e.currentTarget.files?.[0]
                    e.currentTarget.value = ''
                    if (f) work(async () => preflight({ mode: 'upload', file: await toFile(f) }, f.name))
                  }}
                />
                <FileSpreadsheet size={40} strokeWidth={1.6} />
                <b>导入业务方回填的 Excel</b>
                <small>XLSX · 每张输入表最多 20 条记录</small>
                <button className="primary" disabled={busy} onClick={() => file.current?.click()}>
                  <Upload size={15} />
                  选择回填文件
                </button>
                {active && (
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() =>
                      work(() =>
                        preflight({ mode: 'repeat', trialId: active.id }, '复用第 ' + active.number + ' 轮'),
                      )
                    }
                  >
                    <RefreshCw size={15} />
                    复用第 {active.number} 轮样例
                  </button>
                )}
                {practice && (
                  <button
                    className="link"
                    disabled={busy}
                    onClick={() => work(() => preflight({ mode: 'practice' }, '内置演练'))}
                  >
                    载入合成样例
                    <ChevronRight size={14} />
                  </button>
                )}
              </div>
            </div>
            <small>
              验算为可选项。仅检查文件不会保存。执行会保存验算和访谈草稿，项目样例差异会进入问题台账。再次送审可联调设计前需通过验算并核实验算问题。
            </small>
          </>
        )}
        {preparing && preview && (
          <>
            <div className="tv-attn tv-verify">
              <b>
                核实业务预期 · {source}
                {preview.demo ? ' · 合成演练' : ''}
              </b>
              <div>
                报告日 {preview.data.date}　预期确认人 {preview.data.owner}　{preview.data.basis}
              </div>
              <label className="tv-tick">
                <input type="checkbox" checked={confirmed} onChange={(e) => agree(e.target.checked)} />
                已核实脱敏输入和独立预期，同意保存本轮验算及访谈草稿。
                {preview.demo ? '合成演练不自动登记工单。' : '未通过或待补例将自动登记到本项目问题台账。'}
                此后需验算通过并核实问题，再送审可联调设计。
              </label>
            </div>
            <Difference packet={preview} />
            <Checks packet={preview} />
          </>
        )}
        {!preparing && trial && active && (
          <>
            <Stats h={active} />
            <div className="tv-line">
              <b>
                {active.demo ? '合成演练' : '内部核验'}　{trial.data.date}　{trial.schema.title}
              </b>
              <span>
                预期确认人 {trial.data.owner}　·　验算经办 {active.actor}
              </span>
              <span title={active.digest}>摘要 {active.digest.slice(0, 12)}</span>
            </div>
            {session &&
              canRun &&
              reference?.current &&
              active.id === reference.id &&
              active.state === '通过' && (
                <TrialProbe key={active.id} {...{ project, session, call, trial, busy }} />
              )}
            <Difference packet={trial} />
            {!!trial.result.problems.length && (
              <div className="tv-attn">
                {trial.result.problems.slice(0, 6).map((x, i) => (
                  <div key={i}>
                    {x.table}　{x.id} · {x.field}　{x.reason}
                  </div>
                ))}
                {trial.result.problems.length > 6 && '其他异常见底稿'}
              </div>
            )}
            {trial.result.gaps.map((x) => (
              <div className="tv-attn" key={x}>
                {x}
              </div>
            ))}
            {page === 'ideas' ? (
              <div className="tv-ideas">
                <div className="tv-line">
                  <b>{tips?.mode || '按本轮运行结果检查风险和未覆盖路径'}</b>
                  {model && can('analysis') && trial.result.guide.length > 1 && (
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() =>
                        work(async () =>
                          prioritize(await call<Guide>('trialGuide', { trialId: active.id, model })),
                        )
                      }
                    >
                      <Sparkles size={15} />
                      本机研判顺序
                    </button>
                  )}
                </div>
                {!(tips?.items || trial.result.guide).length && (
                  <div className="tv-empty">
                    已核实当前样例，暂无额外提示。请继续验证全量数据、跨系统口径和边界条件。
                  </div>
                )}
                {(tips?.items || trial.result.guide).map((v, i) => (
                  <div className="tv-idea" key={i}>
                    <span>{v.kind}</span>
                    <div>
                      <b>{v.title}</b>
                      <p>{v.text}</p>
                      <small>{v.keys.join('、')}</small>
                    </div>
                  </div>
                ))}
                <small>本机模型仅可按类别和数量提出排序建议，不能修改预期、映射和验算结论。</small>
              </div>
            ) : (
              <Checks key={active.id} packet={trial} trial={trial} back={back} />
            )}
            <details>
              <summary>核实验算依据和实际 SQL</summary>
              <p>预期确认依据　{trial.data.basis}</p>
              <p>
                留档草稿 R{active.revision}　·　记录 {active.id}
              </p>
              <p>SHA-256　{active.digest}</p>
              <pre>{trial.result.sql}</pre>
            </details>
          </>
        )}
      </div>
    </Overlay>
  )
}
