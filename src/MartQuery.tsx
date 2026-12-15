import { useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ListFilter,
  BookOpen,
  ChevronRight,
  Database,
  FileSearch,
  History,
  LockKeyhole,
  Play,
  ShieldCheck,
  Table2,
} from 'lucide-react'
import MartLookup from './MartLookup'
import MartFind, { dictionaryIntent, type Directory, type Selection } from './MartFind'
import MartAnswer from './MartAnswer'
import MartEvidence from './MartEvidence'
import { type PriorQuestion } from './MartFollow'
import { formatTime } from './domain'
import {
  queryCell,
  queryTitle,
  layers,
  num,
  ready,
  scopeLabel,
  semanticBinding,
  type Binding,
  type Draft,
  type LookupAnswer,
  type LookupPlan,
  type Profile,
  type Scope,
  type QueryLog,
  type QueryPreview,
  type QueryResult,
  type Request,
  type Do,
} from './mart'

type Props = {
  project: string
  view?: string
  select: (id: string) => void
  ai: boolean
  enable: (v: boolean) => void
  question: string
  ask: (value: string) => void
  profile: Profile
  scope: Scope
  bindings: Binding[]
  options: Draft['options']
  model: boolean
  request: Request
  act: Do
  refresh: () => Promise<void>
  logs: QueryLog[]
  test: () => void
}
export default function MartQuery({
  project,
  profile: p,
  view,
  select,
  ai,
  enable,
  question,
  ask,
  scope,
  bindings,
  options,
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
  const [lookup, trace] = useState<{ plan: LookupPlan; answer?: LookupAnswer }>()
  const [history, log] = useState(false)
  const [directory, display] = useState<Selection>()
  const [chosen, remember] = useState<{ directory: Selection; text: string; selected: string }>()
  const [trail, retain] = useState<
    { preview: QueryPreview; answer: QueryResult; index: number; split: string }[]
  >([])
  const group = trail.at(-1)
  const [turns, setTurns] = useState<PriorQuestion[]>([])
  const last = turns.at(-1)
  const [dimension, setDimension] = useState('')
  const decimalSummary = preview?.plan.aggregate && ['sum', 'avg'].includes(preview.plan.operation)
  const input = useRef<HTMLTextAreaElement>(null)
  const resultArea = useRef<HTMLDivElement>(null)
  const reveal = () =>
    requestAnimationFrame(() => {
      const pane = resultArea.current
      const target = pane?.querySelector('.mt-answer') ?? pane?.querySelector('.mt-query-preview')
      if (
        target &&
        (target.getBoundingClientRect().top < 70 ||
          target.getBoundingClientRect().top > window.innerHeight - 140)
      )
        target.scrollIntoView({ block: 'center' })
    })
  const v = p.views.find((x) => x.id === selected)!
  const bound = bindings.find((x) => x.id === selected)
  const binding = bound && semanticBinding(bound)
  const role = binding?.fields ?? v.fields
  const label = (r: string, fallback: string) => {
    const col = role?.[r]
    const title = v.titles[col]
    return title && Object.values(v.titles).filter((name) => name === title).length === 1
      ? title
      : col || fallback
  }
  const amount = label('value', v.layer === 'report' ? '指标值' : '余额')
  const keyName = label('key', v.layer === 'report' ? '指标代码' : '借据号')
  const classification = label('state', '风险分类')
  const linked = bindings.filter((b) => p.views.some((x) => x.id === b.id && x.layer !== 'report'))
  const canTrace =
    !!bound &&
    v.layer !== 'report' &&
    !!role?.key &&
    linked.length > 1 &&
    linked.some((b) => p.views.some((x) => x.id === b.id && x.layer === 'mart'))
  const formatExample = role?.value ? [`按机构检查${amount}格式`] : []
  const examples =
    v.layer === 'report'
      ? [
          `按机构和币种汇总${amount}`,
          `按${keyName}统计笔数`,
          `查重复${keyName}`,
          ...formatExample,
          '查看前 20 条明细',
        ]
      : [
          role?.value && role?.currency ? `按机构和币种汇总${amount}` : '按机构统计笔数',
          role?.value && role?.currency ? '按机构查余额最高的前两笔' : '本批次有多少笔',
          ...(role?.key ? [`查重复${keyName}`] : []),
          ...(canTrace && p.demo ? ['追查借据号 000204'] : []),
          ...(role?.state ? [`按机构统计${classification}空值率`] : []),
          ...formatExample,
          ...(role?.key ? [`按机构统计${keyName}去重笔数`] : []),
          '查看前 20 条明细',
        ]
  const reset = (s: string) => {
    display(undefined)
    remember(undefined)
    ask(s)
    retain([])
    setTurns([])
    setDimension('')
    show(undefined)
    result(undefined)
  }
  const follow = (text: string) =>
    act('核对追问范围', async () => {
      if (!answer?.followKey || !preview || group) return
      const next = await request<QueryPreview>('followPlan', {
        followKey: answer.followKey,
        profile: p.id,
        question: text,
      })
      setTurns([...turns, { preview, answer, text }])
      show(next)
      result(undefined)
      setDimension('')
      reveal()
    })
  const prior = (index: number) => {
    const previous = turns[index]
    if (!previous) return
    show(previous.preview)
    result(previous.answer)
    setTurns(turns.slice(0, index))
    setDimension('')
    reveal()
  }
  const insertColumn = (column: string) => {
    const box = input.current
    if (!box) return
    const start = box.selectionStart
    const value = question.slice(0, start) + column + question.slice(box.selectionEnd)
    if (value.length > 240) return
    reset(value)
    requestAnimationFrame(() => {
      box.focus()
      box.setSelectionRange(start + column.length, start + column.length)
    })
  }
  const locate = (index: number, split = '') =>
    act('核对所选分组', async () => {
      if (!answer?.detailKey || !preview) return
      const child = await request<QueryPreview>('detailPlan', {
        detailKey: answer.detailKey,
        position: index,
        cells: answer.rows[index],
        split,
      })
      retain([...trail, { preview, answer, index, split }])
      setDimension('')
      show(child)
      result(undefined)
      reveal()
    })
  const back = (level: number) => {
    const target = trail[level]
    if (!target) return
    show(target.preview)
    result(target.answer)
    retain(trail.slice(0, level))
    setDimension(target.split)
    const item = target.split ? 'data-split' : 'data-group'
    requestAnimationFrame(() =>
      resultArea.current?.querySelector<HTMLButtonElement>('[' + item + '="' + target.index + '"]')?.focus(),
    )
  }
  const previewLookup = (text: string) =>
    act('核对跨层取数范围', async () => {
      const plan = await request<LookupPlan>('lookupPlan', {
        profile: p.id,
        stamp: p.stamp,
        options,
        scope,
        view: v.id,
        question: text,
        bindings: linked.map(({ id, fields, unit }) => ({ id, fields, unit })),
      })
      trace({ plan })
    })
  const doLookup = () =>
    act('核对各层原值并复读确认', async () => {
      if (!lookup) return
      try {
        const details = await request<LookupAnswer>('lookup', { token: lookup.plan.token, confirmed: true })
        trace({ plan: lookup.plan, answer: details })
      } catch (e) {
        trace(undefined)
        throw e
      }
      await refresh()
    })
  const search = (page = 0, view?: string, text = question) =>
    act('查找项目登记字典', async () => {
      const data = await request<Directory>('find', {
        profile: p.id,
        stamp: p.stamp,
        question: text,
        page,
        view,
        bindings: Object.fromEntries(bindings.map((b) => [b.id, semanticBinding(b)])),
      })
      const previous = view ? (directory?.previous ?? directory?.result) : undefined
      reset(text)
      display({ result: data, view, previous })
      requestAnimationFrame(() => {
        const element = resultArea.current?.querySelector<HTMLElement>('.mt-find')
        if (element && element.getBoundingClientRect().top > window.innerHeight - 210)
          element.scrollIntoView({ block: 'start' })
      })
    })
  const choose = (id: string, text: string) => {
    if (!directory) return
    select(id)
    reset(text)
    remember({ directory, text: question, selected })
    requestAnimationFrame(() => input.current?.focus())
  }
  const restore = () => {
    if (!chosen) return
    select(chosen.selected)
    reset(chosen.text)
    display(chosen.directory)
  }
  const finding = dictionaryIntent(question)
  const sample = p.views.find((x) => x.layer === 'mart') ?? v
  const probe = p.views.find((x) => x.layer === 'source') ?? sample
  const field = (r: string) => {
    const c = bindings.find((b) => b.id === sample.id)?.fields[r] || sample.fields[r]
    return c ? sample.titles[c] || c : ''
  }
  const examplesByField = [field('key'), field('state')].filter(Boolean)
  const suggestions = finding
    ? [
        '有哪些表',
        field('value') ? field('value') + '在哪些表' : '金额单位是什么',
        examplesByField.length === 2 ? '哪些表同时有' + examplesByField.join('和') : '找字段 机构',
        probe.label + '有哪些字段',
        probe.layer === 'source' && field('value')
          ? '在源系统中按机构和币种汇总' + field('value')
          : '在' + probe.label + '中按机构统计笔数',
      ]
    : examples
  const plan = () =>
    finding
      ? search()
      : /^(?:请|帮我|请帮我)?(?:追查|追踪|追溯|跨层核对)/.test(question.trim())
        ? previewLookup(question)
        : act('解析问题并核验视图', async () => {
            show(undefined)
            result(undefined)
            show(
              await request<QueryPreview>('queryPlan', {
                profile: p.id,
                stamp: p.stamp,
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
        reveal()
      } catch (e) {
        show(undefined)
        // A failed recount invalidates the branch. Return to a fresh question.
        retain([])
        setTurns([])
        setDimension('')
        throw e
      }
      await refresh()
    })
  if (lookup)
    return (
      <MartLookup
        {...lookup}
        run={doLookup}
        back={() => {
          trace(undefined)
          reveal()
        }}
        test={test}
      />
    )
  const activeView = finding ? directory?.view : selected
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
            className={x.id === activeView ? 'on' : ''}
            aria-pressed={x.id === activeView}
            onClick={() => {
              log(false)
              if (finding) {
                search(0, x.id)
                return
              }
              select(x.id)
              reset(question)
            }}
          >
            <Table2 size={16} />
            <span>
              {x.label}
              <small>{x.table}</small>
            </span>
            {x.id === activeView && <ChevronRight size={16} />}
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
                      <small>{l.operationLabel || l.operation}</small>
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
        <div className="mt-query-main" ref={resultArea}>
          <div className="mt-heading">
            <h3>
              <Database size={17} />
              {finding ? p.label : v.label}
              <span className="mt-pill">{finding ? '项目字典' : layers[v.layer]}</span>
            </h3>
            <div className="mt-line">
              {finding ? (
                <button className="link" onClick={() => reset('')}>
                  <ArrowLeft size={14} />
                  返回问数
                </button>
              ) : (
                <span className="mt-muted">
                  {v.engine === 'dbx'
                    ? 'dbx · ' + v.dialect
                    : v.engine === 'fixture'
                      ? '演练 · SQLite'
                      : 'SQLite'}{' '}
                  · {binding ? '联测口径' : '视图口径'} · {binding?.unit ?? v.unit}
                </span>
              )}
              <button className="link" onClick={test}>
                配置联测
                <ArrowRight size={14} />
              </button>
            </div>
          </div>
          {group ? (
            <section className="mt-parent-result">
              <div className="mt-heading">
                <div className="mt-line">
                  {trail.length > 1 && (
                    <button className="link" onClick={() => back(trail.length - 1)}>
                      <ArrowLeft size={15} />
                      返回上一级
                    </button>
                  )}
                  <button className="link" onClick={() => back(0)}>
                    {trail.length === 1 && <ArrowLeft size={15} />}
                    返回原汇总
                  </button>
                </div>
                <small>上次查询 · {group.answer.digest.slice(0, 12)}</small>
              </div>
              <strong>{last ? group.preview.plan.summary : question}</strong>
              <div className="mt-group-fields">
                {group.answer.headers.map((h, k) => (
                  <div key={h + k}>
                    <small title={h}>{h.replace(/^\S+/, (key) => v.titles[key] || key)}</small>
                    <b>{queryCell(h, group.answer.rows[group.index][k], role?.value)}</b>
                  </div>
                ))}
              </div>
            </section>
          ) : last && preview?.plan.follow ? (
            <section className="mt-thread" aria-label="追问记录">
              <div className="mt-heading">
                <div className="mt-line">
                  <button type="button" className="link" onClick={() => prior(turns.length - 1)}>
                    <ArrowLeft size={15} />
                    返回上一问
                  </button>
                  {turns.length > 1 && (
                    <button type="button" className="link" onClick={() => prior(0)}>
                      回到首问
                    </button>
                  )}
                  <button
                    type="button"
                    className="link"
                    onClick={() => {
                      reset('')
                      requestAnimationFrame(() => input.current?.focus())
                    }}
                  >
                    新问题
                  </button>
                </div>
                <small>
                  第 {preview.plan.follow.step} / 4 次追问 · {preview.plan.follow.action}
                </small>
              </div>
              <div className="mt-thread-list">
                <span>{question}</span>
                {turns.map((turn, index) => (
                  <span key={index}>
                    <ChevronRight size={14} />
                    {turn.text}
                  </span>
                ))}
              </div>
              <small>
                沿用上问的视图、报告日、机构、批次和 {preview.plan.follow.inherited} 个筛选条件。
                {answer ? '已重新取数。' : '将重新读取完整范围，结果可能与上次不同。'}
              </small>
              <details>
                <summary>上一问的统计口径与结果摘要</summary>
                <p>{preview.plan.follow.previous}</p>
                <small>结果摘要　{last.answer.digest.slice(0, 16)}</small>
              </details>
            </section>
          ) : (
            <>
              {chosen && !preview && (
                <div className="mt-find-selection mt-heading">
                  <span>
                    已选 {v.label} · {v.table}　请核对范围与口径
                  </span>
                  <button className="link" onClick={restore}>
                    <ArrowLeft size={14} />
                    返回查找结果
                  </button>
                </div>
              )}
              <div className="mt-composer">
                <textarea
                  ref={input}
                  value={question}
                  maxLength={240}
                  rows={2}
                  placeholder="输入中文问题，例如按机构和币种汇总贷款余额"
                  aria-label="数据库问题"
                  onChange={(e) => reset(e.target.value)}
                  onKeyDown={(e) => {
                    if (
                      e.key === 'Enter' &&
                      (e.ctrlKey || e.metaKey) &&
                      !e.nativeEvent.isComposing &&
                      question.trim() &&
                      (finding || ready(scope))
                    ) {
                      e.preventDefault()
                      plan()
                    }
                  }}
                />
                <div className="mt-heading">
                  {finding ? (
                    <small>可按业务名称、物理列名或指定系统查找</small>
                  ) : model ? (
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
                  <div className="mt-line">
                    {!finding && !preview && (
                      <button className="link" onClick={() => search(0, undefined, '有哪些表')}>
                        <BookOpen size={15} />
                        找表找字段
                      </button>
                    )}
                    <button
                      className="primary"
                      onClick={plan}
                      disabled={!question.trim() || (!finding && !ready(scope))}
                    >
                      <FileSearch size={16} />
                      {finding ? '查登记字典' : '预览查询'}
                    </button>
                  </div>
                </div>
              </div>
              <div className="mt-examples">
                {[...new Set(suggestions.filter((s) => s.length <= 240))].map((x) => (
                  <button key={x} onClick={() => (finding ? search(0, undefined, x) : reset(x))}>
                    {x}
                  </button>
                ))}
              </div>
            </>
          )}
          {directory && (
            <MartFind
              selection={directory}
              profile={p}
              search={search}
              pick={choose}
              change={(text) => search(0, undefined, text)}
              back={() => {
                if (directory.previous) display({ result: directory.previous })
              }}
            />
          )}
          {!finding && !ready(scope) && <div className="mt-warning">请先选择报告日、机构和批次。</div>}
          {preview && (
            <section className={answer ? 'mt-query-preview mt-confirmed' : 'mt-query-preview'}>
              <div className="mt-heading">
                <h3>
                  <ShieldCheck size={17} />
                  <span title={preview.plan.summary}>{queryTitle(preview.plan, v)}</span>
                </h3>
                <span className="mt-pill">{preview.engine}</span>
              </div>
              {preview.plan.filters.length > 0 && (
                <div className="mt-filter-chain" aria-label="筛选条件">
                  <ListFilter size={15} />
                  {preview.plan.filters.map((f, i) => (
                    <span key={i} title={f.field}>
                      {preview.plan.follow && (
                        <small>{i < preview.plan.follow.inherited ? '沿用' : '新增'}</small>
                      )}
                      <b>
                        {v.titles[f.field] || f.field} {f.operator} {f.operand}
                        {f.field === role?.value ? (binding?.unit ?? v.unit) : ''}
                      </b>
                      <small>
                        {preview.plan.exact.some(([col]) => col === f.field && f.operator === '=')
                          ? '库内精确筛选'
                          : '沙箱核对'}
                      </small>
                    </span>
                  ))}
                </div>
              )}
              {preview.plan.operation.startsWith('filled') && (
                <small>已填表示字段有值。字段取值是否合规仍需按采集规范校验。</small>
              )}
              {!answer && (
                <div className="mt-muted">
                  {scopeLabel(preview.scope)} ·{' '}
                  {preview.plan.exception
                    ? preview.plan.exception.check === 'present'
                      ? '在库内核对整组笔数，仅传回已填明细。'
                      : '在库内核对整组笔数，仅传回异常明细。'
                    : preview.plan.operation === 'badAmount'
                      ? '在库内检查十进制格式。空值、非数字、整数超过 26 位或小数超过 12 位都记为异常。'
                      : decimalSummary
                        ? '在库内分币种汇总笔数和金额。校验十进制格式和全量笔数，仅传回分组结果。'
                        : preview.plan.aggregate
                          ? '在数据库内汇总，核对范围和总笔数，仅传回分组结果。'
                          : '先读取范围内的必要列，在沙箱内精确计算。'}
                  最多显示 {preview.plan.limit} 行。
                  {['empty', 'nullRate', 'nullCount', 'filled', 'filledCount', 'filledRate'].includes(
                    preview.plan.operation,
                  )
                    ? 'NULL、空串及仅含半角空格、制表符或换行的内容按空值统计。'
                    : ''}
                </div>
              )}
              {preview.plan.control && (
                <div className={answer ? 'mt-recount checked' : 'mt-recount'}>
                  <ShieldCheck size={15} />
                  {preview.plan.control.split
                    ? answer
                      ? '全部子组复算后，笔数和所选统计值与上一级一致。'
                      : '将按所选维度重新汇总。与上一级核对一致后才显示结果。'
                    : answer
                      ? '笔数和所选统计值与原分组一致。'
                      : '将重新读取本组数据，复算相符后才显示明细。'}
                  {preview.plan.exception?.check === 'format' && '按原值说明格式问题。'}
                  {!preview.plan.control.split && preview.plan.control.operation.startsWith('null')
                    ? '仅列出空值记录。'
                    : ''}
                  {!preview.plan.control.split && preview.plan.control.operation.startsWith('filled')
                    ? '仅列出已填记录。'
                    : ''}
                  <small>按当前批次复核，不保证每一笔未变动。</small>
                </div>
              )}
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
          {answer && preview ? (
            <MartAnswer
              key={answer.id}
              preview={preview}
              answer={answer}
              view={v}
              role={role}
              dimension={dimension}
              setDimension={setDimension}
              canTrace={canTrace}
              previewLookup={previewLookup}
              locate={locate}
              follow={follow}
              demo={p.demo}
            >
              <MartEvidence
                project={project}
                view={v}
                preview={preview}
                current={answer}
                prior={[...turns, ...trail].map((p) => p.answer)}
                request={request}
                refresh={refresh}
                act={act}
              />
            </MartAnswer>
          ) : (
            !preview &&
            !finding && (
              <div className="mt-help">
                <strong>可以查什么</strong>
                <p>
                  查明细、重复值、空值率和已填率，或按字段汇总、求平均、排名。最多用“且”连接 4
                  个条件，例如“机构为 {scope.orgs[0] || '001'} 且余额小于 0
                  的明细”。可按产品或风险分类细分汇总。金额合计失败时，先按机构检查金额格式。
                  {canTrace && <> 使用“追查业务键 编号”核对当前联测范围内的上游、集市和报文。</>}
                </p>
                <p>
                  金额沿用联测设置，未参加联测的视图采用配置单位。币种始终分开。请输入业务问题，请勿输入
                  SQL、口令或客户信息。
                </p>
              </div>
            )
          )}
          {!group && !last && !finding && (
            <details>
              <summary>已授权的 {v.columns.length} 个字段 · 点击插入列名</summary>
              <div className="mt-tags mt-code-list">
                {v.columns.map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => insertColumn(c)}
                    aria-label={'插入列名 ' + c}
                    disabled={question.length + c.length > 240}
                  >
                    {v.titles[c]} <code>{c}</code>
                  </button>
                ))}
              </div>
            </details>
          )}
        </div>
      )}
    </div>
  )
}
