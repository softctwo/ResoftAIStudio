import { useEffect, useState } from 'react'
import {
  BookOpenCheck,
  ChevronRight,
  CornerUpRight,
  FileCheck2,
  Link2,
  ListChecks,
  ShieldCheck,
  Sparkles,
  Workflow,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { keyLabel } from './batch'
import { abbreviated, identity, type Detail, type Props, type Call } from './deltas'
import './delta-reuse.css'

const kinds = ['解决方案', '产品需求'] as const
type Kind = (typeof kinds)[number]
type Link = {
  kind: Kind
  title: string
  item?: string
  pending?: string
  status: string
  edition?: number
  version?: number
}
type Scope = { cause: string; refs: string[]; scope: string; parts: number; checks: string[]; links: Link[] }
type Plan = {
  topics: Scope[]
  extras: Record<string, { label: string; test: string }>
  guide: { first: string; mode: string; warning: string }
}
type Content = { title: string; solution: string; context: string; acceptance: string; area: string }
type Match = Content & { id: string; version: number; status: string; score: number; exact: boolean }
type Draft = { token: string; content: Content; candidates: Match[] }
type Input = { props: Props; call: Call; d: Detail }
type Selection = { cause: string; kind: Kind; checks: string[] }

export function Reuse(input: Input) {
  const [open, show] = useState(false)
  const { can } = useAccess()
  const r = input.d.record
  if (r.state !== '已验证' || input.d.revision !== r.current || r.demo || !can('analysis')) return null
  return (
    <>
      <button className="secondary" onClick={() => show(true)}>
        <Sparkles size={15} />
        提炼项目经验
      </button>
      {open && <Desk {...input} close={() => show(false)} />}
    </>
  )
}

function Wording({ data, kind, other }: { data: Content; kind: Kind; other?: Content }) {
  const changed = (field: keyof Content) => (other && data[field] !== other[field] ? 'du-changed' : undefined)
  return (
    <div className="du-copy">
      <strong className={changed('title')}>{data.title}</strong>
      <b>适用场景</b>
      <p className={changed('context')}>{data.context}</p>
      <b>{kind === '产品需求' ? '产品需求与复现步骤' : '排查方法与合成用例'}</b>
      <p className={changed('solution')}>{data.solution}</p>
      <b>验收标准</b>
      <p className={changed('acceptance')}>{data.acceptance}</p>
    </div>
  )
}

function Desk({ props, call, d, close }: Input & { close: () => void }) {
  const { can, team } = useAccess()
  const [plan, load] = useState<Plan>()
  const [draft, show] = useState<Draft>()
  const [input, choose] = useState<Selection>()
  const [existing, select] = useState('')
  const [busy, lock] = useState(false)
  const [ack, confirm] = useState(false)
  const [queue, setQueue] = useState(team)
  const [error, fail] = useState('')
  const [model, prioritize] = useState(false)
  const [reload, refresh] = useState(0)
  const r = d.record
  const scope = plan?.topics.find((s) => s.cause === input?.cause)
  const bound = scope?.links.find((v) => v.kind === input?.kind)
  const target = draft?.candidates.find((t) => t.id === existing)
  const equivalent = draft?.candidates.some((t) => t.exact)
  const active = input?.kind || kinds[0]
  useEffect(() => {
    let alive = true
    load(undefined)
    fail('')
    show(undefined)
    confirm(false)
    select('')
    void call<Plan>('reusePlan', { ...identity(r), model })
      .then((p) => {
        if (!alive) return
        load(p)
        choose((last) => {
          const selected =
            p.topics.find((x) => x.cause === (model ? p.guide.first : last?.cause)) || p.topics[0]
          return selected
            ? { kind: last?.kind || kinds[0], cause: selected.cause, checks: selected.checks }
            : undefined
        })
      })
      .catch((e) => {
        if (alive) fail(e.message)
      })
    return () => {
      alive = false
    }
  }, [call, r, model, reload])
  useEffect(() => {
    if (!plan || !input || bound) return
    let alive = true
    show(undefined)
    select('')
    confirm(false)
    fail('')
    void call<Draft>('reuseDraft', { ...identity(r), ...input })
      .then((v) => {
        if (alive) show(v)
      })
      .catch((e) => {
        if (alive) fail(e.message)
      })
    return () => {
      alive = false
    }
  }, [call, r, input, plan, bound])
  function change(next: Partial<Selection>) {
    if (!input || busy) return
    fail('')
    show(undefined)
    confirm(false)
    select('')
    choose({ ...input, ...next })
  }
  async function send() {
    if (!draft || !input || !ack || busy || bound) return
    lock(true)
    fail('')
    try {
      const reply = await call<{ mode: string }>(target ? 'reuseLink' : 'reusePublish', {
        ...identity(r),
        ...input,
        item: target?.id,
        edition: target?.version,
        token: draft.token,
        confirmed: ack,
        queue,
      })
      props.message(reply.mode + (target ? ' · ' + target.title : ' · ' + draft.content.title))
      confirm(false)
      refresh((n) => n + 1)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  const keys = new Map(d.facts.items.map((v) => [v.ref, keyLabel(v.key)]))
  function open(link: Link) {
    close()
    if (link.pending) props.reuse('review', link.pending)
    else if (link.item) props.reuse(link.kind === '产品需求' ? 'product' : 'knowledge', link.item)
  }
  const prompt = target ? '已确认适用范围和现有验收项一致' : '已核对合成示例、适用范围和共享全文'
  return (
    <Overlay
      size="du-pop"
      onClose={() => {
        if (!busy) close()
      }}
      title={
        <>
          <Sparkles size={17} />
          提炼项目经验
        </>
      }
      footer={
        <>
          {error && (
            <span className="du-error" role="alert">
              {error}{' '}
              <button className="link" onClick={() => refresh((n) => n + 1)}>
                重新读取
              </button>
            </span>
          )}
          {input && !bound && draft && can('share') && (
            <>
              <label className="mt-check">
                <input
                  type="checkbox"
                  checked={ack}
                  disabled={busy}
                  onChange={(e) => confirm(e.target.checked)}
                />
                {prompt}
              </label>
              {!team && !target && (
                <label className="mt-check">
                  <input
                    type="checkbox"
                    checked={queue}
                    disabled={busy}
                    onChange={(e) => {
                      setQueue(e.target.checked)
                      confirm(false)
                    }}
                  />
                  先提交复核
                </label>
              )}
            </>
          )}
          <div className="dl-gap" />
          <button className="secondary" disabled={busy} onClick={close}>
            关闭
          </button>
          {bound ? (
            <button className="primary" onClick={() => open(bound)}>
              {bound.pending ? '查看共享复核' : '查看已关联条目'} <CornerUpRight size={14} />
            </button>
          ) : can('share') ? (
            <button
              className="primary"
              disabled={busy || !ack || !draft || (!!equivalent && !target)}
              onClick={send}
            >
              {busy ? <Spinner /> : target ? <Link2 size={15} /> : <BookOpenCheck size={15} />}
              {target
                ? '确认关联'
                : team || queue
                  ? '提交共享复核'
                  : active === '产品需求'
                    ? '登记待评估需求'
                    : '发布解决方案'}
            </button>
          ) : (
            <small>当前账户可预览，提报需要共享权限</small>
          )}
        </>
      }
    >
      <div className="du-wrap">
        <div className="du-provenance">
          <ShieldCheck size={16} />
          本项目 · 调查 {abbreviated(r.id)}　R{r.current} · 已验证
          <span>编号、业务键和凭据留在本项目。共享稿仅使用通用表述与合成数值。</span>
        </div>
        {!plan ? (
          !error && <Spinner />
        ) : !scope || !input ? (
          <p>没有可提炼的原因</p>
        ) : (
          <div className="du-panels">
            <div className="du-left">
              <header>
                <h3>已核实原因</h3>
                <small>{plan.guide.mode}</small>
              </header>
              {plan.topics.map((s) => (
                <button
                  className="du-topic"
                  disabled={busy}
                  aria-pressed={input.cause === s.cause}
                  key={s.cause}
                  onClick={() => change({ cause: s.cause, checks: s.checks })}
                >
                  <span>
                    <strong>{s.cause}</strong>
                    <small>
                      {s.refs.length
                        ? s.refs.length + ' 项' + (s.parts ? ' · ' + s.parts + ' 段' : '')
                        : s.scope}
                      {s.links.length ? ' · 已处理 ' + s.links.length + ' 类' : ''}
                    </small>
                  </span>
                  <ChevronRight size={15} />
                </button>
              ))}
              {props.model && plan.topics.length > 1 && !model && (
                <button className="link" disabled={busy} onClick={() => prioritize(true)}>
                  <Sparkles size={15} />
                  建议优先处理项
                </button>
              )}
              {model && (
                <small>
                  {plan.guide.warning ||
                    '建议优先 · ' + plan.guide.first + '。模型仅使用受控类别和验收项名称。'}
                </small>
              )}
              <details>
                <summary>项目内依据 · {scope.scope}</summary>
                {scope.refs.length ? (
                  <div className="du-refs">
                    {scope.refs.map((k) => (
                      <div key={k}>
                        {keys.get(k)}
                        <small>{k}</small>
                      </div>
                    ))}
                  </div>
                ) : (
                  <small>只按调查整体提炼，未将多项原因归给任一笔原记录。</small>
                )}
              </details>
              {!bound && scope.checks.length > 0 && (
                <>
                  <h3>
                    <ListChecks size={16} />
                    附加验收项
                  </h3>
                  {scope.checks.map((k) => (
                    <label className="mt-check" key={k} title={plan.extras[k].test}>
                      <input
                        type="checkbox"
                        disabled={busy}
                        checked={input.checks.includes(k)}
                        onChange={(e) =>
                          change({
                            checks: e.target.checked
                              ? [...input.checks, k]
                              : input.checks.filter((x) => x !== k),
                          })
                        }
                      />
                      {plan.extras[k].label}
                    </label>
                  ))}
                </>
              )}
            </div>
            <div className="du-body">
              <div className="dl-filters">
                {kinds.map((k, i) => (
                  <button
                    key={k}
                    aria-pressed={active === k}
                    disabled={busy}
                    onClick={() => change({ kind: k })}
                  >
                    {i ? <Workflow size={15} /> : <FileCheck2 size={15} />}
                    {k}
                  </button>
                ))}
              </div>
              {bound ? (
                <div className="du-bound">
                  <strong>{bound.title}</strong>
                  <p>
                    {bound.status}{' '}
                    {bound.edition ? ' · 关联时 V' + bound.edition + ' · 当前 V' + bound.version : ''}
                  </p>
                  <p>
                    {bound.pending
                      ? '待另一位成员核对脱敏内容，当前尚未发布。'
                      : '此原因已关联同类条目，可继续整理其他原因。'}
                  </p>
                </div>
              ) : !draft ? (
                !error && <Spinner />
              ) : (
                <>
                  {draft.candidates.length > 0 && (
                    <div className="du-near">
                      <h3>相近条目 · {draft.candidates.length}</h3>
                      {draft.candidates.map((v) => (
                        <button
                          className="du-target"
                          key={v.id}
                          disabled={busy}
                          aria-pressed={v.id === existing}
                          onClick={() => {
                            select(v.id === existing ? '' : v.id)
                            confirm(false)
                          }}
                        >
                          <span>
                            {v.title}
                            <small>
                              V{v.version} · {v.status} ·{' '}
                              {v.exact ? '正文相同' : '标题与模块相似度 ' + v.score + '%'}
                            </small>
                          </span>
                          <b>{v.id === existing ? '取消关联' : '比对条目'}</b>
                        </button>
                      ))}
                      {equivalent && !target && <small>存在相同正文，请先比对已有版本。</small>}
                    </div>
                  )}
                  {target && !target.exact && (
                    <small className="du-instruction">
                      高亮段落有差异，请特别确认原条目的适用条件和验收标准。
                    </small>
                  )}
                  <div className={'du-comparison' + (target ? ' du-two' : '')}>
                    <div>
                      <h3>
                        {target ? '本次草稿' : '将共享的全文'} · {draft.content.area}
                      </h3>
                      <Wording data={draft.content} kind={active} other={target} />
                    </div>
                    {target && (
                      <div>
                        <h3>
                          已有条目 · V{target.version} · {target.area}
                        </h3>
                        <Wording data={target} kind={active} other={draft.content} />
                      </div>
                    )}
                  </div>
                  <small>
                    {target
                      ? '仅建立来源关联，保留已有条目内容。' +
                        (active === '产品需求' ? '将在需求池登记当前项目受影响。' : '')
                      : '该稿由已验证原因和勾选的边界生成。' +
                        (team ? '团队模式下须经另一位成员复核。' : '') +
                        '现场的具体处置和凭据留在调查内。'}
                  </small>
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </Overlay>
  )
}
