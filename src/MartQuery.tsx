import { useState } from 'react'
import {
  ArrowRight,
  Check,
  ChevronRight,
  Database,
  FileSearch,
  History,
  LockKeyhole,
  Play,
  ShieldCheck,
  Table2,
} from 'lucide-react'
import { formatTime } from './domain'
import {
  display,
  layers,
  num,
  ready,
  scopeLabel,
  semanticBinding,
  type Binding,
  type Profile,
  type Scope,
  type QueryLog,
  type QueryPreview,
  type QueryResult,
  type Request,
  type Do,
} from './mart'

type Props = {
  view?: string
  select: (id: string) => void
  ai: boolean
  enable: (v: boolean) => void
  question: string
  ask: (value: string) => void
  profile: Profile
  scope: Scope
  bindings: Binding[]
  model: boolean
  request: Request
  act: Do
  refresh: () => Promise<void>
  logs: QueryLog[]
  test: () => void
}
export default function MartQuery({
  profile: p,
  view,
  select,
  ai,
  enable,
  question,
  ask,
  scope,
  bindings,
  model,
  request,
  act,
  refresh,
  logs,
  test,
}: Props) {
  const selected = view ?? p.views.find((v) => v.layer === 'mart')?.id ?? p.views[0].id
  const [preview, show] = useState<QueryPreview>()
  const [answer, result] = useState<QueryResult>()
  const [history, log] = useState(false)
  const v = p.views.find((x) => x.id === selected)!
  const bound = bindings.find((x) => x.id === selected)
  const binding = bound && semanticBinding(bound)
  const examples =
    v.layer === 'report'
      ? ['按机构和币种汇总指标值', '按指标代码统计笔数', '查重复指标代码', '查看前 20 条明细']
      : [
          '按机构和币种汇总贷款余额',
          '按机构查余额最高的前两笔',
          '查重复借据号',
          '按机构统计风险分类空值率',
          '按机构统计借据号去重笔数',
          '查看前 20 条明细',
        ]
  const reset = (s: string) => {
    ask(s)
    show(undefined)
    result(undefined)
  }
  const plan = () =>
    act('解析问题并核验视图', async () => {
      show(undefined)
      result(undefined)
      show(
        await request<QueryPreview>('queryPlan', {
          profile: p.id,
          scope,
          view: v.id,
          question,
          binding,
          model: ai && model,
        }),
      )
    })
  const run = () =>
    act('读取授权视图', async () => {
      if (!preview) return
      try {
        result(await request<QueryResult>('query', { token: preview.token, confirmed: true }))
        await refresh()
      } catch (e) {
        show(undefined)
        throw e
      }
    })
  return (
    <div className="mt-query">
      <div className="mt-objects">
        <div className="mt-line">
          <strong>可查询视图</strong>
          <span className="mt-pill">{p.views.length}</span>
        </div>
        {p.views.map((x) => (
          <button
            type="button"
            key={x.id}
            className={x.id === selected ? 'on' : ''}
            aria-pressed={x.id === selected}
            onClick={() => {
              select(x.id)
              reset(question)
              log(false)
            }}
          >
            <Table2 size={16} />
            <span>
              {x.label}
              <small>{x.table}</small>
            </span>
            {x.id === selected && <ChevronRight size={16} />}
          </button>
        ))}
        <button className="mt-query-history" onClick={() => log(!history)}>
          <History size={16} />
          {history ? '返回问数' : '查询记录'}
        </button>
      </div>
      {history ? (
        <div className="mt-query-main">
          <h3>项目查询记录</h3>
          <small>保留最近 30 条取数范围、计数和结果指纹。问题原文和返回明细不写入日志。</small>
          <div className="mt-table">
            <table>
              <thead>
                <tr>
                  <th>时间 / 操作人</th>
                  <th>数据源 · 视图</th>
                  <th>查询范围</th>
                  <th>读取 / 结果</th>
                  <th>结果指纹</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((l) => (
                  <tr key={l.id}>
                    <td>
                      {formatTime(l.created)}
                      <small>{l.actor}</small>
                    </td>
                    <td>
                      {l.profile} · {l.view}
                      <small>{l.operation}</small>
                    </td>
                    <td>{scopeLabel(l.scope)}</td>
                    <td>
                      {num(l.scanned)} / {num(l.returned)}
                    </td>
                    <td title={l.proof}>{l.proof.slice(0, 12)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!logs.length && <p>暂无查询记录</p>}
          </div>
        </div>
      ) : (
        <div className="mt-query-main">
          <div className="mt-heading">
            <h3>
              <Database size={17} />
              {v.label}
              <span className="mt-pill">{layers[v.layer]}</span>
            </h3>
            <div className="mt-line">
              <span className="mt-muted">
                {v.engine === 'dbx'
                  ? 'dbx · ' + v.dialect
                  : v.engine === 'fixture'
                    ? '演练 · SQLite'
                    : 'SQLite'}{' '}
                · {binding ? '联测口径' : '视图口径'} · {binding?.unit ?? v.unit}
              </span>
              <button className="link" onClick={test}>
                配置联测
                <ArrowRight size={14} />
              </button>
            </div>
          </div>
          <div className="mt-composer">
            <textarea
              value={question}
              maxLength={240}
              rows={2}
              placeholder="输入中文问题，例如按机构和币种汇总贷款余额"
              aria-label="数据库问题"
              onChange={(e) => reset(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && question && ready(scope)) plan()
              }}
            />
            <div className="mt-heading">
              {model ? (
                <label className="mt-check">
                  <input
                    type="checkbox"
                    checked={ai}
                    onChange={(e) => {
                      enable(e.target.checked)
                      reset(question)
                    }}
                  />
                  复杂问法使用本机模型
                </label>
              ) : (
                <small>
                  <LockKeyhole size={13} /> 本机标准解析 · 仅只读
                </small>
              )}
              <button className="primary" onClick={plan} disabled={!question.trim() || !ready(scope)}>
                <FileSearch size={16} />
                预览查询
              </button>
            </div>
          </div>
          <div className="mt-examples">
            {examples.map((x) => (
              <button key={x} onClick={() => reset(x)}>
                {x}
              </button>
            ))}
          </div>
          {!ready(scope) && <div className="mt-warning">请先选择报告日、机构和批次。</div>}
          {preview && (
            <section className="mt-query-preview">
              <div className="mt-heading">
                <h3>
                  <ShieldCheck size={17} /> {preview.plan.summary}
                </h3>
                <span className="mt-pill">{preview.engine}</span>
              </div>
              <div className="mt-muted">
                {scopeLabel(preview.scope)} ·{' '}
                {preview.plan.aggregate
                  ? '在数据库内汇总，核对范围和总笔数，仅传回分组结果。'
                  : '先读取范围内的必要列，在沙箱内精确计算。'}
                最多显示 {preview.plan.limit} 行。
                {['empty', 'nullRate', 'nullCount'].includes(preview.plan.operation)
                  ? 'NULL、空串及仅含半角空格、制表符或换行的内容按空值统计。'
                  : ''}
              </div>
              <details open={!answer}>
                <summary>只读 SQL · {v.table}</summary>
                <pre>{preview.plan.sql}</pre>
              </details>
              {!answer && (
                <div className="mt-heading">
                  <small>确认视图、比较符和单位后执行。预览 10 分钟内仅可使用一次。</small>
                  <button className="primary" onClick={run}>
                    <Play size={15} />
                    确认只读查询
                  </button>
                </div>
              )}
            </section>
          )}
          {answer ? (
            <div className="mt-answer">
              <div className="mt-heading">
                <h3>
                  <Check size={16} />
                  查询结果
                </h3>
                <span className="mt-muted">
                  {answer.transferred !== undefined
                    ? '库内统计 ' + num(answer.scanned) + ' 笔 · 传回 ' + num(answer.transferred) + ' 行'
                    : '读取 ' + num(answer.scanned) + ' 笔 · 筛选后 ' + num(answer.filtered) + ' 笔'}{' '}
                  · 结果 {num(answer.total)} 行
                </span>
              </div>
              <div className="mt-table">
                <table>
                  <thead>
                    <tr>
                      {answer.headers.map((c, i) => (
                        <th key={i}>{c}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {answer.rows.map((r, i) => (
                      <tr key={i}>
                        {r.map((s, k) => (
                          <td key={k} className={s === null || s === '' ? 'mt-muted' : ''}>
                            {display(s)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!answer.total && <p>选定范围内没有匹配记录。</p>}
              </div>
              <small>
                结果指纹 {answer.digest.slice(0, 16)}　
                {answer.truncated ? '仅显示排序后的前 ' + answer.rows.length + ' 行。' : ''}
                {answer.ignored ? '筛选或查重忽略 ' + answer.ignored + ' 笔空值。' : ''}
                {answer.average ? '平均值保留六位小数。' : ''}
              </small>
            </div>
          ) : (
            !preview && (
              <div className="mt-help">
                <strong>可以查什么</strong>
                <p>
                  查明细、去重笔数、重复值和空值率，按字段统计笔数、金额合计和平均值，或查余额最高和最低的几笔。支持一个明确的筛选条件，例如“余额小于
                  0 的明细”。
                </p>
                <p>
                  金额沿用联测设置，未参加联测的视图采用配置单位。币种始终分开。请输入业务问题，请勿输入
                  SQL、口令或客户信息。
                </p>
              </div>
            )
          )}
          <details>
            <summary>已授权的 {v.columns.length} 个字段</summary>
            <div className="mt-tags">
              {v.columns.map((c) => (
                <span key={c}>
                  {v.titles[c]} <code>{c}</code>
                </span>
              ))}
            </div>
          </details>
        </div>
      )}
    </div>
  )
}
