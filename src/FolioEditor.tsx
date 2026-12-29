import { useEffect, useRef, useState } from 'react'
import {
  BookOpen,
  Check,
  ChevronRight,
  FileDown,
  Files,
  FileUp,
  FolderOpen,
  ListChecks,
  LockKeyhole,
  Save,
  SlidersHorizontal,
  Sparkles,
  Users,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { toFile } from './meeting'
import {
  includesSample,
  clientSelection,
  request,
  type Listing,
  type Form,
  type Checked,
  type Suggestion,
} from './dossier'
import {
  available,
  build,
  getOffice,
  keepVolumes,
  resetShares,
  volume,
  type Option,
  type Picked,
  type Profile,
  type Recommendation,
  type Scratch,
} from './folio'
import { Paper } from './FolioReader'
import './folio.css'

type Props = {
  project: string
  projectName: string
  actor: string
  model: boolean
  data: Listing
  initial: Form
  finish: (form?: Form, prepared?: Checked) => void
}
type State = Form & { folio: Profile }
const macros = ['交接阶段', '成果数量', '未结数量', '高优先级', '编制日期', '问题总数']
export function FolioEditor({ project, projectName, actor, model, data, initial, finish }: Props) {
  const { can } = useAccess()
  const [form, set] = useState<State>(() => {
    const next = build(data, initial)
    if (next.scope !== 'client') return next
    return { ...next, folio: keepVolumes(data, clientSelection(project, data.items, next.selected), next.folio) }
  })
  const [section, select] = useState('')
  const [notes, leave] = useState<Record<string, Picked>>({})
  const [blank, clean] = useState(true)
  const [busy, lock] = useState(false)
  const [status, tell] = useState('')
  const [error, fail] = useState('')
  const [draft, load] = useState<Scratch>()
  const [preview, show] = useState<Checked>()
  const docs = data.writing.documents
  const cfg = form.folio
  const doc = docs.find((x) => x.code === section)
  const chosen = cfg.volumes.find((x) => x.code === section)
  const shared = cfg.volumes.filter((v) => v.share).length
  const included = data.items.filter((x) => form.selected.includes(x.key))
  const delivered =
    form.scope === 'client'
      ? included.filter((x) => clientSelection(project, data.items, [x.key]).length)
      : included
  const mismatch = included.length !== form.selected.length
  const possible = docs.filter((o) => available(o, delivered, data).length)
  const unavailable = cfg.volumes.some((x) => !possible.some((o) => o.code === x.code))
  const sample = includesSample(
    project,
    data.items,
    delivered.map((x) => x.key),
  )
  const ready =
    !busy &&
    !mismatch &&
    !unavailable &&
    !!delivered.length &&
    !!cfg.volumes.length &&
    included.length <= 200 &&
    (form.scope !== 'client' || !!form.projectConfirmed)
  const ask = <T,>(op: string, args: object = {}) => request<T>(project, op, { actor, ...args })
  useEffect(() => {
    let live = true
    void request<Scratch>(project, 'draft', { actor })
      .then((d) => {
        if (live) load(d)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, actor])
  useEffect(() => {
    if (blank) return
    const guard = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [blank])
  function edit(x: Partial<State>) {
    set({ ...form, ...x })
    show(undefined)
    fail('')
    tell('')
    clean(false)
  }
  function settings(update: Partial<Profile>) {
    edit({ folio: { ...cfg, ...update } })
  }
  function remember(c: Picked) {
    leave((old) => ({ ...old, [c.code]: c }))
  }
  function toggle(code: string) {
    const old = cfg.volumes.find((x) => x.code === code)
    if (old) {
      remember(old)
      settings({ volumes: cfg.volumes.filter((x) => x.code !== code) })
    } else {
      const next = { ...(notes[code] || volume(code)), share: false }
      settings({
        volumes: docs.flatMap((o) =>
          o.code === code ? [next] : cfg.volumes.filter((v) => v.code === o.code),
        ),
      })
    }
    select(code)
  }
  function update(v: Partial<Picked>) {
    settings({ volumes: cfg.volumes.map((x) => (x.code === section ? { ...x, ...v } : x)) })
  }
  async function run(job: () => Promise<void>) {
    if (busy) return
    lock(true)
    fail('')
    tell('')
    try {
      await job()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  function apply() {
    finish(form)
  }
  function restore() {
    if (!draft?.form) return
    const x = draft.form
    const selected = x.selected.filter((key) => data.items.some((i) => i.key === key))
    const missing = x.selected.length - selected.length
    if (!blank && !window.confirm('载入已保存的草稿会覆盖当前编排。')) return
    edit({ ...x, selected, projectConfirmed: false })
    leave({})
    select('')
    clean(!missing)
    tell(
      '已载入个人草稿。' +
        (missing ? missing + ' 份原成果已失效，请重新选择范围。' : '请核对当前版本并重新勾选对外分册。'),
    )
  }
  function save() {
    void run(async () => {
      const d = await ask<Scratch>('saveDraft', { ...form, expected: draft?.version })
      load(d)
      clean(true)
      tell('已保存个人草稿 V' + d.version + '。恢复时需重新勾选对外分册。')
    })
  }
  function propose() {
    void run(async () => {
      let selected = form.selected
      if (!selected.length) {
        const pick = await ask<Suggestion>('advise', { stage: form.stage, model: false })
        selected = pick.selected
        if (!selected.length)
          throw Error(
            '当前阶段缺少正式成果。返回候选成果列表手动选择。演练项目请勾选已闭环的联调和测试成果；本地沙箱和离线演练不能当作正式部署回执。',
          )
      }
      const planned = form.scope === 'client' ? clientSelection(project, data.items, selected) : selected
      const p = await ask<Recommendation>('volumePlan', { selected: planned, model })
      const choices = p.items.filter((o) => o.amount > 0)
      const saved = { ...notes, ...Object.fromEntries(cfg.volumes.map((x) => [x.code, x])) }
      leave(saved)
      const volumes = choices.map((o) => saved[o.code] || volume(o.code))
      edit({ selected, folio: { ...cfg, volumes } })
      const first = choices.find((x) => x.code === p.priority)
      select(first?.code || '')
      tell(
        p.mode +
          '，已选 ' +
          volumes.length +
          ' 份。' +
          (first ? '优先核实《' + first.name + '》。' : '') +
          (selected !== form.selected ? '已自动选入本阶段 ' + selected.length + ' 项正式成果。' : ''),
      )
    })
  }
  function readTemplate(file: File) {
    void run(async () => {
      const f = await toFile(file)
      const r = await ask<{ profile: Profile; reset: number }>('volumeRead', {
        filename: f.name,
        data: f.encoded,
      })
      if (!blank && !window.confirm('模板会替换当前编排和说明，保留所选成果。')) return
      edit({ folio: r.profile })
      leave({})
      select('')
      tell(
        '已载入 ' +
          r.profile.volumes.length +
          ' 份编排。' +
          (r.reset ? '已清除 ' + r.reset + ' 个对外勾选，请重新核实。' : '请核实编制日期和成果范围。'),
      )
    })
  }
  function check(one: boolean) {
    void run(async () => {
      const next = one && chosen ? { ...form, folio: { ...cfg, volumes: [chosen] } } : form
      const result = await ask<Checked>('prepare', next)
      if (one) show(result)
      else finish(form, result)
    })
  }
  function dismiss() {
    if (!busy && (blank || window.confirm('放弃未应用的文档编排。已保存的个人草稿仍然保留。'))) finish()
  }
  return (
    <Overlay
      size="fo-window"
      title={
        <>
          <Files size={20} />
          成套文档
        </>
      }
      onClose={dismiss}
      footer={
        <>
          <small className="fo-state">
            {busy ? <Spinner /> : null}
            {delivered.length} 份依据　·　{cfg.volumes.length} 份内部　·　{shared} 份客户
          </small>
          <button className="secondary" disabled={busy} onClick={dismiss}>
            取消
          </button>
          <button
            className="secondary"
            disabled={busy || !draft || !included.length || !cfg.volumes.length || mismatch}
            onClick={save}
          >
            <Save size={15} />
            保存草稿
          </button>
          <button className="secondary" disabled={busy} onClick={apply}>
            返回选取
          </button>
          <button className="primary" disabled={!ready || !form.title.trim()} onClick={() => check(false)}>
            <ListChecks size={16} />
            预检全套
          </button>
        </>
      }
    >
      <div className="fo-tools">
        <button className="primary" onClick={propose} disabled={busy || mismatch}>
          <Sparkles size={15} />
          智能编排
        </button>
        <button
          className="secondary"
          disabled={busy || !draft?.form}
          onClick={restore}
          title={draft?.updated ? formatTime(draft.updated) : '当前项目暂无个人草稿'}
        >
          <FolderOpen size={15} />
          载入草稿{draft?.version ? ' V' + draft.version : ''}
        </button>
        <div className="fo-spacer" />
        {can('internal') && (
          <button
            className="link"
            disabled={busy}
            onClick={() =>
              run(() => getOffice(project, actor, 'volumeExcel', cfg.volumes.length ? { folio: cfg } : {}))
            }
          >
            <FileDown size={15} />
            {cfg.volumes.length ? '导出编排' : 'Excel 模板'}
          </button>
        )}
        <label className="link fo-upload">
          <FileUp size={15} />
          导入编排
          <input
            type="file"
            accept=".xlsx"
            aria-label="导入编排"
            disabled={busy}
            onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (f) readTemplate(f)
            }}
          />
        </label>
      </div>
      {error ? (
        <div className="fo-warning fo-danger" role="alert">
          {error}
        </div>
      ) : (
        status && (
          <div role="status" className="fo-warning fo-info">
            {status}
          </div>
        )
      )}
      {(!included.length || mismatch || unavailable) && (
        <div className="fo-warning">
          {!included.length
            ? '可按当前阶段智能编排，也可返回候选成果手动选择。'
            : mismatch
              ? '部分依据已失效，请返回选取。'
              : '橙色标记的分册缺少对应依据，请移除该分册或补选成果。'}
        </div>
      )}
      <fieldset disabled={busy} className="fo-work">
        <nav>
          <button className={'fo-common' + (!section ? ' on' : '')} onClick={() => select('')}>
            <SlidersHorizontal size={16} />
            共用设置
            <ChevronRight size={16} />
          </button>
          <div className="fo-cap">
            文档目录
            <span>
              {cfg.volumes.length} / {docs.length}
            </span>
          </div>
          {docs.map((o, i) => {
            const present = cfg.volumes.find((v) => v.code === o.code)
            const amount = available(o, delivered, data).length
            return (
              <div
                className={
                  'fo-option' +
                  (o.code === section ? ' on' : '') +
                  (!amount ? (present ? ' fo-missing' : ' fo-empty') : '')
                }
                key={o.code}
              >
                <input
                  type="checkbox"
                  aria-label={'编制' + o.name}
                  checked={!!present}
                  disabled={!present && !amount}
                  onChange={() => toggle(o.code)}
                />
                <button aria-label={'编辑' + o.name} onClick={() => select(o.code)}>
                  <span>
                    {String(i + 1).padStart(2, '0')}　{o.name}
                  </span>
                  <small>
                    {amount
                      ? o.code === 'issue'
                        ? data.counts.open + ' 项未结'
                        : amount + ' 份依据'
                      : '缺少依据'}
                    {present?.share && <b>客户版</b>}
                  </small>
                </button>
              </div>
            )
          })}
        </nav>
        <div className="qa fo-right" key={section}>
          {doc ? (
            <DocumentPanel
              o={doc}
              selected={chosen}
              form={form}
              change={update}
              toggle={() => toggle(doc.code)}
              count={available(doc, delivered, data).length}
              preview={preview}
              inspect={() => check(true)}
            />
          ) : (
            <Common
              form={form}
              data={data}
              edit={edit}
              settings={settings}
              projectName={projectName}
              project={project}
              sample={sample}
            />
          )}
        </div>
      </fieldset>
    </Overlay>
  )
}

function Common({
  form,
  data,
  edit,
  settings,
  projectName,
  project,
  sample,
}: {
  form: State
  data: Listing
  edit: (x: Partial<State>) => void
  settings: (x: Partial<Profile>) => void
  projectName: string
  project: string
  sample: boolean
}) {
  const cfg = form.folio
  const client = form.scope === 'client'
  return (
    <div className="fo-settings">
      <div className="fo-heading">
        <h3>交接范围与版式</h3>
        <small>设置一次，应用于全部分册</small>
      </div>
      <p className="fo-intro">
        当前项目　{projectName}　·　{sample ? '含合成演练样例' : '未含合成演练样例'}
      </p>
      <div className="fo-two">
        <label>
          交接阶段
          <select aria-label="交接阶段" value={form.stage} onChange={(e) => edit({ stage: e.target.value })}>
            {Object.keys(data.profiles).map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <label>
          交接用途
          <select
            aria-label="交接用途"
            value={form.scope}
            onChange={(e) => {
              const scope = e.target.value === 'client' ? 'client' : 'internal'
              const delivered =
                scope === 'client' ? clientSelection(project, data.items, form.selected) : form.selected
              edit({ scope, folio: keepVolumes(data, delivered, resetShares(cfg)) })
            }}
          >
            <option value="internal">内部移交</option>
            <option value="client">客户摘要 · 需逐册确认</option>
          </select>
        </label>
      </div>
      {client && project !== 'huadong' && (
        <p className="fo-intro">客户交付范围默认排除演练记录。交接清单仍把演练标为非正式回执，客户范围分册省略演练章节。</p>
      )}
      {client && (
        <label className="fo-share">
          <input
            aria-label="确认客户分册所属项目"
            type="checkbox"
            checked={!!form.projectConfirmed}
            onChange={(e) => edit({ projectConfirmed: e.target.checked })}
          />
          已确认本次客户分册所属项目为「{projectName}」
        </label>
      )}
      <label>
        交接主题（内部）
        <input value={form.title} maxLength={100} onChange={(e) => edit({ title: e.target.value })} />
      </label>
      <div className="fo-two">
        <label>
          编制单位（内部）
          <input
            placeholder="默认使用项目名"
            value={cfg.publisher}
            maxLength={80}
            onChange={(e) => settings({ publisher: e.target.value })}
          />
        </label>
        <div className="fo-two">
          <label>
            版次
            <input
              value={cfg.edition}
              maxLength={30}
              onChange={(e) => settings({ edition: e.target.value })}
            />
          </label>
          <label>
            编制日期
            <input type="date" value={cfg.day} onChange={(e) => settings({ day: e.target.value })} />
          </label>
        </div>
      </div>
      <div className="fo-bar">
        <b>文档样式</b>
        {Object.entries(data.writing.styles).map(([code, label]) => (
          <button
            className={'fo-choice fo-' + code}
            key={code}
            onClick={() => settings({ style: code })}
            aria-pressed={cfg.style === code}
          >
            <i />
            {label}
            {cfg.style === code && <Check size={13} />}
          </button>
        ))}
      </div>
      <label>
        <span>
          <LockKeyhole size={14} />
          内部交接说明
        </span>
        <textarea
          aria-label="内部交接说明"
          rows={3}
          placeholder="说明未决范围、负责人、处置计划和验证条件"
          onChange={(e) => edit({ note: e.target.value })}
          value={form.note}
          maxLength={1200}
        />
      </label>
      {client && (
        <div className="fo-public">
          <label>
            客户可见项目简称
            <input
              placeholder="请用批准的脱敏简称"
              maxLength={60}
              value={cfg.alias}
              onChange={(e) => settings({ alias: e.target.value })}
            />
          </label>
          <label>
            客户可见说明
            <textarea
              aria-label="客户可见说明"
              rows={2}
              maxLength={500}
              placeholder="所有对外分册共用，不含内部编号和敏感信息"
              value={form.outward}
              onChange={(e) => edit({ outward: e.target.value })}
            />
          </label>
          <small>逐册勾选需要随摘要提供的文档。导入或重编后须重新确认。</small>
        </div>
      )}
      <small>编制日期用于标注版本。内容按选取的成果生成，预检时重新核对当前状态。</small>
    </div>
  )
}

function DocumentPanel({
  o,
  selected: v,
  form,
  change,
  toggle,
  count,
  preview,
  inspect,
}: {
  o: Option
  selected?: Picked
  form: State
  change: (x: Partial<Picked>) => void
  toggle: () => void
  count: number
  preview?: Checked
  inspect: () => void
}) {
  const [client, look] = useState(false)
  const previewBox = useRef<HTMLDivElement>(null)
  const output = preview?.info.folio
  useEffect(() => {
    if (output) previewBox.current?.scrollIntoView({ block: 'start', behavior: 'instant' })
  }, [output])
  const book = (client && v?.share ? output?.client : output?.internal)?.[0]
  function insert(k: string) {
    if (!v) return
    const name = client && v.share ? 'outward' : 'note'
    const s = v[name] + '{{' + k + '}}'
    if (s.length <= (name === 'outward' ? 500 : 1600)) change({ [name]: s })
  }
  return (
    <div className="fo-settings">
      <div className="fo-heading">
        <h3>{o.name}</h3>
        <small>{count} 份依据</small>
      </div>
      <p className="fo-intro">{o.advice}</p>
      {v ? (
        <>
          <label>
            内部标题
            <input
              maxLength={80}
              value={v.title}
              placeholder={o.name}
              onChange={(e) => change({ title: e.target.value })}
            />
          </label>
          <label>
            <span>
              <LockKeyhole size={14} />
              本册内部补充
            </span>
            <textarea
              aria-label="本册内部补充"
              maxLength={1600}
              rows={4}
              value={v.note}
              placeholder="系统已按依据生成正文，可补充约定口径、整改安排、验收意见等"
              onFocus={() => look(false)}
              onChange={(e) => change({ note: e.target.value })}
            />
          </label>
          {form.scope === 'client' && (
            <div className="fo-public">
              <label className="fo-share">
                <input
                  aria-label="生成本册客户摘要"
                  type="checkbox"
                  checked={v.share}
                  onChange={(e) => {
                    look(e.target.checked)
                    change({ share: e.target.checked })
                  }}
                />
                生成本册客户摘要
              </label>
              {v.share && (
                <label>
                  本册客户可见补充
                  <textarea
                    aria-label="本册客户可见补充"
                    maxLength={500}
                    rows={3}
                    value={v.outward}
                    placeholder="限本册的对外说明，不带出内部标题和底稿。"
                    onFocus={() => look(true)}
                    onChange={(e) => change({ outward: e.target.value })}
                  />
                </label>
              )}
            </div>
          )}
          <div className="fo-macros">
            <small>插入{client && v.share ? '对外' : '内部'}补充</small>
            {macros.map((k) => (
              <button key={k} onClick={() => insert(k)}>
                {k}
              </button>
            ))}
          </div>
          <div className="fo-bar">
            <button
              className="secondary"
              disabled={!count || !form.title.trim() || (form.scope === 'client' && !form.projectConfirmed)}
              onClick={inspect}
            >
              <BookOpen size={15} />
              预览本册
            </button>
            {v.share && output && (
              <>
                <button className="link" aria-pressed={!client} onClick={() => look(false)}>
                  <LockKeyhole size={14} />
                  内部
                </button>
                <button className="link" aria-pressed={client} onClick={() => look(true)}>
                  <Users size={14} />
                  客户
                </button>
              </>
            )}
            <small>以全套预检为准</small>
          </div>
          {book && (
            <div ref={previewBox} className="fo-preview">
              <Paper book={book} />
            </div>
          )}
        </>
      ) : (
        <div>
          <button className="secondary" disabled={!count} onClick={toggle}>
            {count ? '加入编排' : '请先选择对应成果'}
          </button>
        </div>
      )}
    </div>
  )
}
