import { useState } from 'react'
import {
  ArrowLeft,
  ArrowUpRight,
  BookOpenCheck,
  Check,
  ClipboardList,
  FileSpreadsheet,
  History,
  Search,
} from 'lucide-react'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { Pager } from './BatchRecords'
import { Delta, Grid, Mark, Totals } from './LedgerGrid'
import type { Material } from './batch'
import {
  enumerate,
  identity,
  workbook,
  type Act,
  type Call,
  type Props,
  type Detail,
  type Entry,
  type Packet,
  type Workspace,
  type Query,
} from './ledgers'

export function Archive({
  db,
  query,
  search,
  open,
}: {
  db: Workspace
  query: Query
  search: (v: Query) => void
  open: (id: string, n?: number) => void
}) {
  const [s, write] = useState(query.q || '')
  const [state, filter] = useState(query.state || '')
  function apply(v = state) {
    search({ ...query, q: s, state: v, page: 1 })
  }
  const pages = Math.ceil(db.total / 30)
  return (
    <div className="mt-card">
      <header className="mt-card-head">
        <h2>
          <ClipboardList size={16} />
          台账目录
        </h2>
        <small>
          {db.active} 期可用 · {db.pending} 期待复核 · {db.expired} 期已到期
        </small>
      </header>
      <div className="mt-subhead">
        <div>
          <label className="mt-search">
            <Search size={14} />
            <input
              type="search"
              value={s}
              maxLength={120}
              placeholder="编号、名称、日期或岗位"
              onChange={(e) => write(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') apply()
              }}
            />
          </label>
          <select
            value={state}
            aria-label="台账状态"
            onChange={(e) => {
              filter(e.target.value)
              apply(e.target.value)
            }}
          >
            <option value="">全部状态</option>
            {['可用', '已到期', ...db.states].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
          <button className="secondary" onClick={() => apply()}>
            查询
          </button>
        </div>
        {query.inquiry && (
          <button className="link" onClick={() => search({})}>
            清除关联调查筛选
          </button>
        )}
      </div>
      {db.items.length ? (
        <div className="mt-scroll">
          <table className="mt-table lg-list">
            <thead>
              <tr>
                {[
                  '名称与编号',
                  '数据日期',
                  '状态',
                  '已发布材料',
                  '登记 / 需补录',
                  '责任岗位',
                  '最近处理',
                  '',
                ].map((x) => (
                  <th key={x}>{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {db.items.map((r) => (
                <tr key={r.id}>
                  <td>
                    <button className="link" onClick={() => open(r.id)}>
                      {r.name}
                    </button>
                    <small>
                      {!!r.demo && '演练 · '}
                      {r.code} · R{r.current}
                    </small>
                  </td>
                  <td>
                    {r.date}
                    <small>{r.merged ? '快照查重' : '独立登记'}</small>
                  </td>
                  <td>
                    <Mark value={r.state} />
                    {!!r.blocked && <small>{r.blocked} 笔待核实</small>}
                  </td>
                  <td>
                    {r.live ? (
                      <>
                        <button className="link" onClick={() => open(r.id, r.live)}>
                          R{r.live}
                          {r.valid ? ' · 可用' : r.held ? ' · 暂停' : ' · 已到期'}
                        </button>
                        <small>{r.deadline} 停用</small>
                      </>
                    ) : r.state === '已发布' ? (
                      '全部已入账'
                    ) : (
                      '—'
                    )}
                  </td>
                  <td>
                    {r.size} / {r.added}
                  </td>
                  <td>{r.owner || '待指派'}</td>
                  <td>
                    {formatTime(r.updated)}
                    <small>{r.actor}</small>
                  </td>
                  <td>
                    <button className="link" onClick={() => open(r.id)}>
                      查看
                      <ArrowUpRight size={13} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="mt-empty">当前范围尚无台账</p>
      )}
      <div className="mt-subhead">
        <small>共 {db.total} 期</small>
        {pages > 1 && <Pager page={db.page} pages={pages} go={(n) => search({ ...query, page: n })} />}
      </div>
    </div>
  )
}

export function Summary({ d }: { d: Packet }) {
  const { form: f, proof: p, changes: c } = d
  return (
    <>
      <div className="mt-card">
        <div className="mt-subhead">
          <h2>
            {f.name} · {f.code}
          </h2>
          <span className="lg-bit">
            {f.demo ? '演练 · ' : ''}
            {f.date}
          </span>
        </div>
        <div className="lg-info">
          {[
            ['责任岗位', f.owner],
            ['补录依据', f.purpose],
            ['覆盖范围', f.scope],
            ['退出机制', f.exit],
            ['停止使用日', f.expires],
            ['取数定义', f.origin ? f.origin.label + ' · V' + f.origin.version : '自定义或系统快照'],
            [
              '系统快照',
              p.source ? p.source.name + ' · SHA-256　' + p.source.sha : '未与系统明细核对，须单独使用',
            ],
            ...(c.previous && c.previous.sha !== p.source?.sha
              ? [['上版快照', c.previous.name + ' · SHA-256　' + c.previous.sha]]
              : []),
          ].map(([l, v]) => (
            <div key={l}>
              <small>{l}</small>
              <span>{v || '未登记'}</span>
            </div>
          ))}
        </div>
        <details>
          <summary>业务键与字段约定 · {f.columns.length} 列</summary>
          <div className="mt-scroll">
            <table className="mt-table">
              <thead>
                <tr>
                  {['字段', '含义', '业务键', '必填', '类型', '长度', '单位与允许值'].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {f.columns.map((x) => (
                  <tr key={x.field}>
                    <td>{x.field}</td>
                    <td>{x.label}</td>
                    <td>{x.key ? '是' : '—'}</td>
                    <td>{x.required ? '是' : '否'}</td>
                    <td>
                      {x.kind}
                      {['金额', '小数'].includes(x.kind) ? ' · ' + x.scale + ' 位小数' : ''}
                    </td>
                    <td>{x.length}</td>
                    <td>{x.unit || x.options.join('、')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
        <details>
          <summary>
            {c.version ? '对比已发布 R' + c.version : '初次登记'} · {enumerate(c.counts) || '记录无变化'}
            {!!c.fields?.length && ' · ' + c.fields.length + ' 处范围变更'}
          </summary>
          <Delta changes={c} rows={d.rows} />
        </details>
      </div>
    </>
  )
}

export function Confirm({
  action,
  blocked,
  done,
  hint,
}: {
  action: string
  blocked?: boolean
  done: (v: { note: string; receipt: string; confirmed: true }) => void
  hint: string
}) {
  const [note, write] = useState(''),
    [receipt, enter] = useState(''),
    [yes, agree] = useState(false)
  const requireReceipt = action === '复核发布' || action === '停用台账'
  return (
    <div className="mt-card lg-confirm">
      <h3>{action}</h3>
      <p>{hint}</p>
      <label>
        处理意见
        <textarea
          value={note}
          maxLength={1200}
          rows={2}
          placeholder="填写核实范围与经办意见"
          onChange={(e) => {
            write(e.target.value)
            agree(false)
          }}
        />
      </label>
      {requireReceipt && (
        <label>
          复核凭据
          <input
            value={receipt}
            maxLength={240}
            placeholder="审批记录、确认单编号或存放位置"
            onChange={(e) => {
              enter(e.target.value)
              agree(false)
            }}
          />
        </label>
      )}
      <label className="mt-check">
        <input type="checkbox" checked={yes} onChange={(e) => agree(e.target.checked)} />
        已核实本期范围、业务键、凭据、冲突和生效条件。
      </label>
      <button
        className="primary"
        disabled={!yes || !note.trim() || !!blocked || (requireReceipt && !receipt.trim())}
        onClick={() => done({ note, receipt, confirmed: true })}
      >
        <Check size={15} />
        确认{action}
      </button>
    </div>
  )
}

const labels: Record<string, string> = {
  withdraw: '撤回申请',
  reject: '退回修改',
  approve: '复核发布',
  stop: '停用台账',
}
const hints: Record<string, string> = {
  withdraw: '撤回会保留已提交版本，可在核实后重新提交。',
  reject: '请注明具体行、字段和待补齐的凭据。',
  stop: '本期台账停止使用，不能再修订或用于新测试。若已有发布版本也会一并停用，历史依据保留。',
  approve: '将再次查重，仅对未入账的有效数据生成项目材料。不会改写原始数据或向客户系统写入。',
}
type Review = {
  d: Detail
  props: Props
  act: Act
  call: Call
  close: () => void
  open: (id: string, n?: number) => void
  revise: (copy: boolean) => void
  finish: (r: Entry) => Promise<void>
}
export function Review({ d, props, act, call, close, open, revise, finish }: Review) {
  const { can, team } = useAccess()
  const { record: r, event: e, form: f, revision: n } = d
  const now = n === r.current,
    active = n === r.live && r.valid
  const [action, choose] = useState('')
  const approve = can('accept') && d.independent
  const editor = can('batch')
  const actions =
    !now || r.state === '已停用'
      ? []
      : [
          ...(r.state === '待复核' ? (approve ? ['approve', 'reject'] : []) : []),
          ...(r.state === '待复核' && editor && r.mine ? ['withdraw'] : []),
          ...(approve ? ['stop'] : []),
        ]
  function launch(mode: string) {
    act(async () => {
      const a = await call<{ material: Material; parent: string }>('launch', { id: r.id, revision: n })
      if (mode === 'quality') {
        props.quality(a.material)
        return
      }
      if (mode === 'retest' && !a.parent)
        throw Error('原批次暂不可复测，请先核查调查进度或在交付批次查看最新版本。')
      props.batch(
        { left: a.material, date: f.date, name: (f.name + ' · 核对').slice(0, 80), extractId: '' },
        mode === 'retest' ? a.parent : undefined,
      )
    })
  }
  return (
    <>
      <div className="mt-card">
        <div className="mt-card-head">
          <div>
            <button className="link" onClick={close}>
              <ArrowLeft size={14} />
              台账目录
            </button>
            <select aria-label="台账版本" value={n} onChange={(evt) => open(r.id, Number(evt.target.value))}>
              {d.history.map((v) => (
                <option key={v.revision} value={v.revision}>
                  R{v.revision} · {v.state} · {v.actor}
                </option>
              ))}
            </select>
            <Mark value={e.state} />
          </div>
          <div>
            {can('internal') && (
              <button
                className="secondary"
                onClick={() => act(() => workbook(props.project, 'excel', { id: r.id, revision: n }))}
              >
                <FileSpreadsheet size={14} />
                台账底稿
              </button>
            )}
            {editor && e.state === '已发布' && (
              <button className="secondary" onClick={() => revise(true)}>
                复用到新一期
              </button>
            )}
            {now && editor && !['待复核', '已停用'].includes(r.state) && (r.state === '已发布' || r.mine) && (
              <button className="primary" onClick={() => revise(false)}>
                {r.state === '已发布' ? '修订台账' : '继续编制'}
              </button>
            )}
          </div>
        </div>
        <div className="mt-subhead">
          <small>
            {formatTime(e.created)}　{e.actor} · {e.note || '草稿'}
            {e.receipt ? ' · ' + e.receipt : ''}
          </small>
          {f.inquiry && (
            <button className="link" onClick={() => props.investigate(f.inquiry!.id)}>
              返回差异调查
              <ArrowUpRight size={13} />
            </button>
          )}
        </div>
        {!now && (
          <p className="mt-caution">
            正在查看历史版本，当前进度为 R{r.current} · {r.state}。
          </p>
        )}
        {r.live > 0 && n !== r.live && r.valid && (
          <button className="link" onClick={() => open(r.id, r.live)}>
            打开仍可使用的 R{r.live} 版材料
          </button>
        )}
        {!!r.held && <p className="mt-caution">请先核实关联调查。仅在缺口已复核时可发布或使用其台账材料。</p>}
        {d.material && (
          <div className="lg-suggest">
            <div className="mt-subhead">
              <b>{d.material.name}</b>
              <Mark value={active ? '本期可用' : '仅供追溯'} />
            </div>
            <small>SHA-256　{d.material.sha}</small>
            {active && editor && (
              <div className="mt-opts">
                {r.inquiry && f.source && (
                  <button className="primary" onClick={() => launch('retest')}>
                    复测原批次
                    <ArrowUpRight size={14} />
                  </button>
                )}
                <button className="secondary" onClick={() => launch('quality')}>
                  单表测试
                </button>
                <button className="secondary" onClick={() => launch('batch')}>
                  新建核对
                </button>
              </div>
            )}
          </div>
        )}
        {e.state === '已发布' && !d.material && (
          <p className="lg-explain">
            全部有效记录均已在系统中核实，本次没有新增材料。可直接使用系统原始快照。
          </p>
        )}
        {!!actions.length && (
          <div className="mt-subhead">
            <small>处理本期台账</small>
            <div>
              {actions.map((k) => (
                <button
                  key={k}
                  className={k === 'approve' ? 'primary' : 'secondary'}
                  onClick={() => {
                    choose(k === action ? '' : k)
                    if (k !== action)
                      requestAnimationFrame(() =>
                        document.querySelector('.lg-desk .lg-confirm')?.scrollIntoView({ block: 'center' }),
                      )
                  }}
                >
                  {labels[k]}
                </button>
              ))}
            </div>
          </div>
        )}
        {r.state === '待复核' && team && !d.independent && (
          <p className="mt-caution">请由未参与本台账编制的授权成员独立复核。</p>
        )}
      </div>
      <Totals proof={d.proof} />
      <Summary d={d} />
      <Grid value={d} />
      {action && (
        <Confirm
          key={action}
          action={labels[action]}
          hint={hints[action]}
          done={(args) => act(async () => finish(await call<Entry>(action, { ...identity(r), ...args })))}
        />
      )}
      <div className="mt-card">
        <h2>
          <History size={16} /> 经办记录
        </h2>
        <div className="lg-events">
          {d.history.map((v) => (
            <div key={v.revision}>
              <button className="link" onClick={() => open(r.id, v.revision)}>
                R{v.revision} · {v.state}
              </button>
              <span>
                {v.actor} · {formatTime(v.created)}
              </span>
              <span>
                {v.note || '保存草稿'}
                {v.receipt ? '　' + v.receipt : ''}
              </span>
              <code title={v.digest}>{v.digest.slice(0, 12)}</code>
            </div>
          ))}
        </div>
        <details>
          <summary>
            <BookOpenCheck size={14} /> 版本摘要
          </summary>
          <p>SHA-256　{e.digest}</p>
        </details>
      </div>
    </>
  )
}
