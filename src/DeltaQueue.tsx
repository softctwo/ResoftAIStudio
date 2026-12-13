import { useState } from 'react'
import { usePage } from './delta-page'
import { PairPicker, PairValue, type Transition } from './DeltaPairs'
import { ArrowLeft, ArrowRight, ArrowUpRight, ListChecks, RefreshCw, Search, Sparkles } from 'lucide-react'
import { Spinner } from './common'
import { Pager } from './BatchRecords'
import { count, amount, keyLabel, type Batch } from './batch'
import type { Scope, Call } from './deltas'
import './delta-queue.css'

type Context = {
  call: Call
  run: Batch
  view: string
  start: (scope: Scope) => void
  open: (id: string) => void
}
type Progress = { total: number; todo: number; active: number; verified: number }
type Group = Progress & {
  stamp: string
  reason: string
  change: string
  fields: [string, string][]
  rules: string[]
  tags: string[]
  higher: number
  lower: number
  equal: number
  blocked: number
}
type Summary = Progress & { bundles: number; grain: string; removed: number; items: Group[] }
type Focus = { kind: 'rule' | 'wire' | 'g' | 'fields'; left?: string; right?: string; rule?: string }
type Sample = {
  left: string
  right: string
  ll: number
  rl: number | null
  lv?: string | null
  rv?: string | null
}
type Row = {
  evidence?: Sample
  k: string
  key: string[]
  group: string[]
  lv: string | null
  rv: string | null
  delta: string | null
  direction: number
  lc: number
  rc: number
  case?: { id: string; state: string; title: string; high: boolean }
}
type Items = { focus?: Focus; total: number; pattern: Group; items: Row[]; keys: string[] }
const states = { all: '全部进度', todo: '未登记', active: '处理中', verified: '已验证' }
const directions = { higher: '本次高', lower: '本次低', equal: '金额相同', blocked: '未算金额差' } as const
const size = 12

function request({ run, view }: Context) {
  return { run: run.id, sha: run.sha, view }
}
function Status({ status, change, label }: { status: string; change: (s: string) => void; label: string }) {
  return (
    <select aria-label={label} value={status} onChange={(e) => change(e.target.value)}>
      {Object.entries(states).map(([k, n]) => (
        <option key={k} value={k}>
          {n}
        </option>
      ))}
    </select>
  )
}
function ResultWait({ message, retry }: { message?: string; retry: () => void }) {
  return message ? (
    <div className="mt-alert" role="alert">
      {message}　
      <button className="link" onClick={retry}>
        重试
      </button>
    </div>
  ) : (
    <Spinner />
  )
}
function Distribution({ g }: { g: Group }) {
  return (
    <div className="dq-direction">
      {(Object.keys(directions) as (keyof typeof directions)[])
        .filter((v) => !!g[v])
        .map((d) => (
          <span key={d} className={d}>
            {directions[d]} <b>{count(g[d])}</b>
          </span>
        ))}
    </div>
  )
}
function Descriptor({ g, full = false }: { g: Group; full?: boolean }) {
  const labels = [...g.fields.map(([f, r]) => (full ? f + ' · ' + r : f)), ...g.rules.map((v) => '规则 ' + v)]
  const visible = g.tags.filter(
    (t) => !g.fields.some(([f, r]) => t === f + ' · ' + r || t === f + ' 取值不同') && !t.startsWith('另有 '),
  )
  labels.push(...visible)
  return (
    <div className="dq-name">
      <strong>{g.reason}</strong> <span>{g.change}</span>
      {labels.length > 0 && (
        <small title={labels.join(' / ')}>
          {(full ? labels : labels.slice(0, 3)).join(' / ')}
          {!full && labels.length > 3 && ' 等 ' + labels.length + ' 项'}
        </small>
      )}
    </div>
  )
}
function ProgressBar({ g }: { g: Progress }) {
  return (
    <div className="dq-progress">
      <div aria-hidden="true">
        <i style={{ width: (100 * g.todo) / g.total + '%' }} />
        <i style={{ width: (100 * g.active) / g.total + '%' }} />
        <i style={{ width: (100 * g.verified) / g.total + '%' }} />
      </div>
      <small>
        未登记 <b>{count(g.todo)}</b>　处理 {count(g.active)}　验证 {count(g.verified)}
      </small>
    </div>
  )
}
function Values({ v, rule }: { v: Sample; rule: boolean }) {
  return (
    <details className="dq-values">
      <summary title={JSON.stringify(v.left) + ' / ' + JSON.stringify(v.right)}>
        <code>{JSON.stringify(v.left)}</code>
        <span> / </span>
        <code>{JSON.stringify(v.right)}</code>
      </summary>
      <small>
        {rule ? '首个命中值摘录' : '本次原值'} · 位置 {v.ll}　{JSON.stringify(v.left)}
      </small>
      <small>
        {rule ? '预期摘录' : '基准原值 · 位置 ' + v.rl}　{JSON.stringify(v.right)}
      </small>
      {v.lv !== undefined && (
        <small>
          比较值　{v.lv === null ? '无效' : JSON.stringify(v.lv)} /{' '}
          {v.rv === null ? '无效' : JSON.stringify(v.rv)}
        </small>
      )}
    </details>
  )
}
function Members({
  ctx,
  group,
  leave,
  status,
}: {
  ctx: Context
  group: Group
  leave: () => void
  status: string
}) {
  const [filters, set] = useState({
    direction: '',
    state: status !== 'all' ? status : group.todo ? 'todo' : 'all',
    page: 1,
  })
  const [focus, inspect] = useState(0)
  const [matrix, show] = useState(false)
  const [pair, narrow] = useState<Transition>()
  const [picked, choose] = useState<string[]>([])
  const [limit, change] = useState(100)
  const [busy, block] = useState(false)
  const [warning, warn] = useState('')
  const { run, call } = ctx
  const body = { ...request(ctx), pattern: group.stamp, ...filters, size, focus, pair }
  const { value: data, error, retry } = usePage<Items>(call, 'patternRows', body)
  const g = data?.pattern || group
  const choices = [...g.fields.map(([f, t]) => f + ' · ' + t), ...g.rules.map((r) => '规则 ' + r)]
  const reset = (patch: Partial<typeof filters>) => {
    choose([])
    warn('')
    set({ ...filters, ...patch, page: 1 })
  }
  async function pick() {
    block(true)
    warn('')
    try {
      const out = await call<Items>('patternRows', { ...body, pick: limit })
      if (out.pattern.stamp !== g.stamp) throw Error('分组已变化，请刷新后重试')
      choose(out.keys)
      if (!out.keys.length) warn('目前已无可选记录，请核对登记进度。')
      set({ ...filters, page: 1 })
      retry()
    } catch (e) {
      warn((e as Error).message)
    } finally {
      block(false)
    }
  }
  const editable = !run.reviewed
  const range = [
    states[filters.state as keyof typeof states],
    directions[filters.direction as keyof typeof directions] || '全部方向',
  ].join(' · ')
  const removePair = () => {
    narrow(undefined)
    reset({})
  }
  if (matrix)
    return (
      <PairPicker
        call={call}
        title={choices[focus]}
        scope={range}
        body={body}
        choose={(item) => {
          if (item) {
            narrow(item)
            reset({})
          }
          show(false)
        }}
      />
    )
  return (
    <section className="dq-group">
      <div className="dq-facts">
        <button className="link" disabled={busy} onClick={leave}>
          <ArrowLeft size={14} />
          全部分组
        </button>
        <Descriptor g={g} full />
        <Distribution g={g} />
        <ProgressBar g={g} />
      </div>
      {g.reason === '已移除' && (
        <p className="mt-caution">本轮两边都找不到这些键，请核实移除依据。不能据此认定修复。</p>
      )}
      <div className="mt-subhead">
        <div className="mt-opts">
          {busy ? (
            <Spinner />
          ) : (
            <>
              <Status label="组内登记状态" status={filters.state} change={(state) => reset({ state })} />
              <select
                aria-label="金额比较方向"
                value={filters.direction}
                onChange={(e) => reset({ direction: e.target.value })}
              >
                <option value="">全部方向</option>
                {Object.entries(directions).map(([k, t]) => (
                  <option key={k} value={k}>
                    {t}
                  </option>
                ))}
              </select>
              {editable && filters.state === 'todo' && !picked.length && (
                <>
                  <select
                    aria-label="分批选取上限"
                    value={limit}
                    onChange={(e) => change(Number(e.target.value))}
                  >
                    {[10, 30, 100, 300].map((n) => (
                      <option key={n} value={n}>
                        前 {n} 项
                      </option>
                    ))}
                  </select>
                  <button className="secondary" onClick={pick} disabled={busy || !data?.total}>
                    <ListChecks size={15} />
                    选取未登记项
                  </button>
                </>
              )}
            </>
          )}
        </div>
        <div className="mt-opts">
          {!!picked.length && (
            <button className="link" onClick={() => choose([])}>
              清空已选
            </button>
          )}
          {editable && (
            <button
              className="primary"
              disabled={!data || busy || !picked.length}
              onClick={() => ctx.start({ run: run.id, view: ctx.view, keys: picked })}
            >
              <Sparkles size={14} />
              研判所选 {picked.length} 项
            </button>
          )}
        </div>
      </div>
      {!!choices.length && (
        <div className="dq-focus">
          <label>核对列</label>
          <select
            aria-label="组内核对列"
            value={focus}
            disabled={busy || !!pair}
            onChange={(e) => inspect(Number(e.target.value))}
          >
            {choices.map((c, i) => (
              <option value={i} key={i}>
                {c}
              </option>
            ))}
          </select>
          {data?.focus && data.focus.kind !== 'rule' && !pair && (
            <button
              className="secondary"
              disabled={busy || !!picked.length || !data.total}
              title={picked.length ? '请先清空已选项' : ''}
              onClick={() => show(true)}
            >
              查看取值分布
            </button>
          )}
          {data?.focus && (
            <small>
              {data.focus.kind === 'rule'
                ? '仅展示当前业务键首个命中行的摘录'
                : '本次 ' + data.focus.left + ' / 基准 ' + data.focus.right}
              　·　展开取值可查{data.focus.kind === 'wire' ? '文件记录号与比较值' : '底稿位置'}。
              {!pair && (picked.length ? '清空已选后可查看分布。' : '切换核对列保留选择。')}
            </small>
          )}
        </div>
      )}
      {!!pair && (
        <div className="dp-applied">
          <span>
            仅看基准 <PairValue v={pair.right} />
          </span>
          <span>
            本次 <PairValue v={pair.left} />
          </span>
          {data && <strong>{count(data.total)} 项</strong>}
          <button
            className="link"
            onClick={removePair}
            disabled={busy || !!picked.length}
            title={picked.length ? '请先清空已选项' : ''}
          >
            取消取值筛选
          </button>
        </div>
      )}
      {editable && (
        <small className="dq-note">
          按本次筛选从组内首项跨页选取，最多 300 项。换条件会清空选择。进入研判后逐项复算，保存前不占用记录。
        </small>
      )}
      {warning && (
        <div role="alert" className="mt-alert">
          {warning}
        </div>
      )}
      {!data ? (
        <ResultWait message={error} retry={retry} />
      ) : (
        <>
          <div className="mt-scroll">
            <table className="mt-table dt-pick">
              <thead>
                <tr>
                  <th>选择</th>
                  <th>{ctx.view === 'rollups' || run.mode === 'total' ? '分组' : '业务键'}</th>
                  {data.focus && <th>{data.focus.kind === 'rule' ? '实际 / 预期' : '本次值 / 基准值'}</th>}
                  <th className="dq-number">本次金额</th>
                  <th className="dq-number">基准金额</th>
                  <th>差额</th>
                  <th className="dq-number">笔数</th>
                  <th>调查记录</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((r) => {
                  const on = picked.includes(r.k)
                  const prior = r.case
                  return (
                    <tr key={r.k} className={on ? 'active' : ''}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={'选取 ' + keyLabel(r.key)}
                          checked={on}
                          disabled={!!prior || !editable || busy || (!on && picked.length >= 300)}
                          onChange={() => choose(on ? picked.filter((v) => v !== r.k) : [...picked, r.k])}
                        />
                      </td>
                      <td>
                        <b>{keyLabel(r.key)}</b>
                        {r.group.length > 0 && ctx.view === 'results' && run.mode === 'detail' && (
                          <small>{keyLabel(r.group)}</small>
                        )}
                      </td>
                      {data.focus && (
                        <td>{r.evidence && <Values v={r.evidence} rule={data.focus.kind === 'rule'} />}</td>
                      )}
                      <td className="dq-number">{amount(r.lv)}</td>
                      <td className="dq-number">{amount(r.rv)}</td>
                      <td className={r.delta && r.delta !== '0' ? 'dt-difference' : ''}>{amount(r.delta)}</td>
                      <td className="dq-number">
                        {r.lc} / {r.rc}
                      </td>
                      <td>
                        {prior ? (
                          <button className="link" title={prior.title} onClick={() => ctx.open(prior.id)}>
                            {prior.high ? '专项 · ' : ''}
                            {prior.state}
                            <ArrowUpRight size={13} />
                          </button>
                        ) : (
                          '未登记'
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {!data.total && <p className="mt-empty">当前条件下没有记录，可切换登记状态或金额方向。</p>}
          <div className="mt-subhead">
            <small>
              筛选后 {count(data.total)} 项　·　组内共 {count(g.total)} 项
            </small>
            {!!data.total && (
              <Pager
                page={filters.page}
                pages={Math.ceil(data.total / size)}
                go={(page) => set({ ...filters, page })}
              />
            )}
          </div>
        </>
      )}
    </section>
  )
}

export function DeltaQueue(ctx: Context) {
  const [group, open] = useState<Group>()
  const [filters, set] = useState({ q: '', page: 1, state: 'all' })
  const [term, search] = useState('')
  const [revision, bump] = useState(0)
  const {
    value: data,
    error,
    retry,
  } = usePage<Summary>(ctx.call, 'patterns', { ...request(ctx), ...filters, size, revision })
  const find = () => set({ ...filters, q: term.trim(), page: 1 })
  if (group)
    return (
      <Members
        status={filters.state}
        group={group}
        ctx={ctx}
        leave={() => {
          open(undefined)
          bump((n) => n + 1)
        }}
      />
    )
  return (
    <div className="dq-panel">
      <div className="mt-subhead">
        <div className="mt-opts">
          <label className="mt-search">
            <Search size={14} />
            <input
              type="search"
              placeholder="现象、字段或规则"
              aria-label="搜索差异组"
              maxLength={120}
              value={term}
              onChange={(e) => search(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') find()
              }}
            />
          </label>
          <Status
            status={filters.state}
            label="包含此进度的组"
            change={(state) => set({ state, q: term.trim(), page: 1 })}
          />
          <button className="secondary" onClick={find}>
            查找分组
          </button>
          <button className="icon-btn" aria-label="重新核对调查进度" onClick={retry}>
            <RefreshCw size={15} />
          </button>
        </div>
        {data && (
          <div className="dq-totals">
            <b>
              {count(data.bundles)} 组 · {count(data.total)} 项
            </b>
            <span>
              未登记 <b>{count(data.todo)}</b>
            </span>
            <span>
              处理中 <b>{count(data.active)}</b>
            </span>
            <span>
              已验证 <b>{count(data.verified)}</b>
            </span>
          </div>
        )}
      </div>
      <small className="dq-note">
        按差异现象、字段、规则与复测变化归组，优先列出未登记项多的组。组内可能有不同原因，需逐项取证。
        {filters.state !== 'all' && '筛选含该进度的组，计数为整组。'}
        {!!data?.removed && '含 ' + count(data.removed) + ' 项双方均已移除，需单独核实。'}
      </small>
      {!data ? (
        <ResultWait message={error} retry={retry} />
      ) : (
        <>
          {!!data.bundles && (
            <div className="mt-scroll">
              <table className="mt-table dq-table">
                <thead>
                  <tr>
                    <th>差异与涉及字段</th>
                    <th>项数</th>
                    <th>金额方向</th>
                    <th>调查进度</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((g) => (
                    <tr key={g.stamp}>
                      <td>
                        <Descriptor g={g} />
                      </td>
                      <td>
                        <b>{count(g.total)}</b>
                      </td>
                      <td>
                        <Distribution g={g} />
                      </td>
                      <td>
                        <ProgressBar g={g} />
                      </td>
                      <td>
                        <button className="link" onClick={() => open(g)}>
                          查看组内记录
                          <ArrowRight size={14} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {!data.items.length && (
            <p className="mt-empty">
              当前条件下没有差异组。　
              <button
                className="link"
                onClick={() => {
                  search('')
                  set({ q: '', page: 1, state: 'all' })
                }}
              >
                查看全部
              </button>
            </p>
          )}
          <div className="mt-subhead">
            <small>{data.grain}按键计数。仅规范化后相同的字段不单列。已登记不代表完成验证。</small>
            {!!data.bundles && (
              <Pager
                page={filters.page}
                pages={Math.ceil(data.bundles / size)}
                go={(page) => set({ ...filters, page })}
              />
            )}
          </div>
        </>
      )}
    </div>
  )
}
