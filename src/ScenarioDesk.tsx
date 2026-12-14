import { useRef, useState } from 'react'
import {
  ArrowLeft,
  CheckCircle2,
  FileDown,
  FileUp,
  GitCompareArrows,
  Send,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import { requireLogin, useAccess } from './Access'
import { Spinner } from './common'
import { formatTime, saveBlob } from './domain'
import { askInterview } from './interview'
import { encodeFile } from './Mapping'
import {
  ScenarioEditor,
  initial,
  sourceLabel,
  type Plan,
  type Source,
  type Reply,
  type Summary,
} from './ScenarioEditor'
import { ScenarioComparison, type Target, type Difference } from './ScenarioComparison'
import './scenario-desk.css'

type Result = Summary & {
  reply: Reply
  basis: string
  note: string
  decided: number
  signature: string
  revision: string
}
type Answer = { record: Result; history: Summary[]; menu: Source[]; diff: Difference | null }
type Props = {
  project: string
  args: object
  fields: Target[]
  start: Plan
  close: () => void
  actor: string
  model: boolean
  revealed: boolean
  onReveal: () => void
}

function Minutes({ record: r, menu, fields }: { record: Result; menu: Source[]; fields: Target[] }) {
  const names = new Map(fields.map((f) => [f.id, f.name + ' ' + f.field]))
  return (
    <div className="si-minutes">
      <div className="si-line">
        <b>
          {r.actor} · {formatTime(r.created)}
        </b>
        <span>{r.digest.slice(0, 10)}</span>
        <span className="si-badge">{r.state}</span>
      </div>
      <p>依据 · {r.basis}</p>
      <p>粒度 · {r.reply.grain}</p>
      <p>重叠与迁移 · {r.reply.overlap}</p>
      {r.reply.routes.map((t, i) => (
        <div className="si-reviewed" key={i}>
          <b>
            {i + 1}. {t.title}
          </b>
          　{sourceLabel(menu, t.source)} · {t.closed ? '限定来源' : '仅确认范围'}
          <p>{t.scope}</p>
          {t.links.map((h) => (
            <small key={h.source}>
              {sourceLabel(menu, h.source)} · {h.role} · {h.condition}
            </small>
          ))}
          {t.rules.map((k) => (
            <small key={k.fid}>
              {names.get(k.fid) || k.fid} · {k.kind}{' '}
              {k.kind === '限定来源' ? sourceLabel(menu, k.value) : k.value}
            </small>
          ))}
        </div>
      ))}
      {r.reply.omitted.map((v) => (
        <p className="si-minus" key={v.base}>
          排除初稿第 {v.base} 路 · {v.reason}
        </p>
      ))}
      {r.expert && (
        <p>
          复核 · {r.expert} · {formatTime(r.decided)} · {r.note}
        </p>
      )}
    </div>
  )
}

export default function ScenarioDesk({
  project,
  args,
  start,
  close,
  actor,
  fields,
  revealed,
  model,
  onReveal,
}: Props) {
  const { team, name, can } = useAccess()
  const [plan, update] = useState(start)
  const [body, setBody] = useState(() => initial(plan))
  const [author, setAuthor] = useState(name || actor)
  const [basis, evidence] = useState('')
  const [expert, who] = useState('')
  const [opinion, note] = useState('')
  const [confirmed, sign] = useState(false)
  const [record, setRecord] = useState<Result>()
  const [diff, display] = useState<Difference>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [notice, tell] = useState('')
  const [advice, suggest] = useState('')
  const [dirty, change] = useState(false)
  const [checked, reveal] = useState(revealed)
  const upload = useRef<HTMLInputElement>(null)
  const container = useRef<HTMLDivElement>(null)
  const scroll = () => {
    if (container.current) container.current.scrollTop = 0
  }
  const params = { ...args, round: plan.round }
  const pinned = record
    ? { ...params, id: record.id, digest: record.digest, revision: record.revision }
    : params
  const menu = (more: Source[]) => [...new Map([...more, ...plan.menu].map((v) => [v.id, v])).values()]
  function guard() {
    return !dirty || window.confirm('尚未提交的整理内容将被替换，继续操作会放弃这些改动。')
  }
  async function act(f: () => Promise<void>) {
    if (busy) return
    wait(true)
    fail('')
    tell('')
    try {
      await f()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function reset() {
    setRecord(undefined)
    display(undefined)
    sign(false)
    who('')
    note('')
    change(false)
    tell('')
    fail('')
    scroll()
  }
  function resume(r?: Result) {
    if (!guard()) return
    reset()
    setBody(r?.reply || initial(plan))
    evidence(r?.basis || '')
    setAuthor(name || r?.actor || actor)
  }
  function send(op: string, extra: object) {
    void act(async () => {
      const data = await askInterview<Answer>(project, op, { ...pinned, ...extra })
      update({ ...plan, history: data.history, menu: menu(data.menu) })
      reset()
      setRecord(data.record)
      display(data.diff || undefined)
    })
  }
  function probe() {
    void act(async () => {
      const v = await askInterview<{ model: string; source: string; question: string }>(
        project,
        'scenarioCoach',
        params,
      )
      suggest(v.model + ' · ' + sourceLabel(plan.menu, v.source) + ' · ' + v.question)
    })
  }
  function compare() {
    void act(async () => {
      const result = await askInterview<Difference>(project, 'scenarioCheck', pinned)
      display(result)
      reveal(true)
      onReveal()
      scroll()
    })
  }
  function file(kind: 'form' | 'changes' | 'comparison' | 'mapping') {
    void act(async () => {
      const form = kind === 'form'
      const res = await fetch('/api/interviews', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...pinned,
          project,
          op: form ? 'scenarioForm' : 'scenarioExport',
          file: kind,
        }),
      })
      if (res.status === 401) requireLogin()
      if (!res.ok) throw Error((await res.json()).error || '生成失败')
      if (!res.headers.get('Content-Type')?.includes('spreadsheetml')) throw Error('未收到 Excel 文件')
      const title = {
        form: '访谈单',
        changes: '两版变化',
        comparison: '访谈前后对照',
        mapping: '场景复拟稿',
      }[kind]
      saveBlob(
        await res.blob(),
        'Mapping-' + title + '-' + (form ? plan.round : record!.revision).slice(0, 8) + '.xlsx',
      )
    })
  }
  function read(x: File) {
    if (!guard()) return
    void act(async () => {
      const res = await askInterview<{
        reply: Reply
        basis: string
        menu: Source[]
        expert: string
        confirmed: boolean
      }>(project, 'scenarioImport', { ...params, ...(await encodeFile(x)) })
      update({ ...plan, menu: menu(res.menu) })
      setBody(res.reply)
      evidence(res.basis)
      reset()
      change(true)
      tell(
        '已读入 ' +
          res.reply.routes.length +
          ' 路答复。' +
          (res.expert ? '表内署名 ' + res.expert + '。' : '') +
          '核对后提交，仍需业务专家在系统中确认。',
      )
    })
  }
  const pending = record?.state === '待确认'
  const step = diff ? 2 : record ? 1 : 0
  return (
    <section className="si" aria-label="场景访谈">
      <div className="si-top">
        <button
          className="link"
          onClick={() => {
            if (guard()) close()
          }}
          disabled={busy}
        >
          <ArrowLeft size={15} />
          元数据初稿
        </button>
        <strong>场景访谈</strong>
        <div className="si-steps">
          {['核实范围', '专家确认', '复拟对照'].map((v, i) => (
            <span key={v} aria-current={step === i ? 'step' : undefined}>
              <i>{i + 1}</i>
              {v}
            </span>
          ))}
        </div>
        <div className="si-history">
          {busy && <Spinner />}
          {plan.history.length > 0 && (
            <select
              aria-label="本轮访谈记录"
              disabled={busy}
              value={record?.id || ''}
              onChange={(e) => {
                if (!e.target.value) {
                  resume()
                  return
                }
                const selected = plan.history.find((r) => r.id === e.target.value)!
                if (guard()) send('scenarioRead', { id: selected.id, digest: selected.digest })
              }}
            >
              <option value="">新一轮访谈</option>
              {plan.history.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.state} · {r.actor} · {r.digest.slice(0, 6)}
                </option>
              ))}
            </select>
          )}
          {!record && model && (
            <button
              className="secondary"
              disabled={busy}
              onClick={probe}
              title="只向本机模型提供候选表和字段定义，不带入答复"
            >
              <Sparkles size={14} />
              本机补问
            </button>
          )}
          {!record && can('internal') && (
            <button className="secondary" disabled={busy} onClick={() => file('form')}>
              <FileDown size={14} />
              导出访谈单
            </button>
          )}
          {!record && (
            <button className="secondary" disabled={busy} onClick={() => upload.current?.click()}>
              <FileUp size={14} />
              导入答复
            </button>
          )}
          <input
            type="file"
            hidden
            ref={upload}
            accept=".xlsx"
            onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (f) read(f)
            }}
          />
          {record && (
            <button className="secondary" disabled={busy} onClick={() => resume(record)}>
              另起一版
            </button>
          )}
        </div>
      </div>
      {error && (
        <div className="pa-alert" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <p className="si-info" role="status">
          {notice}
        </p>
      )}
      {!record && advice && (
        <div className="si-ask" role="status">
          <b>建议追问 · 仅供本次讨论</b>
          <p>{advice}</p>
        </div>
      )}
      {checked && !diff && (
        <p className="si-info">
          当前页面已查看参照答案。后续复拟属于回顾核对，请由未看过参照的专家独立确认。
        </p>
      )}
      <div className="si-scroll" ref={container}>
        {!record ? (
          <fieldset disabled={busy}>
            <ScenarioEditor
              {...{ plan, fields }}
              reply={body}
              update={(v) => {
                setBody(v)
                change(true)
              }}
              onSearch={(query) =>
                void act(async () => {
                  const data = await askInterview<{ menu: Source[] }>(project, 'scenarioSources', {
                    ...params,
                    query,
                  })
                  update({ ...plan, menu: menu(data.menu) })
                })
              }
            />
          </fieldset>
        ) : diff ? (
          <>
            <div className="si-summary">
              <div>
                <b>
                  <CheckCircle2 size={15} /> {record.expert} 已确认 · {record.reply.routes.length} 路
                </b>
                <small>
                  复拟 {record.revision.slice(0, 10)} ·{' '}
                  {diff.scored ? '对照已存版本' : '未打开参照，先查看两版变化'}
                </small>
              </div>
              {!diff.scored && (
                <button className="primary" disabled={busy} onClick={compare}>
                  <GitCompareArrows size={15} />
                  对照已存版本
                </button>
              )}
              {can('internal') && (
                <>
                  <button className="secondary" disabled={busy} onClick={() => file('mapping')}>
                    <FileDown size={14} />
                    复拟 Mapping
                  </button>
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => file(diff.scored ? 'comparison' : 'changes')}
                  >
                    逐字段底稿
                  </button>
                </>
              )}
            </div>
            <details className="si-details">
              <summary>查看签认依据、分路条件和字段例外</summary>
              <Minutes record={record} menu={plan.menu} fields={fields} />
            </details>
            <ScenarioComparison key={record.id + String(diff.scored)} {...{ diff, fields }} />
          </>
        ) : (
          <>
            <div className="si-summary">
              <strong>
                <ShieldCheck size={16} /> {pending ? '请核对拟采用的出数范围' : '答复已退回'}
              </strong>
              <small>
                {plan.title} · {record.reply.routes.length} 路 · 尚未复拟
              </small>
            </div>
            <Minutes record={record} menu={plan.menu} fields={fields} />
            {pending && can('accept') ? (
              <div className="si-sign">
                <b>独立专家确认</b>
                <p>
                  {team
                    ? '使用当前登录身份 ' + name + ' 签认，须与整理人不同。'
                    : '单机版按填报姓名登记，不验证身份。请由业务专家本人核对依据并填写。'}
                </p>
                <div className="si-inputs">
                  {!team && (
                    <label>
                      业务专家
                      <input
                        value={expert}
                        maxLength={40}
                        onChange={(e) => {
                          who(e.target.value)
                          sign(false)
                        }}
                        placeholder="整理人以外的复核人"
                      />
                    </label>
                  )}
                  <label>
                    复核意见
                    <input
                      value={opinion}
                      maxLength={600}
                      onChange={(e) => {
                        note(e.target.value)
                        sign(false)
                      }}
                      placeholder="授权范围、适用期或要求补充的依据"
                    />
                  </label>
                </div>
                <div className="si-line">
                  <label>
                    <input type="checkbox" checked={confirmed} onChange={(e) => sign(e.target.checked)} />
                    已逐路复核上述答复与依据
                  </label>
                  {['退回', '确认'].map((d) => (
                    <button
                      key={d}
                      className={d === '确认' ? 'primary' : 'secondary'}
                      disabled={busy || !confirmed || (!team && !expert.trim()) || !opinion.trim()}
                      onClick={() =>
                        send('scenarioDecide', { expert, note: opinion, confirmed, decision: d })
                      }
                    >
                      {d === '确认' ? '确认并复拟 Mapping' : '退回补充'}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              pending && (
                <p className="si-info">
                  已提交，等待有复核权限的业务专家独立确认。专家可从本轮访谈记录打开。
                </p>
              )
            )}
          </>
        )}
      </div>
      {!record && (
        <div className="si-bottom">
          {!team && (
            <label>
              整理人
              <input
                maxLength={40}
                value={author}
                onChange={(e) => {
                  setAuthor(e.target.value)
                  change(true)
                }}
              />
            </label>
          )}
          <label>
            访谈依据
            <input
              value={basis}
              maxLength={600}
              placeholder="纪要编号、段落和适用期"
              onChange={(e) => {
                evidence(e.target.value)
                change(true)
              }}
            />
          </label>
          <button
            className="primary"
            disabled={busy || !body.routes.length}
            onClick={() => send('scenarioSubmit', { reply: body, basis, actor: author })}
          >
            <Send size={15} />
            提交专家确认
          </button>
        </div>
      )}
    </section>
  )
}
