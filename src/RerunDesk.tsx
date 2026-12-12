import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  CircleAlert,
  Download,
  FileClock,
  ListRestart,
  Play,
  RefreshCw,
  Square,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { formatTime, today } from './domain'
import {
  bindings,
  exportGroup,
  fingerprint,
  inProgress,
  label,
  post,
  states,
  type Catalog,
  type Changes,
  type Group,
  type Head,
  type Open,
  type Preview,
  type Step,
} from './rerun'
import { Selection, Replacements, Review } from './RerunWizard'
import './rerun.css'

function History({ items, show }: { items: Head[]; show: (id: string) => void }) {
  const [q, query] = useState('')
  const filtered = items.filter((s) =>
    [s.name, s.actor, s.id, states[s.state]].join(' ').toLowerCase().includes(q.trim().toLowerCase()),
  )
  return (
    <>
      <div className="rr-tools">
        <strong>复测记录</strong>
        <span>共 {filtered.length} 组</span>
        <input
          aria-label="查找复测记录"
          value={q}
          placeholder="名称、经办人、状态"
          onChange={(e) => query(e.target.value)}
        />
      </div>
      <div className="rr-list">
        {filtered.map((s) => (
          <button key={s.id} className="rr-headline" onClick={() => show(s.id)}>
            <FileClock size={18} />
            <div>
              <strong>{s.name}</strong>
              <small>
                {formatTime(s.created)} · {s.actor} · {s.id.slice(0, 8)}
              </small>
            </div>
            <span>
              {s.demo ? '演练 · ' : ''}
              {s.total} 项检查
            </span>
            <b className={'rr-state ' + s.state}>{states[s.state]}</b>
            <ArrowUpRight size={15} />
          </button>
        ))}
        {!filtered.length && <div className="rr-empty">暂无符合条件的复测记录</div>}
      </div>
    </>
  )
}

function Outcomes({ data, open }: { data: Group; open: Open }) {
  const [only, toggle] = useState(false)
  const ran = data.steps.filter((s) => ['ready', 'blocked'].includes(s.state))
  const issue = (s: Step) =>
    !!(
      s.outcome.gap ||
      s.outcome.caution ||
      s.outcome.risks ||
      ['blocked', 'skipped', 'interrupted', 'failed'].includes(s.state)
    )
  const pending = data.steps.filter((s) => inProgress(s.state) || s.state === 'pending').length
  const needs = data.steps.filter(issue).length
  return (
    <>
      <div className="rr-banner">
        <div>
          <small>
            {data.demo ? '合成演练 · ' : ''}
            {formatTime(data.created)}　{data.actor}　{data.id.slice(0, 8)}
          </small>
          <h3>
            {data.name}
            <b className={'rr-state ' + data.state}>{states[data.state]}</b>
          </h3>
          <span>
            {data.stopped_by
              ? '由 ' + data.stopped_by + ' 停止后续执行'
              : pending
                ? '可关闭窗口，沙箱将继续执行。'
                : '复测不自动关闭工单，请逐项核实覆盖与验收依据。'}
          </span>
        </div>
        <div className="rr-counts">
          <div>
            <b>
              {ran.length}
              <small> / {data.steps.length}</small>
            </b>
            已出结果
          </div>
          <div>
            <b className={needs ? 'rr-warn' : ''}>{needs}</b>需复核
          </div>
          <div>
            <b>{pending}</b>执行及等待
          </div>
        </div>
      </div>
      <div className="rr-tools">
        <strong>执行明细</strong>
        <span title={data.digest}>清单 SHA-256　{fingerprint(data.digest)}</span>
        <label>
          <input type="checkbox" checked={only} onChange={(e) => toggle(e.target.checked)} />
          仅看需复核
        </label>
      </div>
      <div className="rr-list">
        {data.steps.map((s, i) =>
          only && !issue(s) ? null : (
            <div key={s.id} className="rr-result">
              <span className="rr-number">{i + 1}</span>
              <div>
                <strong>
                  {label[s.kind]} · {s.name}
                </strong>
                <small>
                  {s.scope}　{s.date}
                </small>
                <details>
                  <summary>查看材料链路</summary>
                  {s.inputs.map((a) => {
                    const old = data.materials[a.source.id]
                    const next = a.producer
                      ? data.steps.find((t) => t.id === a.producer)?.outcome.output
                      : a.replacement
                        ? data.materials[a.replacement]
                        : undefined
                    return (
                      <small key={a.role}>
                        {a.role} · {old.name} ({fingerprint(old.sha)}) →{' '}
                        {next
                          ? next.name + ' (' + fingerprint(next.sha) + ')'
                          : a.locked
                            ? '基准锁定'
                            : a.producer
                              ? '等待上游可用结果'
                              : '沿用'}
                      </small>
                    )
                  })}
                </details>
              </div>
              <div className="rr-changes">
                <small>上轮　{s.previous.measure}</small>
                {s.outcome.measure && (
                  <b className={issue(s) ? 'rr-warn' : 'rr-good'}>本轮　{s.outcome.measure}</b>
                )}
                <small>
                  {s.detail}
                  {s.outcome.gap ? ' · 覆盖待核' : ''}
                  {s.outcome.caution ? ' · 请核实检查范围和来源' : ''}
                </small>
              </div>
              <b className={'rr-state ' + s.state}>{states[s.state]}</b>
              <div className="rr-links">
                {s.child && (
                  <button className="link" onClick={() => open(s.kind, s.child)}>
                    本轮结果
                    <ArrowUpRight size={13} />
                  </button>
                )}
                <button className="link" onClick={() => open(s.kind, s.id)}>
                  上轮 R{s.revision}
                </button>
              </div>
            </div>
          ),
        )}
        {only && !needs && <div className="rr-empty">当前无待复核项</div>}
      </div>
    </>
  )
}

type Props = {
  initial?: string
  project: string
  actor: string
  open: Open
  close: () => void
  refresh: () => void
}
export default function RerunDesk({ initial, project, actor, open, close, refresh }: Props) {
  const access = useAccess()
  const edit = access.can('batch')
  const [mode, stage] = useState(edit ? 'pick' : 'history')
  const [catalog, load] = useState<Catalog>()
  const [keys, select] = useState<string[]>([])
  const [changes, set] = useState<Changes>({})
  const [group, inspect] = useState<Group>()
  const [preview, check] = useState<Preview>()
  const [pending, wait] = useState(false)
  const [error, fail] = useState('')
  const [name, title] = useState('报送复测 · ' + today())
  const [confirmed, confirm] = useState(false)
  const [stop, ask] = useState(false)
  const [notice, hint] = useState('')
  const [operator, sign] = useState(actor)
  const list = catalog?.items || []
  const docs = Object.fromEntries(catalog?.materials.map((d) => [d.id, d]) || [])
  const tasks = list.filter((s) => keys.includes(s.id))
  const targets = bindings(tasks, docs)
  const fixes = Object.fromEntries(
    targets.direct.map((t) => [t.doc.id, changes[t.doc.id]]).filter(([, v]) => v && docs[v]),
  )
  const data = { parents: tasks.map((t) => t.id), changes: fixes }
  const affected = new Set(
    [...targets.automatic, ...targets.direct.filter((t) => fixes[t.doc.id])].flatMap((t) =>
      t.tasks.map((s) => s.id),
    ),
  )
  const active = group && inProgress(group.state)
  const canClose = !pending
  async function run(action: () => Promise<void>) {
    if (pending) return
    wait(true)
    fail('')
    hint('')
    try {
      await action()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function change(v: string) {
    stage(v)
    confirm(false)
    ask(false)
    fail('')
    hint('')
  }
  async function show(id: string) {
    const g = await post<Group>(project, 'detail', { id })
    inspect(g)
    change('detail')
  }
  async function read(next: string, previous?: Group) {
    const value = await post<Catalog>(project, 'index')
    load(value)
    change(next)
    if (next === 'pick') {
      const families = new Set(previous?.steps.map((t) => t.family) || tasks.map((t) => t.family))
      const current = value.items.filter((s) => families.has(s.family))
      select(current.map((s) => s.id))
      set({})
      if (previous) title(previous.name.slice(0, 71) + ' · 再测')
      if (current.length !== families.size)
        hint('部分系列尚在执行或暂不可用。本次只选择了可复测项，请核对范围。')
      else if (previous) hint('已按上轮系列定位到最新版本，请重新指定更换的材料。')
    }
    return value
  }
  useEffect(() => {
    let live = true
    post<Catalog>(project, 'index')
      .then(async (c) => {
        if (!live) return
        load(c)
        if (initial || (c.history[0] && inProgress(c.history[0].state))) {
          const g = await post<Group>(project, 'detail', { id: initial || c.history[0].id })
          if (live) {
            inspect(g)
            change('detail')
          }
        }
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project])
  useEffect(() => {
    if (mode !== 'detail' || !active || !group) return
    let live = true
    const timer = window.setTimeout(async () => {
      try {
        const g = await post<Group>(project, 'detail', { id: group.id })
        if (!live) return
        inspect(g)
        if (!inProgress(g.state)) {
          refresh()
          ask(false)
        }
      } catch (e) {
        if (live) fail((e as Error).message)
      }
    }, 850)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [group, active, mode, project])
  const choose = (ids: string[]) => {
    if (ids.length > (catalog?.limit || 48)) {
      fail('检查数量超出单组上限，请缩小范围')
      return
    }
    fail('')
    hint('')
    select(ids)
  }
  async function preflight() {
    const r = await post<Preview>(project, 'check', data)
    check(r)
    change('verify')
  }
  async function submit() {
    const r = await post<{ id: string }>(project, 'submit', {
      ...data,
      name: name.trim(),
      actor: operator.trim(),
      confirmed,
      digest: preview?.digest,
    })
    select([])
    set({})
    check(undefined)
    change('history')
    await show(r.id)
    refresh()
  }
  const wizard = ['pick', 'files', 'verify'].includes(mode)
  const action =
    mode === 'detail' && group ? (
      <>
        <button
          className="secondary"
          disabled={pending}
          onClick={() =>
            run(async () => {
              await read('history')
            })
          }
        >
          <ArrowLeft size={15} />
          执行记录
        </button>
        <div className="rr-spacer" />
        {active ? (
          <>
            <button className="secondary" disabled={pending} onClick={() => run(() => show(group.id))}>
              <RefreshCw size={15} />
              刷新
            </button>
            {group.state === 'running' && edit && (
              <button
                className="secondary"
                disabled={pending}
                onClick={() =>
                  stop
                    ? run(async () => {
                        inspect(await post<Group>(project, 'stop', { id: group.id, actor: operator }))
                        ask(false)
                      })
                    : ask(true)
                }
              >
                <Square size={13} />
                {stop ? '确认停止后续检查' : '停止后续检查'}
              </button>
            )}
          </>
        ) : (
          <>
            {access.can('internal') && (
              <button
                className="secondary"
                disabled={pending}
                onClick={() => run(() => exportGroup(project, group.id))}
              >
                <Download size={15} />
                导出复测记录
              </button>
            )}
            {edit && (
              <button
                className="primary"
                disabled={pending}
                onClick={() =>
                  run(async () => {
                    await read('pick', group)
                  })
                }
              >
                <ListRestart size={16} />
                沿用本组范围
              </button>
            )}
          </>
        )}
      </>
    ) : mode === 'history' ? (
      <>
        <button
          className="secondary"
          disabled={pending}
          onClick={() =>
            run(async () => {
              await read('history')
            })
          }
        >
          <RefreshCw size={15} />
          刷新
        </button>
        <div className="rr-spacer" />
        {edit && (
          <button
            className="primary"
            disabled={pending}
            onClick={() =>
              run(async () => {
                await read('pick')
              })
            }
          >
            组织复测
          </button>
        )}
      </>
    ) : (
      <>
        {mode === 'pick' ? (
          <button
            className="secondary"
            disabled={pending}
            onClick={() =>
              run(async () => {
                await read('history')
              })
            }
          >
            <FileClock size={15} />
            执行记录
          </button>
        ) : (
          <button
            className="secondary"
            disabled={pending}
            onClick={() => change(mode === 'files' ? 'pick' : 'files')}
          >
            <ArrowLeft size={15} />
            上一步
          </button>
        )}
        <div className="rr-spacer" />
        {mode === 'pick' && (
          <>
            <span>已选 {tasks.length} 项</span>
            <button className="primary" disabled={!tasks.length || pending} onClick={() => change('files')}>
              更换材料
              <ArrowRight size={15} />
            </button>
          </>
        )}
        {mode === 'files' && (
          <>
            <span>
              已覆盖 {affected.size} / {tasks.length} 项
            </span>
            <button
              className="primary"
              disabled={pending || affected.size !== tasks.length || !Object.keys(fixes).length}
              onClick={() => run(preflight)}
            >
              预检复测清单
              <ArrowRight size={15} />
            </button>
          </>
        )}
        {mode === 'verify' && (
          <button
            className="primary"
            disabled={pending || !name.trim() || !operator.trim() || !confirmed}
            onClick={() => run(submit)}
          >
            <Play size={15} />
            执行 {preview?.steps.length} 项复测
          </button>
        )}
      </>
    )
  return (
    <Overlay
      size="results rr-window"
      title={
        <>
          <ListRestart size={20} />
          批量复测
        </>
      }
      onClose={() => {
        if (canClose) close()
      }}
      footer={
        <>
          {error && (
            <div className="bw-error" role="alert">
              {error}
            </div>
          )}
          {stop && (
            <div className="rr-warn">
              当前已启动的检查将继续执行。
              <button className="link" onClick={() => ask(false)}>
                取消
              </button>
            </div>
          )}
          {pending && <Spinner />}
          {action}
        </>
      }
    >
      <div className="rr">
        {wizard && (
          <div className="rr-progress">
            {['选择检查', '更换材料', '核对清单'].map((t, i) => {
              const pos = ['pick', 'files', 'verify'].indexOf(mode)
              return (
                <div key={t} className={i === pos ? 'now' : i < pos ? 'done' : ''}>
                  {i < pos ? <CheckCircle2 size={19} /> : <span>{i + 1}</span>}
                  {t}
                </div>
              )
            })}
          </div>
        )}
        {notice && <div className="rr-note">{notice}</div>}
        {!catalog && !error && <Spinner />}
        {mode === 'pick' &&
          catalog &&
          (!list.length ? (
            <div className="rr-empty">
              <ListRestart size={32} />
              <b>当前项目还没有复测起点</b>先完成一次源表联调、单表测试、跨表勾稽或报送比对。
              <br />
              这里会列出各系列最新一轮的结果。
            </div>
          ) : (
            <>
              <div className="rr-line">
                <strong>复测范围</strong>
                <button className="link" onClick={() => choose([])} disabled={!keys.length}>
                  清空选择
                </button>
                <button
                  className="link"
                  disabled={pending}
                  onClick={() =>
                    run(async () => {
                      await read('pick')
                    })
                  }
                >
                  <RefreshCw size={13} />
                  刷新版本
                </button>
              </div>
              <Selection items={list} docs={docs} ids={keys} choose={choose} limit={catalog.limit} />
            </>
          ))}
        {mode === 'files' && catalog && (
          <Replacements
            project={project}
            tasks={tasks}
            docs={docs}
            changes={changes}
            set={set}
            catalog={catalog}
            reload={load}
            busy={pending}
            run={run}
          />
        )}
        {mode === 'verify' && preview && (
          <>
            <div className="rr-fields">
              <label>
                复测名称
                <input value={name} maxLength={80} onChange={(e) => title(e.target.value)} />
              </label>
              <label>
                经办人
                <input
                  aria-label="复测经办人"
                  value={operator}
                  readOnly={access.team}
                  maxLength={40}
                  onChange={(e) => sign(e.target.value)}
                />
              </label>
            </div>
            <Review view={preview} />
            <div className="rr-note">
              <CircleAlert size={15} />
              {preview.demo ? '本组为合成演练。' : ''}
              已核对摘要、表头、明确登记的报告日及依赖关系。单表测试的所属期需人工确认，逐行校验将在执行时完成。
            </div>
            <label className="rr-confirm">
              <input type="checkbox" checked={confirmed} onChange={(e) => confirm(e.target.checked)} />
              已获授权并确认同一报送期、输入材料和复测口径。异常将进入问题台账，关单仍需人工确认。
            </label>
          </>
        )}
        {mode === 'history' && catalog && (
          <History items={catalog.history} show={(id) => run(() => show(id))} />
        )}
        {mode === 'detail' && group && <Outcomes data={group} open={open} />}
      </div>
    </Overlay>
  )
}
