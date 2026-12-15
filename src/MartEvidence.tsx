import { useState } from 'react'
import { ArrowRight, FileDown, GitCompareArrows, Play, Search } from 'lucide-react'
import { Overlay } from './common'
import MartPair from './MartPair'
import {
  decimal,
  display,
  exportQuestions,
  num,
  packet,
  queryTitle,
  type BatchComparison,
  type Do,
  type QueryPreview,
  type QueryResult,
  type Request,
  type RetestResult,
  type PairPreview,
  type PairResult,
  type View,
} from './mart'

type Props = {
  project: string
  view: View
  preview: QueryPreview
  current: QueryResult
  prior: QueryResult[]
  request: Request
  refresh: () => Promise<void>
  act: Do
}

const groupValue = (v: string | null) =>
  v === null
    ? '数据库 NULL'
    : v === ''
      ? '空字符串'
      : v !== v.trim() || ['空字符串', '数据库 NULL'].includes(v) || v.startsWith('"')
        ? JSON.stringify(v)
        : display(v)

const fieldName = (key: string, view: View) => {
  const field = key.split(' ')[0]
  const title = view.titles[field]
  return title && Object.values(view.titles).filter((t) => t === title).length === 1
    ? title + key.slice(field.length)
    : key
}

function Differences({
  value,
  view,
  blocked,
  select,
}: {
  value: BatchComparison
  view: View
  blocked: string[]
  select: (i: number) => void
}) {
  const [filter, pick] = useState('全部')
  const rows = value.rows.map((r, i) => ({ r, i })).filter(({ r }) => filter === '全部' || r.state === filter)
  const total = value.rows.length
  const counts = { 全部: total, ...value.totals }
  return (
    <div className="mt-compare-results">
      {value.empty && (
        <div className="mt-warning" role="status">
          取数存在空结果，请核实批次、跑批完成状态与取数范围，暂不能判定一致。
        </div>
      )}
      <div className="mt-line mt-compare-filters" role="group" aria-label="按分组状态筛选">
        {Object.entries(counts).map(([label, count]) => (
          <button
            key={label}
            type="button"
            aria-pressed={filter === label}
            disabled={label !== '全部' && !count}
            onClick={() => pick(label)}
          >
            {label} <b>{num(count)}</b>
          </button>
        ))}
      </div>
      <div className="mt-table">
        <table aria-label="按完整分组键核对两批统计值">
          <thead>
            <tr>
              <th>分组状态</th>
              {value.groups.map((g) => (
                <th key={g} title={g}>
                  {fieldName(g, view)}
                </th>
              ))}
              <th>核对项</th>
              <th>原批次 · {value.original}</th>
              <th>复查 · {value.batch}</th>
              <th>复查减原批次</th>
            </tr>
          </thead>
          <tbody>
            {rows.flatMap(({ r, i }) =>
              value.metrics.map((name, j) => (
                <tr key={i + '-' + j} className={j === 0 ? 'mt-compare-start' : ''}>
                  {j === 0 && (
                    <>
                      <td rowSpan={value.metrics.length}>
                        <span className={r.state === '无变化' ? 'mt-muted' : 'mt-diff-state'}>{r.state}</span>
                        {blocked[i] ? (
                          <small className="mt-pair-reason">{blocked[i]}</small>
                        ) : (
                          <button className="link mt-pair-open" type="button" onClick={() => select(i)}>
                            逐笔解释
                          </button>
                        )}
                      </td>
                      {r.group.map((cell, k) => (
                        <td rowSpan={value.metrics.length} key={k}>
                          {groupValue(cell)}
                        </td>
                      ))}
                    </>
                  )}
                  <td title={name}>{fieldName(name, view)}</td>
                  <td>{r.before ? decimal(r.before[j]) : '未出现'}</td>
                  <td>{r.after ? decimal(r.after[j]) : '未出现'}</td>
                  <td
                    className={
                      r.state === '有变化' &&
                      r.changes[j] &&
                      !/^-?0(?:\.0+)?(?: 个百分点)?$/.test(r.changes[j]!)
                        ? 'mt-changed-value'
                        : ''
                    }
                  >
                    {r.changes[j] === null ? '不计算' : decimal(r.changes[j]!)}
                  </td>
                </tr>
              )),
            )}
          </tbody>
        </table>
        {!total && <p>两批都没有匹配的分组。</p>}
      </div>
      <small>
        缺少分组时不补零。比例按各批实际笔数计算百分点差，平均值按六位小数核对。差异原因需要结合明细复核。
      </small>
      <small>
        差异指纹 {value.digest.slice(0, 16)} · 下载包含全部 {num(total)} 组及本次查询路径的已显示结果。
      </small>
    </div>
  )
}

export default function MartEvidence({
  project,
  view,
  preview,
  current,
  prior,
  request,
  act,
  refresh,
}: Props) {
  const [open, toggle] = useState(false)
  const [batch, change] = useState('')
  const [pending, busy] = useState('')
  const [error, fail] = useState('')
  const [next, confirm] = useState<QueryPreview>()
  const [result, show] = useState<RetestResult>()
  const [pair, offer] = useState<PairPreview>()
  const [explanation, explain] = useState<PairResult>()
  const base = preview.scope
  const path = [...prior, current]
  const same = batch === base.batch
  const code = /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,47}$/.test(batch)
  const task = (label: string, fn: () => Promise<void>) =>
    act(label, async () => {
      fail('')
      busy(label)
      try {
        await fn()
      } catch (e) {
        fail((e as Error).message)
      } finally {
        busy('')
      }
    })
  const plan = () =>
    task('核对复查范围', async () => {
      confirm(await request<QueryPreview>('recheckPlan', { recheckKey: current.recheckKey, batch }))
    })
  const run = () =>
    task('读取复查批次', async () => {
      if (!next) return
      try {
        show(
          await request<RetestResult>('query', {
            token: next.token,
            baseline: packet(current),
            confirmed: true,
          }),
        )
      } catch (e) {
        confirm(undefined)
        throw e
      }
      await refresh()
    })
  const back = () => {
    fail('')
    offer(undefined)
    explain(undefined)
  }
  const choose = (position: number) =>
    task('核实两批查询凭据', async () => {
      if (!result) return
      offer(
        await request<PairPreview>('pairPlan', {
          recheckKey: current.recheckKey,
          baseline: packet(current),
          retest: packet(result),
          position,
        }),
      )
    })
  const match = () =>
    task('核对两批分组并逐笔复算', async () => {
      if (!pair) return
      try {
        explain(await request<PairResult>('pair', { token: pair.token, confirmed: true }))
      } catch (e) {
        back()
        throw e
      }
      await refresh()
    })
  const edit = (v: string) => {
    back()
    change(v)
    confirm(undefined)
    show(undefined)
    fail('')
  }
  return (
    <div className="mt-question-actions">
      <button
        className="secondary"
        onClick={() => act('校验当前问数路径', () => exportQuestions(project, path))}
      >
        <FileDown size={15} />
        下载问数底稿
      </button>
      {current.recheckKey && (
        <button className="secondary" onClick={() => toggle(true)}>
          <GitCompareArrows size={16} />
          {result ? '查看换批结果' : '换批复查'}
        </button>
      )}
      <small>
        {path.length} 步 · {path.some((p) => p.truncated) ? '含截取结果，仅导出显示行' : '仅当前查询路径'} ·
        含业务原值，限项目内部
      </small>
      {open && (
        <Overlay
          title={
            <>
              <GitCompareArrows size={20} />
              同口径换批复查
            </>
          }
          onClose={() => {
            if (!pending) toggle(false)
          }}
          size="mt-compare"
          footer={
            <>
              {pending && <span role="status">{pending}…</span>}
              <button className="secondary" onClick={pair ? back : () => toggle(false)}>
                {pair ? '返回复查汇总' : '回到原结果'}
              </button>
              {pair && result ? (
                explanation ? (
                  <button
                    className="primary"
                    onClick={() =>
                      task('核对逐笔底稿', () => exportQuestions(project, [...path, result, explanation]))
                    }
                  >
                    <FileDown size={15} />
                    下载逐笔底稿
                  </button>
                ) : (
                  <button className="primary" onClick={match}>
                    <Play size={15} />
                    确认逐笔核对
                  </button>
                )
              ) : result ? (
                <>
                  <button className="secondary" onClick={() => edit('')}>
                    另查批次
                  </button>
                  <button
                    className="primary"
                    onClick={() => task('核实两批结果', () => exportQuestions(project, [...path, result]))}
                  >
                    <FileDown size={15} />
                    下载复查底稿
                  </button>
                </>
              ) : next ? (
                <button className="primary" onClick={run}>
                  <Play size={15} />
                  确认只读复查
                </button>
              ) : (
                <button className="primary" onClick={plan} disabled={!code || same}>
                  <Search size={15} />
                  预览复查
                </button>
              )}
            </>
          }
        >
          <div className="mt-compare-main">
            <div className="mt-line mt-compare-top">
              <span className="mt-pill">{view.label}</span>
              <span>
                报告日 <b>{base.day}</b>
              </span>
              <span>
                机构 <b>{base.orgs.join(' / ')}</b>
              </span>
            </div>
            <div className="mt-compare-scope">
              <div className="mt-line">
                <span>原批次</span>
                <b>{base.batch}</b>
                <ArrowRight size={17} />
                {result ? (
                  <>
                    <span>复查批次</span>
                    <b>{result.comparison.batch}</b>
                  </>
                ) : (
                  <label className="mt-line">
                    复查批次
                    <input
                      value={batch}
                      placeholder="请输入新批次"
                      autoComplete="off"
                      maxLength={48}
                      onChange={(e) => edit(e.target.value)}
                    />
                  </label>
                )}
              </div>
              <div className="mt-compare-rule">
                <strong>{queryTitle(preview.plan, view)}</strong>
                {preview.plan.filters.length > 0 && (
                  <div>
                    沿用条件　
                    {preview.plan.filters
                      .map((f) => [fieldName(f.field, view), f.operator, f.operand].join(' '))
                      .join(' 且 ')}
                  </div>
                )}
              </div>
            </div>
            {error && (
              <div className="mt-alert" role="alert">
                {error}
              </div>
            )}
            {result ? (
              <>
                {pair && <MartPair proposal={pair} view={view} result={explanation} />}
                <div hidden={!!pair}>
                  <Differences
                    value={result.comparison}
                    view={view}
                    blocked={result.blocked}
                    select={choose}
                  />
                </div>
              </>
            ) : (
              <>
                {same && <div className="mt-warning">复查批次须不同于原批次。</div>}
                {batch && !code && (
                  <div className="mt-warning">请使用字母、数字或下划线开头的批次代码，可含点和短横线。</div>
                )}
                {next && (
                  <div className="mt-compare-plan">
                    <b>将只读查询批次 {next.scope.batch}</b>
                    <p>{next.plan.summary}</p>
                    <p>
                      {next.plan.aggregate ? '按以上分组在库内统计。' : '在沙箱内按原条件筛选并汇总。'}
                      原批次沿用已确认结果，不会重新读取。
                    </p>
                    <details>
                      <summary>查看只读 SQL</summary>
                      <pre>{next.plan.sql}</pre>
                    </details>
                  </div>
                )}
                <small>
                  仅更换同一报告日的 ETL
                  批次，用于检查加工修复前后的变化。历史报送比对请在「集市与报送联测」中进行。
                </small>
              </>
            )}
          </div>
        </Overlay>
      )}
    </div>
  )
}
