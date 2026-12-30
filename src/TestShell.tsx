import { lazy, useEffect, useState } from 'react'
import {
  Check,
  CircleAlert,
  ClipboardCheck,
  Download,
  FileSpreadsheet,
  FlaskConical,
  Focus,
  ListChecks,
  Plus,
  RefreshCw,
  Square,
  Table2,
} from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { formatTime } from './domain'
import { count, TEXT_MAX_ROWS } from './batch'

import { qa as single, working, downloadQa, type Detail, type QualityProps, type Run } from './quality'
import { cross, type CrossRun } from './cross'
import type { ComponentType } from 'react'
import type { Material } from './batch'
import './quality.css'
const ScopeRecord = lazy(() => import('./ScopeRecord'))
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
  run: TestRun
  mode: string
  close: () => void
  done: (msg: string) => void
}) {
  const matrix = run.kind === 'cross'
  const qa = matrix ? cross : single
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
        await downloadQa(project, 'download', run.id, matrix)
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
              {matrix
                ? '已覆盖上轮维度组。本次结论限于分组核对，请另行核验逐笔覆盖。'
                : '业务键逐笔覆盖，当前未检出异常。'}
              以下待复测问题将一并关闭，保留首次证据和历次处理记录。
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
            {matrix
              ? '含原始明细、勾稽计划、逐组结果与关联工单。请勿对客或跨项目分享。'
              : '内含检查规则、执行结果、关联问题、逐行异常及复测记录。业务键和触发值可能包含客户信息，仅限获准的项目成员使用。'}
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

type TestRun = Detail | CrossRun
export type Launch<R> = {
  twin?: import('./quality').TwinDraft
  wire?: import('./quality').WirePick
  parent?: R
  copy?: R
  example?: boolean
  source?: Material
  published?: import('./quality').RuleLaunch
}
export type WizardProps<R> = Pick<QualityProps, 'project' | 'actor' | 'kind'> & {
  start: Launch<R>
  registered?: (id: string) => void
  close: () => void
  done: (id: string) => void
}
export type OutcomeProps<R> = QualityProps & {
  showScope?: (ticket: string) => void
  run: R
  start: (s: Launch<R>) => void
  prompt: (s: string) => void
  choose: (s: string) => void
  download: () => void
}
export function TestTickets({ run, visit }: { run: TestRun; visit: (id: string) => void }) {
  return run.tickets.length ? (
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
  )
}
export function TestShell<R extends TestRun>({
  matrix = false,
  Outcome,
  Wizard,
  ...props
}: QualityProps & {
  matrix?: boolean
  Outcome: ComponentType<OutcomeProps<R>>
  Wizard: ComponentType<WizardProps<R>>
}) {
  const qa = matrix ? cross : single
  const { project, actor, focus, revision, kind, changed } = props
  const [runs, list] = useState<Omit<Run, 'kind'>[]>()
  const [id, choose] = useState(focus?.id || '')
  const [current, select] = useState<R>()
  const [scope, showScope] = useState('')
  const [start, wizard] = useState<Launch<R> | undefined>(
    focus?.wire && !matrix
      ? { wire: focus.wire }
      : focus?.published && !matrix
        ? { published: focus.published }
        : focus?.source
          ? { source: focus.source }
          : undefined,
  )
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
        const rows = await qa<Omit<Run, 'kind'>[]>(project, 'runs', { kind })
        if (!alive) return
        list(rows)
        const selected = id || rows[0]?.id
        const view = selected ? await qa<R>(project, 'detail', { id: selected }) : undefined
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
      await downloadQa(project, op, run?.id, matrix)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const action = can && (
    <button className="primary" onClick={() => wizard({})}>
      <Plus size={15} />
      {matrix ? '新建跨表勾稽' : kind === 'test' ? '新建单表测试' : '新建合规校验'}
    </button>
  )
  const demo = can && (
    <button className="secondary" onClick={() => wizard({ example: true })}>
      <FlaskConical size={15} />
      {matrix ? '三表演练' : '演练复测流程'}
    </button>
  )
  const fromPolicy = kind === 'compliance' && !matrix && props.showRulebook && (
    <button className="secondary" onClick={() => props.showRulebook!('')}>
      <ListChecks size={15} />
      质量规则库
    </button>
  )
  const template = (
    <button className="link" disabled={exporting} onClick={() => download('template')}>
      <FileSpreadsheet size={15} />
      {matrix ? '勾稽计划模板' : '规则模板'}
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
      {!matrix && (
        <p className="qa-note">尚未绑定制度规则包。当前计划使用通用字段规则。演练通过不能写入正式验收结论。</p>
      )}
      {matrix && (
        <p className="qa-note" role="status">
          跨表勾稽按计划核对多张来源表。G01 演示应用和报表比对不能代替勾稽计划，也不能据此显示 G01 一致性已核对。
        </p>
      )}
      {!runs && !error ? (
        <Spinner />
      ) : runs && !runs.length && !run && !id ? (
        <div className="qa-start">
          <div className="qa-intro">
            <div className="qa-symbol">
              <ListChecks size={26} />
            </div>
            <div>
              <h2>
                {matrix
                  ? '按机构和币种核对多套报表'
                  : kind === 'test'
                    ? '用一份明细表完成整轮测试'
                    : '逐行核验指定的合规规则'}
              </h2>
              <p>
                {matrix
                  ? '对齐汇总表、明细表和分项表，直接回查差额来源。复测自动对照前一轮，识别消除、复发和缺组。'
                  : '从客户字典或 Mapping 生成检查建议。按规则归集问题，保留每条异常的源行和复测记录。'}
              </p>
              <div className="qa-line">
                {action}
                {demo}
                {template}
                {fromPolicy}
              </div>
            </div>
          </div>
          <div className="qa-path">
            <div>
              <Table2 size={20} />
              <h3>01　{matrix ? '对齐口径' : '绑定明细'}</h3>
              <p>
                {matrix
                  ? '选择 2 至 24 张表，或导入带来源和版本日期的勾稽包。超限时按主题分包。'
                  : `选择项目材料、上传文件或复用 ETL 结果。单次最多 ${TEXT_MAX_ROWS.toLocaleString('zh-CN')} 行，可按环境变量调整。`}
              </p>
            </div>
            <div>
              <Focus size={20} />
              <h3>02　{matrix ? '定义勾稽关系' : '设置规则'}</h3>
              <p>
                {matrix
                  ? '用 Excel 或在线编辑器定义指标、筛选和容差，金额自动统一到元。'
                  : '导入 Excel 或编辑 16 类检查项。业务键用于识别同一笔记录。'}
              </p>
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
              <button
                className="icon-btn"
                aria-label={matrix ? '刷新跨表勾稽' : '刷新单表测试'}
                onClick={() => open(id)}
              >
                <RefreshCw size={15} />
              </button>
            </div>
            <div className="qa-line">
              {template}
              {fromPolicy}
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
                  showScope={showScope}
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
      {scope && !matrix && (
        <ScopeRecord
          project={project}
          actor={actor}
          ticket={scope}
          close={() => showScope('')}
          changed={changed}
          open={(v) => {
            showScope('')
            open(v)
            changed()
          }}
        />
      )}
      {start && (
        <Wizard
          project={project}
          actor={actor}
          kind={kind}
          start={start}
          registered={(key) => {
            wizard(undefined)
            showScope(key)
            changed()
          }}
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
