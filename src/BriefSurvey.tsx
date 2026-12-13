import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Download,
  ListChecks,
  Search,
  RefreshCw,
  Sparkles,
  ChevronLeft,
  ChevronRight,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import type { Call } from './meeting'
import { workbook } from './trial'
import {
  fmt,
  focusRow,
  topicFlags,
  consultAll,
  consultState,
  type Prior,
  type Data,
  type Scene,
  type Topic,
  type Peers,
  type Plan,
  type Saved,
} from './survey'
import './survey.css'

type Open = (type: Prior['kind'], id: string) => void
type Props = {
  project: string
  call: Call
  model: boolean
  dirty: boolean
  version: number
  day: string
  close: () => void
  changed: () => Promise<void>
  open: Open
}
type Tab = '场景安排' | '字段议题'
const pageSize = 10

function PriorLink({ s, open }: { s: Scene; open: Open }) {
  const r = s.prior
  if (!r) return <span className={s.error ? 'bs-hot' : 'bs-muted'}>{s.state}</span>
  return (
    <div>
      {s.state === '旧版待核' && <small className="bs-hot">旧版待核</small>}
      <button className="link" onClick={() => open(r.kind, r.id)}>
        {r.kind === 'brief' ? '提纲' : '访谈'} R{r.revision}
        <ArrowRight size={13} />
      </button>
      <small>
        V{r.version} · {r.state}
        {s.records > 1 ? ' · 共 ' + s.records + ' 份' : ''}
      </small>
      {r.kind === 'brief' && (
        <small>
          已答复 {r.resolved}/{r.total}
        </small>
      )}
    </div>
  )
}

function Paging({ current, pages, set }: { current: number; pages: number; set: (n: number) => void }) {
  return (
    <div className="bs-page">
      <button
        aria-label="统筹上一页"
        disabled={!current}
        className="icon-btn"
        onClick={() => set(current - 1)}
      >
        <ChevronLeft size={15} />
      </button>
      {current + 1} / {pages}
      <button
        aria-label="统筹下一页"
        disabled={current + 1 >= pages}
        className="icon-btn"
        onClick={() => set(current + 1)}
      >
        <ChevronRight size={15} />
      </button>
    </div>
  )
}

function Tags({ items }: { items: string[] }) {
  return (
    <div className="bs-tags">
      {items.map((v) => (
        <span className={/不同|核定|台账|含义/.test(v) ? 'highlight' : ''} key={v}>
          {v}
        </span>
      ))}
    </div>
  )
}

function Detail({
  topic,
  peers,
  scenes,
  open,
  reload,
  back,
  picked,
  toggle,
}: {
  topic: Topic
  peers: Peers
  scenes: Map<string, Scene>
  open: Open
  reload: (n: number, section?: string) => void
  back: () => void
  picked: string[]
  toggle: (ids: string[], on: boolean) => void
}) {
  const to = peers.offset + peers.items.length
  const pending = peers.items
    .filter((r) => r.consult && scenes.get(r.scene)?.state === '未安排')
    .map((r) => r.scene)
  const eligible = peers.items.filter((r) => scenes.get(r.scene)?.state === '未安排').map((r) => r.scene)
  return (
    <>
      <div className="bs-back">
        <button className="link" onClick={back}>
          <ArrowLeft size={15} />
          回到议题
        </button>
        <h3>
          {topic.name} <code>{topic.field}</code>
        </h3>
        <b>{fmt(topic.count)} 个位置</b>
      </div>
      <Tags items={topic.flags} />
      <div className="bs-note">
        <strong>{topic.role}</strong>　{topic.question}
      </div>
      {topic.consult && (
        <section className="be-compare">
          <div>
            <strong>取数参照</strong>
            {['', '待补', '参照'].map((s, i) => (
              <button key={s} aria-pressed={peers.section === s} onClick={() => reload(0, s)}>
                {['全部位置', '只看待补', '只看已填'][i]}{' '}
                {[topic.count, topic.consult!.pending, topic.consult!.examples][i]}
              </button>
            ))}
            {Object.entries(topic.consult.states).length > 1 &&
              Object.entries(topic.consult.states).map(([state, n]) => (
                <button key={state} aria-pressed={state === peers.section} onClick={() => reload(0, state)}>
                  {state} {n}
                </button>
              ))}
            {peers.section.startsWith('R') && (
              <button aria-pressed="true" onClick={() => reload(0, '待补')}>
                {peers.section} · 返回待补
              </button>
            )}
            {!!pending.length && (
              <button className="link" onClick={() => toggle(pending, true)}>
                勾选本页待补场景 {pending.length}
              </button>
            )}
          </div>
          <small>
            R
            编号按目标定义、来源和加工配置区分。同定义要求类型、主键、必填和值域一致。请独立核实业务边界和原始依据，已填内容不代表确认结论。
          </small>
        </section>
      )}
      <div className="bs-tools">
        <span>配置编号只在本议题内可比，按加工、默认值、字典及关联设置区分。</span>
        {eligible.length > pending.length && (
          <button className="link" onClick={() => toggle(eligible, true)}>
            勾选本页未安排场景
          </button>
        )}
      </div>
      <div className="mt-scroll bs-grid">
        <table className="mt-table">
          <thead>
            <tr>
              <th>场景与字段 ID</th>
              <th>目标定义</th>
              <th>原版来源</th>
              <th>加工与关联</th>
              <th>本行核实要点</th>
              <th>当前安排</th>
            </tr>
          </thead>
          <tbody>
            {peers.items.map((r) => {
              const s = scenes.get(r.scene)!
              return (
                <tr key={r.scene} className={picked.includes(s.id) ? 'active' : ''}>
                  <td>
                    <div className="bs-name">
                      {s.state === '未安排' && (
                        <input
                          type="checkbox"
                          aria-label={'选择场景 ' + s.id}
                          checked={picked.includes(s.id)}
                          onChange={(e) => toggle([s.id], e.target.checked)}
                        />
                      )}
                      <b>
                        {s.id} · {r.id}
                      </b>
                    </div>
                    {s.scene || focusRow(s)}
                    <small>
                      目标字段 {r.line} 行 · {r.mapping ? '映射 ' + r.mapping + ' 行' : '无映射行'}
                    </small>
                  </td>
                  <td>
                    <code>
                      {s.table || s.target}.{r.field || '待核名'}
                    </code>
                    <small>{r.dtype || '类型待补'}</small>
                    <small>
                      主键 {r.key || '—'} · 必填 {r.required || '—'}
                    </small>
                    {r.domain && <small>值域 {r.domain}</small>}
                  </td>
                  <td>
                    {r.source.some(Boolean) ? (
                      <>
                        {r.source[0] || '系统待核'}
                        <small>
                          <code>
                            {r.source
                              .slice(1)
                              .map((v) => v || '—')
                              .join('.')}
                          </code>
                        </small>
                      </>
                    ) : (
                      '未填写'
                    )}
                  </td>
                  <td>
                    {r.rule || '待补'}
                    <small>
                      配置 {r.config}
                      {r.defaulted ? ' · 有默认值' : ''}
                      {r.domainRef ? ' · 码表 ' + r.domainRef : ''}
                    </small>
                    {r.link.some(Boolean) && <small>关联 {r.link.map((v) => v || '—').join(' / ')}</small>}
                  </td>
                  <td>
                    {r.consult && (
                      <div className="be-ask">
                        <b>{r.consult.state}</b>
                        {r.consult.examples.map((s) => (
                          <button className="link" key={s} onClick={() => reload(0, s)}>
                            {s}
                          </button>
                        ))}
                        {r.consult.variants > 4 && <small>等 {r.consult.variants} 种，详见已填位置</small>}
                        <small>{r.consult.question}</small>
                      </div>
                    )}
                    {r.exampleId && <b className="be-example">已填参照 · {r.exampleId}</b>}
                    {r.defect && <b className="bs-hot">{r.defect}</b>}
                    <Tags items={r.flags} />
                  </td>
                  <td>
                    <PriorLink s={s} open={open} />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {peers.total > peers.items.length && (
        <div className="bs-tools">
          <button
            disabled={!peers.offset}
            className="link"
            onClick={() => reload(Math.max(0, peers.offset - 120))}
          >
            上一组
          </button>
          {peers.offset + 1}–{to} / {peers.total}
          <button disabled={to >= peers.total} className="link" onClick={() => reload(to)}>
            下一组
          </button>
        </div>
      )}
    </>
  )
}

export function BriefSurvey({ project, call, model, version, day, close, changed, open, dirty }: Props) {
  const { can } = useAccess()
  const [data, set] = useState<Data>()
  const [working, wait] = useState(false)
  const [error, fail] = useState('')
  const [q, find] = useState('')
  const [tab, choose] = useState<Tab>('场景安排')
  const [scene, narrow] = useState('')
  const [filter, scope] = useState('')
  const [number, page] = useState(0)
  const [picked, pick] = useState<string[]>([])
  const [owner, name] = useState('')
  const [date, change] = useState(day)
  const [plan, preview] = useState<Plan>()
  const [saved, done] = useState<Saved>()
  const [ack, agree] = useState(false)
  const [detail, show] = useState<{ topic: Topic; peers: Peers }>()
  const [epoch, reload] = useState(0)
  const root = useRef<HTMLDivElement>(null)
  const initial = !!(version && !dirty)
  useEffect(() => {
    if (!initial) return
    let live = true
    wait(true)
    fail('')
    void call<Data>('briefSurvey', { model })
      .then((value) => {
        if (live) set(value)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
      .finally(() => {
        if (live) wait(false)
      })
    return () => {
      live = false
    }
  }, [call, model, initial, epoch])
  useEffect(() => {
    if (root.current) root.current.closest('.dialog-body')?.scrollTo(0, 0)
  }, [!!detail, !!plan, !!saved, tab])
  const scenes = new Map(data?.scenes.map((s) => [s.id, s]))
  const chosen = new Set(picked)
  const count = picked.reduce((n, k) => n + (scenes.get(k)?.total || 0), 0)
  const term = q.trim().toLowerCase()
  const matching = (...x: string[]) => !term || x.join(' ').toLowerCase().includes(term)
  const targets =
    data?.scenes.filter((s) => {
      if (!matching(s.id, s.target, s.name, s.table, s.scene, s.theme, s.owner)) return false
      if (!filter) return true
      if (filter === '已勾选') return chosen.has(s.id)
      if (filter === '先核定物理名') return s.defects > 0
      if (filter === '设置不同') return s.contrasts > 0
      if (filter === '来源未明确') return s.gaps > 0
      return filter === s.state
    }) || []
  const topics =
    data?.topics.filter((t) => {
      if (scene && !t.scenes.includes(scene)) return false
      if (!matching(t.field, t.name, t.role, ...t.scenes)) return false
      if (!filter) return true
      if (filter === consultAll || filter.startsWith('参照 · ')) {
        const entry = t.consult
        if (!entry) return false
        const options = scene ? [entry.byScene[scene]] : Object.keys(entry.states)
        return options.some((x) => x && (filter === consultAll || filter === consultState(x)))
      }
      if (scene && filter === '来源未明确') return t.gaps.includes(scene)
      if (filter === '设置不同') return t.distinct
      return t.flags.includes(filter)
    }) || []
  const size = tab === '场景安排' ? targets.length : topics.length
  const pages = Math.max(1, Math.ceil(size / pageSize))
  const ix = Math.min(number, pages - 1)
  const start = ix * pageSize
  const group = targets.slice(start, start + pageSize)
  const allowed = group.filter((s) => s.state === '未安排').map((s) => s.id)
  const on = !!allowed.length && allowed.every((k) => chosen.has(k))
  const params = { stamp: data?.stamp, scenes: picked, day: date, owner }
  const stats = data?.stats
  const excess = data && (picked.length > data.limits.scenes || count > data.limits.fields)
  function focus(target: Tab, filter = '', id = '') {
    choose(target)
    scope(filter)
    narrow(id)
    find('')
    page(0)
    show(undefined)
    fail('')
  }
  function toggle(ids: string[], value: boolean) {
    const result = new Set(picked)
    for (const id of ids)
      if (value) result.add(id)
      else result.delete(id)
    pick(Array.from(result))
  }
  function refresh() {
    if (working) return
    set(undefined)
    done(undefined)
    preview(undefined)
    agree(false)
    pick([])
    focus('场景安排')
    reload((v) => v + 1)
  }
  async function act(fn: () => Promise<void>) {
    if (working) return
    wait(true)
    fail('')
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function compare(topic: Topic, offset = 0, section = '') {
    void act(async () => {
      const peers = await call<Peers>('briefPeers', { stamp: data!.stamp, topic: topic.id, offset, section })
      show({ topic, peers })
    })
  }
  function prepare() {
    void act(async () => {
      agree(false)
      preview(await call<Plan>('briefPlan', params))
    })
  }
  function save() {
    if (!ack || !plan) return
    void act(async () => {
      const created = await call<Saved>('briefPlanSave', { ...params, token: plan.token, confirmed: ack })
      done(created)
      preview(undefined)
      pick([])
      try {
        await changed()
      } catch {
        fail('已建档，项目状态未刷新。请重新载入，避免重复提交。')
      }
    })
  }
  function output(partial = false) {
    void act(() =>
      workbook(
        project,
        'briefSurveySheet',
        { stamp: data!.stamp, ...(partial ? { scenes: picked } : {}) },
        'RegPilot-Interview-Survey-V' + data!.version + (partial ? '-Selected' : ''),
      ),
    )
  }
  const leave = () => {
    if (!working) close()
  }
  const review = !!(plan || saved)
  return (
    <Overlay
      size="bf-window bs-popup"
      title={
        <>
          <ListChecks size={20} />
          访谈统筹{data && <small>IT-Mapping · V{data.version}</small>}
          {working && <Spinner />}
        </>
      }
      onClose={leave}
      footer={
        <>
          {error && (
            <div role="alert" className="bs-error">
              {error}
            </div>
          )}
          {data && initial && !review ? (
            <div className="bs-actions">
              <div>
                <b>已选 {picked.length} 场</b> · {fmt(count)} 个字段
                {picked.length > 0 && (
                  <button className="link" disabled={working} onClick={() => pick([])}>
                    清空
                  </button>
                )}
              </div>
              <div>
                {excess && (
                  <span className="bs-hot">
                    建档每批限 {data.limits.scenes} 场、{fmt(data.limits.fields)} 个字段
                  </span>
                )}
                {!!picked.length && can('internal') && (
                  <button className="secondary" disabled={working} onClick={() => output(true)}>
                    导出勾选范围
                  </button>
                )}
                <button disabled={working} className="secondary" onClick={leave}>
                  完成
                </button>
                <button
                  className="primary"
                  disabled={working || !picked.length || excess}
                  onClick={() => {
                    show(undefined)
                    focus('场景安排', '已勾选')
                    preview({ owner: '', day: '', entries: [], defects: 0, total: 0, roles: {}, token: '' })
                  }}
                >
                  准备提纲
                  <ArrowRight size={15} />
                </button>
              </div>
            </div>
          ) : plan ? (
            <div className="bs-actions">
              <button
                className="secondary"
                disabled={working}
                onClick={() => {
                  preview(undefined)
                  fail('')
                }}
              >
                调整场景
              </button>
              {plan.token ? (
                <button className="primary" disabled={!ack || working} onClick={save}>
                  确认建立 {picked.length} 份提纲
                </button>
              ) : (
                <button className="primary" disabled={!owner.trim() || !date || working} onClick={prepare}>
                  预览提纲范围
                </button>
              )}
            </div>
          ) : (
            <>
              {initial && (
                <button className="secondary" disabled={working} onClick={refresh}>
                  <RefreshCw size={15} />
                  重新盘点
                </button>
              )}
              <button className="primary" disabled={working} onClick={leave}>
                完成
              </button>
            </>
          )}
        </>
      }
    >
      <div className="bs-wrap" ref={root}>
        {!initial ? (
          <div className="bs-empty">
            <b>{dirty ? '请先保存当前映射修改' : '还没有已保存的 IT-Mapping'}</b>
            <span>
              在「ETL
              开发」保存标准工作簿后，这里会按目标表、场景和字段生成访谈议题。也可在访谈工作区从单个接口开始。
            </span>
          </div>
        ) : !data ? (
          <div className="bs-empty">
            {working ? (
              <>
                <Spinner />
                正在核对工作簿、既有提纲和访谈记录…
              </>
            ) : (
              '未完成盘点'
            )}
          </div>
        ) : saved ? (
          <div className="bs-done">
            <div className="bs-back">
              <CheckCircle2 size={21} />
              <h3>已建立 {saved.items.length} 份独立提纲</h3>
            </div>
            <p>
              共 {fmt(saved.total)} 个问题，答复全部留空。未改动工作簿。可逐场记录答复，或按岗位发放 Excel。
            </p>
            {saved.items.map((r) => (
              <button className="bs-resume" key={r.id} onClick={() => open('brief', r.id)}>
                <b>{r.title}</b>
                <span>
                  {r.total} 题　打开提纲 <ArrowRight size={14} />
                </span>
              </button>
            ))}
          </div>
        ) : plan ? (
          <div className="bs-review">
            <h3>按所选 {picked.length} 个场景分别准备提纲</h3>
            <p>
              每个场景单独保存。原版来源和加工逻辑仅供核对，未绑定客户字典。原始访谈记录、候选值及本次讨论都不会代替答复。
            </p>
            <div className="bs-inputs">
              <label>
                本批业务确认人
                <input
                  maxLength={40}
                  value={owner}
                  disabled={working || !!plan.token}
                  onChange={(e) => name(e.target.value)}
                  placeholder="填写访谈确认人或负责小组"
                />
              </label>
              <label>
                计划访谈日
                <input
                  type="date"
                  disabled={working || !!plan.token}
                  value={date}
                  onChange={(e) => change(e.target.value)}
                />
              </label>
              {plan.token && (
                <button
                  className="link"
                  onClick={() => {
                    agree(false)
                    preview({ ...plan, token: '' })
                  }}
                >
                  修改安排
                </button>
              )}
            </div>
            {plan.token && (
              <div className="bs-note">
                <b>共 {plan.total} 题</b>　
                {Object.entries(plan.roles)
                  .map(([k, n]) => k + ' ' + n)
                  .join('　·　')}
                {!!plan.defects && (
                  <div className="bs-hot">{plan.defects} 个字段位置需先核名，再转入访谈草稿。</div>
                )}
              </div>
            )}
            <div className="mt-scroll bs-grid">
              <table className="mt-table">
                <thead>
                  <tr>
                    <th>场景 ID</th>
                    <th>访谈主题</th>
                    <th>目标字段</th>
                    <th>待核名</th>
                    <th>分场核对提示</th>
                    <th>提纲题数</th>
                  </tr>
                </thead>
                <tbody>
                  {picked.map((id, i) => {
                    const s = scenes.get(id)!
                    return (
                      <tr key={id}>
                        <td>{id}</td>
                        <td>{plan.token ? plan.entries[i].title : focusRow(s) + ' · ' + s.scene}</td>
                        <td>{s.total}</td>
                        <td>{s.defects}</td>
                        <td>{plan.token ? plan.entries[i].hints : '待预检'}</td>
                        <td>{plan.token ? plan.entries[i].questions : '待预检'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {plan.token && (
              <label className="mt-check">
                <input type="checkbox" checked={ack} onChange={(e) => agree(e.target.checked)} />
                已核对业务确认人、日期和范围，按场景建档，保留各自的独立答复与复核。
              </label>
            )}
          </div>
        ) : detail ? (
          <Detail
            {...detail}
            scenes={scenes}
            open={open}
            picked={picked}
            toggle={toggle}
            reload={(n, f = detail.peers.section) => compare(detail.topic, n, f)}
            back={() => show(undefined)}
          />
        ) : (
          stats && (
            <>
              <div className="bs-stats">
                <button onClick={() => focus('场景安排')}>
                  <span>取数场景</span>
                  <strong>{fmt(stats.scenes)}</strong>
                  <small>
                    {stats.tables} 张目标表 · {fmt(stats.fields)} 个字段位置
                  </small>
                </button>
                <button onClick={() => focus('场景安排', '未安排')}>
                  <span>待安排场景</span>
                  <strong>{fmt(stats.available)}</strong>
                  <small>{stats.skipped ? stats.skipped + ' 场需先修订工作簿' : '已建档场景自动排除'}</small>
                </button>
                <button onClick={() => focus('字段议题', '可同场核对')}>
                  <span>可同场讨论</span>
                  <strong>{fmt(stats.shared)}</strong>
                  <small>涉及 {fmt(stats.joint)} 个字段位置</small>
                </button>
                <button onClick={() => focus('字段议题', '设置不同')}>
                  <span>同名但设置不同</span>
                  <strong>{fmt(stats.contrasts)}</strong>
                  <small>逐场确认依据与例外</small>
                </button>
                <button onClick={() => focus('字段议题', '先核定物理名')}>
                  <span>需先核名</span>
                  <strong>{fmt(stats.defects)}</strong>
                  <small>按场景和字段 ID 单列</small>
                </button>
              </div>
              {data.lead && (
                <div className="bs-note bs-lead">
                  <Sparkles size={17} />
                  <div>
                    <b>建议先核实 · {data.lead.flag}</b>
                    <small>{data.lead.mode}</small>
                    <p>{data.lead.question}</p>
                  </div>
                  <button className="link" onClick={() => focus('字段议题', data.lead!.flag)}>
                    查看 {fmt(data.lead.count)} 项<ArrowRight size={14} />
                  </button>
                </div>
              )}
              {stats.consult.blank > 0 && (
                <section className="be-compare">
                  <div>
                    <strong>加工待补 {fmt(stats.consult.blank)}</strong>
                    <button
                      disabled={!stats.consult.pending}
                      aria-pressed={filter === consultAll}
                      onClick={() => focus('字段议题', consultAll)}
                    >
                      有取数参照 {fmt(stats.consult.pending)}
                    </button>
                    {Object.entries(stats.consult.states).map(
                      ([label, n]) =>
                        n > 0 && (
                          <button
                            key={label}
                            aria-pressed={filter === consultState(label)}
                            onClick={() => focus('字段议题', consultState(label))}
                          >
                            {label} {fmt(n)}
                          </button>
                        ),
                    )}
                  </div>
                  <small>
                    按字段位置计数。{fmt(stats.consult.topics)} 个议题有其他场景的已填记录，另有{' '}
                    {fmt(stats.consult.blank - stats.consult.pending)} 处缺少同名参照。
                  </small>
                </section>
              )}
              {!!stats.invalid && (
                <details className="bs-problems">
                  <summary>
                    工作簿有 {stats.invalid} 处标识或引用提示，{stats.skipped} 个场景未计入字段统计
                  </summary>
                  {data.issues.map((i, n) => (
                    <div key={n}>
                      {i.sheet} 第 {i.rowNo} 行 · {i.message}。{i.suggestion}
                    </div>
                  ))}
                  {stats.invalid > data.issues.length && <small>其余提示请在「ETL 开发」中核实。</small>}
                </details>
              )}
              <div className="bs-nav">
                {(['场景安排', '字段议题'] as const).map((v) => (
                  <button key={v} aria-pressed={tab === v} onClick={() => focus(v)}>
                    {v}
                    <small>{fmt(v === '场景安排' ? stats.scenes : stats.topics)}</small>
                  </button>
                ))}
                <div className="bs-spacer" />
                <button className="link" disabled={working} onClick={refresh}>
                  <RefreshCw size={14} />
                  重新盘点
                </button>
                {can('internal') && (
                  <button className="link" disabled={working} onClick={() => output()}>
                    <Download size={14} />
                    全簿底稿
                  </button>
                )}
              </div>
              {tab === '字段议题' && (
                <p className="bs-description">
                  按物理名和中文名分组。设置不同只作讨论提示，各项可能重叠。
                  {Object.entries(stats.different)
                    .map(([k, n]) => k + ' ' + n)
                    .join('　·　')}
                </p>
              )}
              <div className="bs-tools">
                <label className="bs-find">
                  <Search size={15} />
                  <input
                    aria-label="搜索访谈统筹"
                    maxLength={100}
                    value={q}
                    onChange={(e) => {
                      find(e.target.value)
                      page(0)
                    }}
                    placeholder={
                      tab === '场景安排' ? '查找表名、主题域、场景或负责人' : '查找字段名、场景编号或岗位'
                    }
                  />
                </label>
                {tab === '字段议题' && (
                  <select
                    value={scene}
                    aria-label="限定取数场景"
                    onChange={(e) => {
                      narrow(e.target.value)
                      page(0)
                    }}
                  >
                    <option value="">全部场景</option>
                    {data.scenes.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.id} · {s.scene || focusRow(s)}
                      </option>
                    ))}
                  </select>
                )}
                <select
                  value={filter}
                  aria-label="访谈盘点筛选"
                  onChange={(e) => {
                    scope(e.target.value)
                    page(0)
                  }}
                >
                  <option value="">{tab === '场景安排' ? '全部安排' : '全部议题'}</option>
                  {(tab === '场景安排'
                    ? [
                        '未安排',
                        '已有提纲',
                        '已有访谈',
                        '旧版待核',
                        '检查工作簿',
                        '先核定物理名',
                        '来源未明确',
                        '设置不同',
                        '已勾选',
                      ]
                    : [
                        '设置不同',
                        '可同场核对',
                        consultAll,
                        ...Object.keys(stats.consult.states).map(consultState),
                        ...topicFlags,
                      ]
                  ).map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
                {(q || scene || filter) && (
                  <button className="link" onClick={() => focus(tab)}>
                    清除筛选
                  </button>
                )}
                <span>共 {fmt(size)} 项</span>
              </div>
              {tab === '场景安排' ? (
                <div className="mt-scroll bs-grid" key={ix + 'scene' + filter + q}>
                  <table className="mt-table bs-scenes">
                    <thead>
                      <tr>
                        <th>
                          <input
                            aria-label="选择本页可安排场景"
                            type="checkbox"
                            checked={on}
                            disabled={!allowed.length}
                            onChange={() => toggle(allowed, !on)}
                          />
                        </th>
                        <th>目标表 / 取数场景</th>
                        <th>主题域与负责人</th>
                        <th>字段</th>
                        <th>来源未明</th>
                        <th>待核名</th>
                        <th>设置不同</th>
                        <th>当前安排</th>
                        <th>字段口径</th>
                      </tr>
                    </thead>
                    <tbody>
                      {group.map((s) => (
                        <tr key={s.id} className={chosen.has(s.id) ? 'active' : ''}>
                          <td>
                            <input
                              type="checkbox"
                              aria-label={'选择场景 ' + s.id}
                              disabled={s.state !== '未安排'}
                              checked={chosen.has(s.id)}
                              onChange={(e) => toggle([s.id], e.target.checked)}
                            />
                          </td>
                          <td>
                            <b>{focusRow(s)}</b> <code>{s.table}</code>
                            <small>
                              {s.id}　{s.scene}
                            </small>
                            {s.error && <small className="bs-hot">{s.error}</small>}
                          </td>
                          <td>
                            {s.theme || '—'}
                            <small>{s.owner || '负责人待定'}</small>
                          </td>
                          <td>{s.total}</td>
                          {[s.gaps, s.defects, s.contrasts].map((v, i) => (
                            <td key={i}>
                              {s.error ? (
                                '—'
                              ) : v ? (
                                <button
                                  className="bs-num"
                                  onClick={() =>
                                    focus('字段议题', ['来源未明确', '先核定物理名', '设置不同'][i], s.id)
                                  }
                                >
                                  {v}
                                </button>
                              ) : (
                                0
                              )}
                            </td>
                          ))}
                          <td>
                            <PriorLink s={s} open={open} />
                          </td>
                          <td>
                            <button
                              className="link"
                              disabled={!!s.error}
                              onClick={() => focus('字段议题', '', s.id)}
                            >
                              核对
                              <ChevronRight size={13} />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="mt-scroll bs-grid" key={ix + 'topics' + scene + filter + q}>
                  <table className="mt-table bs-topics">
                    <thead>
                      <tr>
                        <th>核实字段</th>
                        <th>涉及场景</th>
                        <th>牵头岗位</th>
                        <th>全簿核实要点</th>
                        <th>建议追问</th>
                        <th>核对</th>
                      </tr>
                    </thead>
                    <tbody>
                      {topics.slice(start, start + pageSize).map((t) => (
                        <tr key={t.id}>
                          <td>
                            <b>{t.name}</b>
                            <small>
                              <code>{t.field || '待核名'}</code>
                            </small>
                          </td>
                          <td>
                            {t.count} 场
                            {t.consult && (
                              <small className="be-example">
                                待补 {t.consult.pending} · 已填 {t.consult.examples}
                              </small>
                            )}
                            <small>
                              {t.scenes.slice(0, 3).join('、')}
                              {t.count > 3 ? ' 等' : ''}
                            </small>
                          </td>
                          <td>{t.role}</td>
                          <td>
                            <Tags items={t.flags} />
                          </td>
                          <td>{t.question}</td>
                          <td>
                            {t.consult && (
                              <button
                                className="link"
                                disabled={working}
                                onClick={() =>
                                  compare(
                                    t,
                                    0,
                                    filter.startsWith('参照 · ') && Object.keys(t.consult!.states).length > 1
                                      ? filter.slice('参照 · '.length)
                                      : '待补',
                                  )
                                }
                              >
                                核对参照
                              </button>
                            )}
                            <button className="link" disabled={working} onClick={() => compare(t)}>
                              {t.count > 1 ? '并排核对' : '查看位置'}
                              <ChevronRight size={13} />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {!size && <div className="bs-empty">暂无符合条件的记录</div>}
              <div className="bs-tools bs-caption">
                <span>
                  {tab === '场景安排'
                    ? '按场景安排，已有记录请从原版继续。可跨页勾选。'
                    : '议题标记和核对范围覆盖全簿。按场景筛选时保留同议题的其他位置。'}
                </span>
                <Paging current={ix} pages={pages} set={page} />
              </div>
            </>
          )
        )}
      </div>
    </Overlay>
  )
}
