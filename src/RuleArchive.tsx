import { useState, useEffect } from 'react'
import {
  ArrowLeft,
  ArrowUpRight,
  BookCheck,
  ChevronRight,
  FileSpreadsheet,
  FileText,
  History,
  Play,
  Search,
} from 'lucide-react'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { compound, conditional } from './trigger-fields'
import { checks, type RuleLaunch } from './quality'
import {
  download,
  here,
  interval,
  type RuleProps,
  type Detail,
  type Analysis,
  type Archive,
  type Act,
  type Header,
  type Call,
  type Draft,
} from './rulebook'
import { Results } from './RuleProof'

const status = (s: string) =>
  ({
    ready: '已完成',
    running: '执行中',
    stopping: '停止中',
    queued: '排队中',
    cancelled: '已取消',
    stopped: '已停止',
    failed: '失败',
  })[s] || s
const Tag = ({ v }: { v: string }) => (
  <span
    className={
      'rb-tag ' +
      (v === '已发布' || v === '已关闭' || v === '执行'
        ? 'positive'
        : v === '待复核' || v === '待核实' || v === '人工核验'
          ? 'warn'
          : '')
    }
  >
    {v}
  </span>
)

export function Catalogue({
  db,
  call,
  act,
  open,
}: {
  db: Archive
  call: Call
  act: Act
  open: (id: string) => void
}) {
  const [q, search] = useState(''),
    [state, filter] = useState(''),
    [rows, save] = useState(db)
  useEffect(() => {
    save(db)
    filter('')
    search('')
  }, [db])
  return (
    <section className="mt-card">
      <header className="mt-card-head">
        <h2>
          <BookCheck size={17} />
          项目版本 · {rows.total}
        </h2>
        <div className="mt-opts">
          <label className="mt-search">
            <Search size={14} />
            <input
              type="search"
              placeholder="规则集、原文、表名、编制人"
              value={q}
              maxLength={80}
              onChange={(e) => search(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') act(async () => save(await call<Archive>('list', { q, state })))
              }}
            />
          </label>
          <select
            aria-label="按规则状态查找"
            value={state}
            onChange={(e) => {
              const v = e.target.value
              filter(v)
              act(async () => save(await call<Archive>('list', { q, state: v })))
            }}
          >
            <option value="">全部状态</option>
            {['草稿', '待复核', '已发布', '已停用', '已撤回', '已退回'].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
          <button
            className="secondary"
            onClick={() => act(async () => save(await call<Archive>('list', { q, state })))}
          >
            查询
          </button>
        </div>
      </header>
      {!rows.total ? (
        <p className="mt-empty">暂无符合条件的版本。编制并保存后，可在这里查看、复核和执行。</p>
      ) : (
        <div className="mt-scroll">
          <table className="mt-table">
            <thead>
              <tr>
                {['规则集与依据', '版本', '适用日期', '检查 / 用例', '编制人', '状态', ''].map((v) => (
                  <th key={v}>{v}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.items.map((r) => (
                <tr key={r.id}>
                  <td>
                    <button className="link" onClick={() => open(r.id)}>
                      {r.demo ? '[演练] ' : ''}
                      {r.title}
                    </button>
                    <small>{r.document}</small>
                    <small>{r.object}</small>
                  </td>
                  <td>R{r.revision}</td>
                  <td>{interval(r)}</td>
                  <td>
                    {r.nrules} / {r.ncases}
                  </td>
                  <td>
                    {r.author}
                    <small>{formatTime(r.created)}</small>
                  </td>
                  <td>
                    <Tag v={r.state} />
                  </td>
                  <td>
                    <button className="link" onClick={() => open(r.id)}>
                      查看
                      <ChevronRight size={14} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.total > rows.items.length && (
        <p>默认展示最近 {rows.items.length} 个版本。输入文号或表名可缩小范围。</p>
      )}
    </section>
  )
}

export function Decisions({ a, p }: { a: Analysis; p: Draft }) {
  return (
    <section className="mt-card">
      <header className="mt-card-head">
        <h2>
          <FileText size={17} />
          条款处置与依据
        </h2>
        <small>
          选取 {a.source.start} 至 {a.source.end} 段 · 全文 {a.document.total} 段
        </small>
      </header>
      <div className="mt-scroll">
        <table className="mt-table">
          <thead>
            <tr>
              {['原文定位', '处置', '检查条件', '核对依据'].map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {p.items.map((d, i) => {
              const c = a.items[i]
              return (
                <tr key={d.ref}>
                  <td>
                    <small>{here(c)}</small>
                    {c.text}
                  </td>
                  <td>
                    <Tag v={d.mode} />
                    <small>{d.ack ? '已确认' : '待确认'}</small>
                  </td>
                  <td>
                    {d.mode === '执行'
                      ? d.rules.map((r) => (
                          <div key={r.id}>
                            <strong>{r.field}</strong> {checks[r.check]?.[0]} {r.arg}
                            <small>
                              {r.id} · {r.level} · {r.skipBlank ? '跳过空值' : '含空值'}
                            </small>
                          </div>
                        ))
                      : '—'}
                  </td>
                  <td>
                    {d.reason || '—'}
                    {c.hints.alerts.map((v) => (
                      <small key={v}>{v}</small>
                    ))}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}
function Tracking({ d, props }: { d: Detail; props: RuleProps }) {
  const [id, select] = useState('')
  const s = d.runs.find((k) => k.id === id) || d.runs[0]
  if (!s)
    return (
      <div className="mt-card">
        <h2>执行与问题</h2>
        <p>暂无从本版本启动的合规校验。</p>
      </div>
    )
  const tickets = Object.values(s.tickets)
  return (
    <section className="mt-card">
      <header className="mt-card-head">
        <h2>
          <History size={17} />
          执行与问题
        </h2>
        <div className="mt-opts">
          <select value={s.id} aria-label="校验轮次" onChange={(e) => select(e.target.value)}>
            {d.runs.map((k) => (
              <option key={k.id} value={k.id}>
                {k.day} · 第 {k.revision} 轮 · {k.file} · {formatTime(k.created)}
              </option>
            ))}
          </select>
          <button className="link" onClick={() => props.test({ id: s.id })}>
            打开校验
            <ArrowUpRight size={14} />
          </button>
        </div>
      </header>
      <div className="mt-subhead">
        <strong>
          {s.demo ? '演练 · ' : ''}
          {status(s.state)}{' '}
          {s.state === 'ready'
            ? ' · ' + s.rows.toLocaleString() + ' 行 · 命中 ' + s.issues.toLocaleString() + ' 次'
            : ''}
        </strong>
        <span>
          关联 {tickets.length} 项问题 · 当前未关闭 {tickets.filter((t) => t.state !== '已关闭').length} 项
        </span>
      </div>
      {!!s.counts.length && (
        <div className="mt-scroll">
          <table className="mt-table">
            <thead>
              <tr>
                {['条款', '字段与检查', '受检', '跳过', '命中', '当前处置', '责任人', ''].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {s.counts.map((v, i) => {
                const item = s.tickets[v.id],
                  r = d.proof!.plan.rules[i],
                  c = d.proof!.trace[i],
                  condition = s.conditions?.[v.id]
                return (
                  <tr key={v.id}>
                    <td title={c.text}>
                      {c.ref}
                      <small>第 {c.line} 行</small>
                    </td>
                    <td>
                      {r.field} · {checks[r.check][0]}
                      <small>{v.id}</small>
                    </td>
                    <td>{v.checked}</td>
                    <td>
                      {v.skipped}
                      {condition ? (
                        <small
                          className={
                            condition.holds || condition.unknown || !condition.triggered ? 'rb-bad' : ''
                          }
                        >
                          未触发 {condition.inactive}{' '}
                          {compound(r.check) && <>· 例外 {condition.exempt || 0} </>}· 待核{' '}
                          {condition.unknown} · 未重验 {condition.holds}
                        </small>
                      ) : (
                        conditional(r.check) && <small className="rb-bad">旧版待复测</small>
                      )}
                    </td>
                    <td className={v.failed ? 'rb-bad' : ''}>{v.failed}</td>
                    <td>
                      {item ? (
                        <>
                          <Tag v={item.state} />
                          <small>{item.category}</small>
                        </>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td>{item?.owner || '—'}</td>
                    <td>
                      {item && (
                        <button className="link" onClick={() => props.openIssue(item.id)}>
                          打开问题
                        </button>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      <small>
        保留最近 120 次执行的入口。命中数按所选轮次统计，处置进度显示当前台账状态。清零后仍需核查修复证据。
      </small>
    </section>
  )
}
const labels: Record<string, string> = {
  approve: '复核发布',
  reject: '退回修改',
  stop: '停用版本',
  withdraw: '撤回复核',
}
export function RecordView({
  props,
  d,
  day,
  open,
  close,
  revise,
  act,
  call,
  handle,
}: {
  props: RuleProps
  d: Detail
  day: string
  open: (id: string) => void
  close: () => void
  revise: () => void
  act: Act
  call: Call
  handle: (r: Header) => Promise<void>
}) {
  const { record: r, analysis: a, plan: p, proof } = d
  const access = useAccess()
  const { can } = access
  const [date, set] = useState(day),
    [op, choose] = useState(''),
    [note, write] = useState(''),
    [confirmed, confirm] = useState(false),
    [exempt, waive] = useState(false),
    [reason, explain] = useState('')
  const available = r.state === '已发布' && !d.stale
  const ops =
    r.state === '已发布' && can('accept')
      ? ['stop']
      : r.state === '待复核'
        ? r.mine && can('analysis')
          ? access.team
            ? ['withdraw']
            : ['withdraw', 'approve']
          : !r.mine && can('accept')
            ? d.stale
              ? ['reject']
              : ['approve', 'reject']
            : []
        : []
  async function start() {
    const published = await call<RuleLaunch>('use', { book: { id: r.id, digest: r.digest, day: date } })
    props.test({ published })
  }
  const head = d.history[0]
  return (
    <>
      <div className="mt-card">
        <header className="mt-card-head">
          <div className="mt-opts">
            <button className="link" onClick={close}>
              <ArrowLeft size={14} />
              版本列表
            </button>
            <select aria-label="切换规则版本" value={r.id} onChange={(e) => open(e.target.value)}>
              {d.history.map((j) => (
                <option key={j.id} value={j.id}>
                  R{j.revision} · {j.state} · {j.author}
                </option>
              ))}
            </select>
          </div>
          <div className="mt-opts">
            {can('internal') && (
              <>
                {['excel', 'word', ...(available ? ['template'] : [])].map((k, i) => (
                  <button
                    key={k}
                    className="secondary"
                    onClick={() => act(() => download(props.project, k, r.id))}
                  >
                    {i === 1 ? <FileText size={14} /> : <FileSpreadsheet size={14} />}
                    {['核验表', '说明书', '规则清单'][i]}
                  </button>
                ))}
              </>
            )}
            {!d.stale &&
              !d.updated &&
              head.id === r.id &&
              r.state !== '待复核' &&
              can('analysis') &&
              (r.state !== '草稿' || r.mine) && (
                <button className="secondary" onClick={revise}>
                  {r.state === '草稿' ? '继续编制' : '修订版本'}
                </button>
              )}
          </div>
        </header>
        <div className="mt-subhead">
          <h2>
            {r.demo ? '合成演练 · ' : ''}
            {r.title}
            <Tag v={r.state} />
          </h2>
          <small>
            {r.author} · {formatTime(r.created)} · R{r.revision}
          </small>
        </div>
        <p>
          {r.document}　→　{r.object}
          {a.document.task && (
            <button className="link" onClick={() => props.sourceTask(a.document.task)}>
              查看发文
            </button>
          )}
        </p>
        <div className="mt-preview">
          <strong>{interval(r)}</strong>　{p.scope || '范围待确认'}
          <p>业务键　{p.keys.join(' + ') || '未配置'}</p>
          {!!proof?.manual.length && (
            <p className="rb-flag">人工核验 {proof.manual.join('、')} · 未计入自动检查结论</p>
          )}
        </div>
        {d.updated && (
          <p className="mt-caution">候选分析逻辑已有更新。保留原发布版本的执行口径，重新编制时请重新研判。</p>
        )}
        {d.stale && <p className="mt-alert">依据待核实 · {d.stale}。请按最新依据重新研判。</p>}
        <div className="mt-subhead">
          <div className="mt-opts">
            {ops.map((k) => (
              <button
                className={k === 'approve' ? 'primary' : 'secondary'}
                key={k}
                onClick={() => {
                  choose(k === op ? '' : k)
                  confirm(false)
                  write('')
                }}
              >
                {labels[k]}
              </button>
            ))}
          </div>
          {available && can('batch') && (
            <div className="mt-opts">
              <label>
                本次报告日
                <input type="date" value={date} onChange={(e) => set(e.target.value)} />
              </label>
              <button className="primary" disabled={!date} onClick={() => act(start)}>
                <Play size={14} />
                启动合规校验
              </button>
            </div>
          )}
        </div>
        {op && (
          <div className="rb-form">
            <label>
              {labels[op]}意见
              <input value={note} maxLength={500} onChange={(e) => write(e.target.value)} />
            </label>
            <label className="mt-check">
              <input type="checkbox" checked={confirmed} onChange={(e) => confirm(e.target.checked)} />
              {op === 'stop'
                ? '我已核实停用影响。此版本将禁止新开校验，历史证据与原口径复测保留。'
                : '我已核对原文、接口、适用期、测试用例和人工核验事项。'}
            </label>
            {!access.team && op === 'approve' && r.mine && (
              <>
                <label className="mt-check">
                  <input type="checkbox" checked={exempt} onChange={(e) => waive(e.target.checked)} />
                  单机个人豁免：提交人本人复核，须填写理由并留审计。
                </label>
                {exempt && (
                  <label>
                    豁免理由
                    <input
                      value={reason}
                      maxLength={200}
                      onChange={(e) => explain(e.target.value)}
                      placeholder="不少于 4 个字"
                    />
                  </label>
                )}
              </>
            )}
            <button
              className="primary"
              disabled={
                !confirmed ||
                !note.trim() ||
                (!access.team && op === 'approve' && r.mine && (!exempt || reason.trim().length < 4))
              }
              onClick={() =>
                act(async () =>
                  handle(
                    await call<Header>(op, {
                      id: r.id,
                      digest: r.digest,
                      note,
                      confirmed,
                      ...(!access.team && op === 'approve' && r.mine ? { exempt: true, reason } : {}),
                    }),
                  ),
                )
              }
            >
              确认{labels[op]}
            </button>
          </div>
        )}
        <details open={r.state === '待复核'}>
          <summary>编制与复核记录 · {d.events.length}</summary>
          {d.events.map((x, i) => (
            <p key={i}>
              {formatTime(x.created)} · {x.actor} · {x.state}　{x.note}
            </p>
          ))}
          <small>版本 SHA-256　{r.digest}</small>
          <small>原文 SHA-256　{a.document.digest}</small>
          <small>字段 SHA-256　{a.target.digest}</small>
        </details>
      </div>
      {(r.state === '已发布' || d.runs.length > 0) && <Tracking d={d} props={props} />}
      <Decisions a={a} p={p} />
      {proof && <Results plan={p} analysis={a} proof={proof} />}
    </>
  )
}
