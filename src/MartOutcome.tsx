import { useState } from 'react'
import {
  ArrowLeft,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Download,
  FileJson,
  FileSpreadsheet,
  Layers,
  RotateCcw,
  Search,
  TicketCheck,
} from 'lucide-react'
import { useAccess } from './Access'
import MartBreakdown from './MartBreakdown'
import {
  decimal,
  display,
  exportResult,
  modes,
  num,
  scopeLabel,
  stages,
  type Do,
  type Request,
  type Result,
  type Trace,
  type Breakdown,
} from './mart'

type Props = {
  project: string
  data: Result
  act: Do
  request: Request
  back: () => void
  visit: (id: string) => void
  reuse: () => void
  split: (orgs: string[]) => void
  changed: () => void
}
function Evidence({
  item,
  data,
  project,
  request,
  act,
  visit,
  reload,
  changed,
}: Pick<Props, 'project' | 'data' | 'act' | 'request' | 'visit' | 'changed'> & {
  item: Trace
  reload: () => Promise<void>
}) {
  const { can } = useAccess()
  const [form, toggle] = useState(false)
  const [category, choose] = useState('数据问题')
  const [owner, name] = useState('')
  const [note, annotate] = useState('')
  const ticket = data.tickets[item.group]
  const run = data.run
  const submit = () =>
    act('登记项目问题', async () => {
      await request('ticket', {
        project,
        id: run.id,
        group: item.group,
        digest: run.digest,
        category,
        owner,
        note,
        confirmed: true,
      })
      toggle(false)
      changed()
      await reload()
    })
  return (
    <div className="mt-evidence">
      <div className="mt-heading">
        <h3>
          {item.key || '范围待核'}
          <span className="mt-pill warn">{item.hits} 项</span>
        </h3>
        <div className="mt-line">
          {ticket && (
            <button className="link" onClick={() => visit(ticket.id)}>
              {ticket.owner} · {ticket.status}
              <ChevronRight size={14} />
            </button>
          )}
          {!run.demo && !data.overflow && can('issue') && ticket?.last !== run.id && (
            <button className="secondary" onClick={() => toggle(!form)}>
              <TicketCheck size={15} />
              {ticket ? '追加复测记录' : '转为项目问题'}
            </button>
          )}
        </div>
      </div>
      {form && (
        <div className="mt-rule-area">
          <small>
            同一口径与业务键共用一张问题单。金额和原始业务键留在联测底稿，请勿在备注中填写客户信息。
          </small>
          <div className="mt-grid">
            {!ticket && (
              <>
                <label>
                  问题分类
                  <select value={category} onChange={(e) => choose(e.target.value)}>
                    {['数据问题', '口径问题', '实施问题', '产品问题'].map((s) => (
                      <option key={s}>{s}</option>
                    ))}
                  </select>
                </label>
                <label>
                  责任人
                  <input
                    value={owner}
                    maxLength={40}
                    onChange={(e) => name(e.target.value)}
                    placeholder="待分派"
                  />
                </label>
              </>
            )}
            <label>
              复核备注
              <input
                value={note}
                onChange={(e) => annotate(e.target.value)}
                maxLength={600}
                placeholder="记录待核口径"
              />
            </label>
            <button className="primary" onClick={submit}>
              确认登记
            </button>
            <button className="link" onClick={() => toggle(false)}>
              取消
            </button>
          </div>
        </div>
      )}
      <p className="mt-recommend">
        <b>建议先查 · {stages[item.first]}</b>
        {item.advice}
      </p>
      {item.rows.length > 0 && (
        <div className="mt-table">
          <table>
            <thead>
              <tr>
                <th>沿途取值</th>
                <th>金额（元）或笔数</th>
                <th>相关属性</th>
              </tr>
            </thead>
            <tbody>
              {item.rows.map((x, i) => (
                <tr key={i}>
                  <td>{x.ref}</td>
                  <td className="mt-number">{decimal(x.value)}</td>
                  <td>
                    {Object.entries(x.fields)
                      .map(([k, v]) => k + ' ' + display(v))
                      .join(' · ') || '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {item.additional > 0 && <small>另有 {num(item.additional)} 条同键记录未列入底稿，需核对重复范围。</small>}
      <div className="mt-findings">
        {item.issues.map((x, i) => (
          <article key={i}>
            <div>
              <span className={'mt-pill ' + (x.level === '阻断' ? 'bad' : 'warn')}>{stages[x.stage]}</span>
              <strong>{x.field}</strong>
              <span>{x.reason}</span>
            </div>
            {(x.expected !== '' || x.actual !== '') && (
              <div className="mt-compare">
                <span>
                  预期 <b>{display(x.expected)}</b>
                </span>
                <span>
                  实际 <b>{display(x.actual)}</b>
                </span>
                {x.delta !== '' && (
                  <span>
                    差额 <b className="mt-bad">{decimal(x.delta)}</b>
                  </span>
                )}
              </div>
            )}
            <small>
              {x.check}　{x.ref}
            </small>
          </article>
        ))}
      </div>
      {item.hits > item.issues.length && (
        <small>已显示前 {item.issues.length} 项，请下载底稿查看全部。</small>
      )}
    </div>
  )
}

export default function MartOutcome(props: Props) {
  const { project, data: base, act, request, back, reuse, split } = props
  const { can } = useAccess()
  const [updated, show] = useState<Result>()
  const data = updated || base
  const { run } = data
  const [tab, set] = useState('issues')
  const [group, focus] = useState('')
  const [stage, filter] = useState('')
  const [text, type] = useState('')
  const [q, search] = useState('')
  const [detail, inspect] = useState<{ metric: number; rows: Breakdown[] }>()
  const explain = (metric: number) =>
    act('按业务键复核差额', async () => {
      const rows = await request<Breakdown[]>('breakdown', { id: run.id, metric, digest: run.digest })
      if (!rows.length) throw Error('本次未接入独立的对照明细')
      inspect({ metric, rows })
    })
  const item = data.items.find((t) => t.group === group) || data.items[0]
  const load = async (page: number, s: string, key: string) => {
    const next = await request<Result>('result', { id: run.id, page, stage: s, q: key })
    show(next)
    filter(s)
    search(key)
  }
  const go = (page: number, s = stage, key = q) =>
    act('筛选联测证据', async () => {
      await load(page, s, key)
      focus('')
      set('issues')
    })
  const download = (json: boolean) => act('导出内部底稿', () => exportResult(project, run.id, json))
  const changes = Object.entries(data.changes)
  return (
    <div className="mt-content">
      <div className="mt-heading">
        <button className="link" onClick={back}>
          <ArrowLeft size={15} />
          联测方案
        </button>
        <div className="mt-line">
          {can('batch') && (
            <button className="secondary" onClick={reuse}>
              <RotateCcw size={15} />
              按此口径复测
            </button>
          )}
          <button className="secondary" onClick={() => download(true)}>
            <FileJson size={15} />
            JSON
          </button>
          <button className="primary" onClick={() => download(false)}>
            <Download size={15} />
            下载联测底稿
          </button>
        </div>
      </div>
      <div className="mt-heading mt-run-head">
        <div>
          <h2>
            {run.name}
            {run.demo && <span className="mt-pill">合成演练</span>}
          </h2>
          <small>
            {modes[run.mode]}　{scopeLabel(data.draft.scope)}　{run.actor}
          </small>
        </div>
        <div className="mt-score">
          <span>
            <b>{num(run.groups)}</b>组待核
          </span>
          <span>
            <b>{num(run.issues)}</b>
            {data.overflow ? '项抽样' : '项异常'}
          </span>
          <span>
            <b>{num(data.books)}</b>版制度依据
          </span>
        </div>
      </div>
      <div className="mt-stage-list">
        {data.stages.map((s) => (
          <button
            key={s.id}
            className={(s.issues ? 'has ' : '') + (stage === s.id ? 'on' : '')}
            aria-pressed={stage === s.id}
            onClick={() => go(1, stage === s.id ? '' : s.id)}
          >
            <span>{s.title}</span>
            <strong>{s.issues ? num(s.issues) + ' 项' : s.state}</strong>
            <small>
              {num(s.rows)} {['source', 'mart', 'report', 'wire'].includes(s.id) ? '行' : '个键'}
            </small>
          </button>
        ))}
      </div>
      {data.overflow && (
        <div className="mt-warning" role="status">
          <strong>本轮只保存了抽样，不能作为完整联测结论。</strong>
          <span>
            已保存 {num(data.overflow.saved)} 项抽样，另有 {num(data.overflow.extra)} 项未写入明细
            {data.overflow.traces ? `，另有 ${num(data.overflow.traces)} 条沿途取值未写入` : ''}
            。各阶段计数仍保留。
          </span>
          {can('batch') && data.overflow.splits.length > 0 && (
            <div className="mt-line">
              {data.overflow.splits.map((orgs) => (
                <button key={orgs.join(',')} className="secondary" onClick={() => split(orgs)}>
                  按机构 {orgs.join('、')} 续跑
                </button>
              ))}
            </div>
          )}
          {data.overflow.splits.length === 0 && <span>当前仅一家机构，请缩小规则或批次后重跑。</span>}
        </div>
      )}
      {run.parent && (
        <div className="mt-note">
          同口径复测　{changes.map(([label, n]) => label + ' ' + n + ' 组').join('　')}
          。未再检出的异常仍需复核覆盖范围。
        </div>
      )}
      <div className="mt-nav">
        {[
          ['issues', '差异归因'],
          ['metrics', '指标复算'],
          ['checks', '规则执行'],
          ['proof', '取数凭据'],
        ].map(([k, v]) => (
          <button key={k} className={k === tab ? 'on' : ''} onClick={() => set(k)}>
            {v}
          </button>
        ))}
      </div>
      {tab === 'issues' && (
        <>
          <div className="mt-heading">
            <form
              className="mt-search"
              onSubmit={(e) => {
                e.preventDefault()
                go(1, stage, text)
              }}
            >
              <Search size={15} />
              <input
                aria-label="筛选业务键"
                value={text}
                placeholder="搜索业务键或证据组号"
                onChange={(e) => type(e.target.value)}
              />
              <button className="link">筛选</button>
            </form>
            <div className="mt-line">
              {(q || stage) && (
                <button
                  className="link"
                  onClick={() => {
                    type('')
                    go(1, '', '')
                  }}
                >
                  {stage ? stages[stage] : '搜索'} · 清除筛选
                </button>
              )}
              <small>{num(data.total)} 组</small>
              {data.total > 30 && (
                <>
                  <button disabled={data.page === 1} onClick={() => go(data.page - 1)} aria-label="上一页">
                    <ChevronLeft size={15} />
                  </button>
                  {data.page}
                  <button
                    disabled={data.page * 30 >= data.total}
                    onClick={() => go(data.page + 1)}
                    aria-label="下一页"
                  >
                    <ChevronRight size={15} />
                  </button>
                </>
              )}
            </div>
          </div>
          {item ? (
            <div className="mt-detail">
              <div className="mt-groups">
                {data.items.map((t) => (
                  <button key={t.group} className={t === item ? 'on' : ''} onClick={() => focus(t.group)}>
                    <strong>{t.key || '范围待核'}</strong>
                    <small>
                      {stages[t.first]} · {t.hits} 项 · {t.change}
                    </small>
                  </button>
                ))}
              </div>
              <Evidence
                {...props}
                data={data}
                key={item.group}
                item={item}
                reload={() => load(data.page, stage, q)}
              />
            </div>
          ) : (
            <div className="mt-empty">
              <CheckCircle2 size={23} />
              {run.groups ? '筛选范围内暂无相关异常' : '在已执行的检查中未检出异常'}
            </div>
          )}
          {data.absent.length > 0 && (
            <details>
              <summary>本轮未检出的业务键（最多展示 120 组）</summary>
              <div className="mt-tags">
                {data.absent.map((t) => (
                  <span key={t.group}>
                    {t.key} · 上轮 {t.hits} 项
                  </span>
                ))}
              </div>
            </details>
          )}
        </>
      )}
      {tab === 'metrics' && detail && (
        <MartBreakdown
          key={detail.metric}
          data={data}
          result={detail}
          back={() => inspect(undefined)}
          visit={(key) => {
            type(key)
            go(1, '', key)
          }}
        />
      )}
      {tab === 'metrics' && !detail && (
        <>
          <div className="mt-heading">
            <h3>
              <FileSpreadsheet size={17} />
              逐机构、逐币种复算
            </h3>
            <small>金额按元列示，差额均从本次报送值扣减对照值。</small>
          </div>
          <div className="mt-table">
            <table>
              <thead>
                <tr>
                  {[
                    '机构',
                    '币种',
                    '指标',
                    '纳入笔数',
                    '集市复算',
                    '本次指标',
                    '本次减复算',
                    ...(run.mode === 'history' ? ['历史指标', '本次减历史'] : []),
                    '逐笔核对',
                  ].map((s) => (
                    <th key={s}>{s}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.metrics.map((m, i) => (
                  <tr key={i}>
                    <td>{m.org}</td>
                    <td>{m.currency}</td>
                    <td>
                      {m.name}
                      <small>
                        {m.code} · {m.method === 'sum' ? '金额' : '笔数'}
                      </small>
                    </td>
                    <td>{m.rows}</td>
                    <td>
                      {decimal(m.expected)}
                      <small>{m.basis}</small>
                    </td>
                    <td>{decimal(m.actual)}</td>
                    <td className={Number(m.delta) ? 'mt-bad' : ''}>{decimal(m.delta) || '待核'}</td>
                    {run.mode === 'history' && (
                      <>
                        <td>{decimal(m.history)}</td>
                        <td className={Number(m.historyDelta) ? 'mt-bad' : ''}>
                          {decimal(m.historyDelta) || '待核'}
                        </td>
                      </>
                    )}
                    <td>
                      {m.explain ? (
                        <button className="link" onClick={() => explain(i)}>
                          拆解差额
                        </button>
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!data.metrics.length && <p>本次无可复算指标，请核对输出层和集市范围。</p>}
          </div>
          {data.metricCount > data.metrics.length && (
            <small>前 300 行，共 {num(data.metricCount)} 行，其余见联测底稿。</small>
          )}
        </>
      )}
      {tab === 'checks' && (
        <>
          <h3>规则执行明细</h3>
          <div className="mt-table">
            <table>
              <thead>
                <tr>
                  {['视图 / 规则集', '规则', '物理列', '说明', '检查', '跳过', '异常'].map((s) => (
                    <th key={s}>{s}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {[...data.counts]
                  .sort((a, b) => b.failed - a.failed)
                  .map((r, i) => (
                    <tr key={i}>
                      <td>
                        {r.view}
                        <small>{r.group}</small>
                      </td>
                      <td>
                        {r.code}
                        <small>
                          {r.level} · {r.check}
                        </small>
                      </td>
                      <td>
                        {r.field}
                        {r.field !== r.logical && <small>制度列 {r.logical}</small>}
                      </td>
                      <td>
                        {r.message}
                        <small>{r.arg}</small>
                        {r.citation && <small>{r.citation}</small>}
                      </td>
                      <td>{num(r.checked)}</td>
                      <td>{num(r.skipped)}</td>
                      <td className={r.failed ? 'mt-bad' : ''}>{r.failed}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
          <small>
            共 {num(data.ruleCount)} 条逐行或唯一性规则，最多展示 800
            条。跨层对比及采集字节检查详见异常底稿。
          </small>
        </>
      )}
      {tab === 'proof' && (
        <>
          <h3>
            <Layers size={16} />
            批次取数指纹
          </h3>
          <div className="mt-table">
            <table>
              <thead>
                <tr>
                  <th>来源</th>
                  <th>记录数</th>
                  <th>机构、币种、合计（元）</th>
                  <th>SHA-256</th>
                </tr>
              </thead>
              <tbody>
                {data.inputs.map((s, i) => (
                  <tr key={i}>
                    <td>{s.label}</td>
                    <td>{num(s.rows)}</td>
                    <td>
                      {s.totals.map((t, j) => (
                        <div key={j}>
                          {t.org} · {t.currency} · {decimal(t.amount)}（{num(t.rows)} 笔）
                        </div>
                      ))}
                      {s.totalGroups > 60 && '更多分组见底稿'}
                    </td>
                    <td>
                      <code>{s.digest}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <small>
            原始合计包含重复记录，用于控制核对。联测编号 {run.id}　结果指纹 {run.digest}
          </small>
        </>
      )}
      <div className="mt-disclaimer">
        {data.events.map((s) => (
          <small key={s}>{s}</small>
        ))}
        {run.demo && <small>合成演练不会创建项目任务或问题单。</small>}
      </div>
    </div>
  )
}
