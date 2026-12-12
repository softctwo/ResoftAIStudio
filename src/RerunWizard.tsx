import { useRef, useState } from 'react'
import {
  ArrowRight,
  Check,
  ChevronRight,
  FileSpreadsheet,
  GitBranch,
  LockKeyhole,
  Search,
  Upload,
} from 'lucide-react'
import { count, sizes, uploadFile } from './batch'
import { formatTime } from './domain'
import {
  bindings,
  fingerprint,
  label,
  post,
  sourceLabel,
  type Catalog,
  type Changes,
  type Doc,
  type Preview,
  type Task,
} from './rerun'

export function Selection({
  items,
  docs,
  limit,
  ids,
  choose,
}: {
  items: Task[]
  docs: Record<string, Doc>
  limit: number
  ids: string[]
  choose: (v: string[]) => void
}) {
  const [query, search] = useState('')
  const [visible, more] = useState(50)
  const [kind, scope] = useState('')
  const [only, toggle] = useState(false)
  const [active, filter] = useState(false)
  const rows = items.filter(
    (s) =>
      (!kind || kind === s.kind) &&
      (!only || s.previous.risks || s.previous.gap || s.previous.caution) &&
      (!active || ids.includes(s.id)) &&
      [s.name, s.scope, s.date, s.family, s.id, label[s.kind], ...s.inputs.map((a) => docs[a.source.id].name)]
        .join(' ')
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  )
  function related(seed: Task) {
    const selected = new Set([seed.id])
    const refs = new Set(seed.inputs.filter((a) => !a.locked).map((a) => a.source.id))
    const producers = new Set<string>()
    let change = true
    while (change) {
      change = false
      for (const row of items) {
        if (row.demo !== seed.demo || (row.date && seed.date && row.date !== seed.date)) continue
        if (
          !selected.has(row.id) &&
          !row.inputs.some(
            (a) => !a.locked && (refs.has(a.source.id) || producers.has(docs[a.source.id].upstream)),
          )
        )
          continue
        if (!selected.has(row.id)) {
          selected.add(row.id)
          change = true
        }
        if (row.kind === 'extract' && !producers.has(row.family)) {
          producers.add(row.family)
          change = true
        }
      }
    }
    return [...selected]
  }
  const matching = rows.map((s) => s.id)
  const all = matching.length > 0 && matching.every((id) => ids.includes(id))
  return (
    <>
      <div className="rr-tools">
        <label className="bc-search">
          <Search size={16} />
          <input
            aria-label="搜索复测范围"
            placeholder="名称、报告日或上轮材料"
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </label>
        <select aria-label="检查类型" value={kind} onChange={(e) => scope(e.target.value)}>
          <option value="">全部检查</option>
          {Object.entries(label).map(([k, v]) => (
            <option value={k} key={k}>
              {v}
            </option>
          ))}
        </select>
        <label>
          <input type="checkbox" checked={only} onChange={(e) => toggle(e.target.checked)} />
          有异常或需复核
        </label>
        <label>
          <input type="checkbox" checked={active} onChange={(e) => filter(e.target.checked)} />
          仅看已选
        </label>
      </div>
      <div className="rr-list">
        <div className="rr-cols rr-head">
          <label>
            <input
              type="checkbox"
              aria-label="选择筛选结果"
              checked={all}
              disabled={!matching.length}
              onChange={() =>
                choose(all ? ids.filter((i) => !matching.includes(i)) : [...new Set([...ids, ...matching])])
              }
            />
            检查范围 · {rows.length}
          </label>
          <span>上轮输入材料</span>
          <span>上轮结果</span>
          <span>快捷选择</span>
        </div>
        {rows.slice(0, visible).map((s) => {
          const marked = ids.includes(s.id)
          const shared = related(s)
          return (
            <div className={'rr-cols rr-entry' + (marked ? ' picked' : '')} key={s.id}>
              <label>
                <input
                  type="checkbox"
                  aria-label={'选择 ' + s.name}
                  checked={marked}
                  onChange={() => choose(marked ? ids.filter((id) => id !== s.id) : [...ids, s.id])}
                />
                <span>
                  <small>
                    <b>{label[s.kind]}</b> · R{s.revision}
                    {s.demo ? ' · 合成演练' : ''}
                  </small>
                  <strong>{s.name}</strong>
                  <small>
                    {s.date || '执行于 ' + formatTime(s.created)} · {s.family.slice(0, 8)}
                  </small>
                </span>
              </label>
              <div>
                {s.inputs.slice(0, 2).map((a) => (
                  <span
                    className="rr-trunc"
                    key={a.role}
                    title={a.role + ' · ' + docs[a.source.id].name + ' · ' + sourceLabel(a.source)}
                  >
                    {a.locked && <LockKeyhole size={12} />} {docs[a.source.id].name}
                  </span>
                ))}
                {s.inputs.length > 2 && <small>共 {s.inputs.length} 个来源</small>}
              </div>
              <div title={s.previous.measure}>
                <b className={s.previous.risks ? 'rr-warn' : ''}>
                  {s.previous.risks
                    ? (s.kind === 'batch' ? '差异及违规 ' : '异常 ') + count(s.previous.risks)
                    : '无异常'}
                </b>
                <small>
                  {s.previous.gap
                    ? '覆盖待核'
                    : s.previous.caution
                      ? '待核实'
                      : count(s.previous.rows) + ' 条'}
                </small>
              </div>
              {shared.length > 1 ? (
                <button
                  className="link"
                  title="选中相同材料及关联的下游检查"
                  onClick={() => choose([...new Set([...ids, ...shared])])}
                >
                  关联 {shared.length} 项
                </button>
              ) : (
                <small>独立检查</small>
              )}
            </div>
          )
        })}
        {rows.length > visible && (
          <div className="rr-more">
            <button className="link" onClick={() => more((v) => v + 50)}>
              展示后续检查 · 剩余 {rows.length - visible} 项
            </button>
          </div>
        )}
        {!rows.length && <div className="rr-empty">没有匹配的检查。请调整筛选条件。</div>}
      </div>
      <div className="rr-note">
        只列各系列最近完成的记录。同一报告日可组合 {limit} 项检查。关联选择包括同源任务和联调的下游检查。
      </div>
    </>
  )
}

type Props = {
  project: string
  tasks: Task[]
  docs: Record<string, Doc>
  catalog: Catalog
  changes: Changes
  set: (c: Changes) => void
  busy: boolean
  run: (job: () => Promise<void>) => Promise<void>
  reload: (c: Catalog) => void
}
export function Replacements({ project, tasks, docs, catalog, changes, set, run, busy, reload }: Props) {
  const { direct, automatic, locked } = bindings(tasks, docs)
  const [status, progress] = useState('')
  const files = useRef<HTMLInputElement>(null)
  const [chosen, focus] = useState('')
  const pending = tasks.filter(
    (s) =>
      !s.inputs.some(
        (a) => !a.locked && (changes[a.source.id] || automatic.some((t) => t.doc.id === a.source.id)),
      ),
  )
  async function upload(items: File[]) {
    const next = { ...changes }
    const mapping = items.map((file) => {
      const match = direct.filter((t) => (chosen ? t.doc.id === chosen : t.doc.name === file.name))
      if (match.length !== 1) throw Error('「' + file.name + '」未能唯一匹配上轮文件，请用单行上传明确指定')
      return { file, key: match[0].doc.id }
    })
    if (new Set(mapping.map((m) => m.key)).size !== mapping.length)
      throw Error('同一材料只可指定一个修正文件')
    try {
      for (const { file, key } of mapping) {
        const doc = await uploadFile(project, file, (n) => progress(file.name + ' · ' + n + '%'))
        if (doc.sha === docs[key].sha) throw Error('「' + file.name + '」内容与上轮一致')
        if (doc.format !== docs[key].format) throw Error('请沿用原文件格式和表头')
        next[key] = doc.id
      }
    } finally {
      progress('')
      const c = await post<Catalog>(project, 'index')
      reload({ ...catalog, materials: c.materials })
      set(next)
    }
  }
  function input(id: string) {
    focus(id)
    if (files.current) {
      files.current.multiple = !id
      files.current.click()
    }
  }
  return (
    <>
      <input
        hidden
        type="file"
        ref={files}
        accept=".csv,.tsv,.txt,.xlsx"
        onChange={(e) => {
          const selected = Array.from(e.target.files || [])
          e.target.value = ''
          if (selected.length) void run(() => upload(selected))
        }}
      />
      <div className="rr-tools">
        <strong>更换来源文件</strong>
        <span>{status || '工作表、表头行和分隔符沿用上轮'}</span>
        <button className="secondary" disabled={busy} onClick={() => input('')}>
          <Upload size={15} />
          批量匹配同名文件
        </button>
      </div>
      <div className="rr-list">
        {direct.map(({ doc, tasks: used, sheets }) => {
          const current = docs[changes[doc.id]]
          return (
            <div className={'rr-binding' + (current ? ' picked' : '')} key={doc.id}>
              <div>
                <strong>
                  <FileSpreadsheet size={15} /> {doc.name}
                </strong>
                <small>
                  {fingerprint(doc.sha)} · {sizes(doc.size)} · {used.length} 项检查
                </small>
                <small>{sheets.join('、')}</small>
              </div>
              <ArrowRight size={17} />
              <div>
                <select
                  aria-label={'替换 ' + doc.name}
                  disabled={busy}
                  value={changes[doc.id] || ''}
                  onChange={(e) => set({ ...changes, [doc.id]: e.target.value })}
                >
                  <option value="">保留上轮材料</option>
                  {catalog.materials
                    .filter((d) => d.format === doc.format && d.sha !== doc.sha)
                    .map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name} · {fingerprint(d.sha)} · {formatTime(d.created)}
                      </option>
                    ))}
                </select>
                <small>
                  {current
                    ? fingerprint(current.sha) + ' · ' + sizes(current.size)
                    : '选择项目材料或上传新版'}
                </small>
              </div>
              <button
                aria-label={'上传修正文件 ' + doc.name}
                className="secondary"
                onClick={() => input(doc.id)}
                disabled={busy}
              >
                <Upload size={15} />
                上传
              </button>
              <details>
                <summary>查看引用</summary>
                {used.map((s) => (
                  <small key={s.id}>
                    {label[s.kind]} · {s.name}
                  </small>
                ))}
              </details>
            </div>
          )
        })}
      </div>
      {!!automatic.length && (
        <div className="rr-wire">
          <strong>
            <GitBranch size={16} />
            自动传递本次联调结果
          </strong>
          {automatic.map((a) => (
            <span key={a.doc.id}>
              {a.producer?.name} → {a.tasks.map((s) => s.name).join('、')}
            </span>
          ))}
          <small>上游发生拦截时，依赖该结果的任务将跳过。</small>
        </div>
      )}
      {!!locked.length && (
        <div className="rr-locked">
          <LockKeyhole size={15} />
          保留基准　{locked.map((d) => d.name + ' · ' + fingerprint(d.sha)).join('、')}
        </div>
      )}
      {!!pending.length && (
        <div className="rr-note">
          尚未更换输入　
          {pending
            .slice(0, 4)
            .map((s) => s.name)
            .join('、')}
          {pending.length > 4 ? ' 等 ' + pending.length + ' 项' : ''}
        </div>
      )}
    </>
  )
}

export function Review({ view }: { view: Preview }) {
  const docs = view.materials
  return (
    <div className="rr-list">
      {view.steps.map((step, i) => (
        <div key={step.id} className="rr-review">
          <span className="rr-number">{i + 1}</span>
          <div>
            <strong>
              {label[step.kind]} · {step.name}
            </strong>
            <small>
              沿用 R{step.revision}　{step.date}　{step.scope}
            </small>
            {step.inputs.map((a) => (
              <div className="rr-path" key={a.role}>
                <span>
                  {a.role} · {docs[a.source.id].name}
                </span>
                <ChevronRight size={14} />
                {a.locked ? (
                  <b>
                    <LockKeyhole size={13} /> 锁定基准
                  </b>
                ) : a.producer ? (
                  <b>使用第 {view.steps.findIndex((s) => s.id === a.producer) + 1} 步的输出</b>
                ) : a.replacement ? (
                  <b>
                    {docs[a.replacement].name} · {fingerprint(docs[a.replacement].sha)}
                  </b>
                ) : (
                  <span>不变</span>
                )}
              </div>
            ))}
          </div>
          <span className="rr-valid">
            <Check size={15} />
            已预检
          </span>
        </div>
      ))}
    </div>
  )
}
