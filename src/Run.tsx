import { ReadNotice, NoticeInfo } from './NoticeLink'
import { isPdf, type NoticeSource } from './notice'
import { useAccess } from './Access'
import { DataGrid, toCSV } from './DataGrid'
import { isSheetField, type InputOrigin } from './domain'
import Intake, { InputSource, available, reference, fromJob, type Resolved } from './Intake'
import { Link2 } from 'lucide-react'
import { useState } from 'react'
import { ArrowRight, ChevronRight, FileUp, RotateCcw, Play, Sparkles, ShieldCheck } from 'lucide-react'
import {
  agents,
  api,
  initialJob,
  inputTypes,
  readFile,
  textFields,
  type Draft,
  type Job,
  type Kind,
  type State,
} from './domain'
import { Icon, Overlay, Spinner } from './common'

function snapshot(value: string) {
  if (!value?.trimStart().startsWith('{')) return
  try {
    const data = JSON.parse(value)
    if (data.format === 'mapping-v1' && Array.isArray(data.rows))
      return toCSV([
        ['原行', '目标表', '目标字段', '字段名称', '类型', '源表', '源字段', '加工逻辑'],
        ...data.rows.map((v: Record<string, string>) => [
          String(v.rowNo),
          v.targetTable,
          v.targetField,
          v.targetName,
          v.targetType,
          v.sourceTable,
          v.sourceField,
          v.rule,
        ]),
      ])
  } catch {
    return
  }
}

export function Run({
  draft,
  state,
  model,
  close,
  submitted,
}: {
  draft: Draft
  state: State
  model: boolean
  close: () => void
  submitted: (ids: string[]) => void
}) {
  const access = useAccess()
  const [jobs, setJobs] = useState(draft.jobs)
  const [index, setIndex] = useState(0)
  const [title, setTitle] = useState(draft.title)
  const [error, setError] = useState('')
  const [picking, pick] = useState('')
  const exercise = state.project === 'huadong'
  const [sending, setSending] = useState(false)
  const [reading, setReading] = useState(false)
  const [notice, readNotice] = useState<File>()
  const [saved, setSaved] = useState<Partial<Record<Kind, Job>>>({})
  const { kind, payload } = jobs[index]
  const linked = jobs.slice(0, index).some((j) => j.kind === 'etl') && ['test', 'compliance'].includes(kind)
  const setField = (key: string, value: string, origin?: InputOrigin, pdfSource?: NoticeSource) => {
    setError('')
    setJobs((old) =>
      old.map((job, i) => {
        // Share related source fields among the steps, never conflate two rule sets.
        const shared = [
          'history',
          'mapping',
          'data',
          'keys',
          'document',
          'dictionary',
          'amount',
          'tolerance',
        ].includes(key)
        if ((i === index || shared) && key in job.payload && !inherited(old, i, key)) {
          const origins = job.origins?.filter((r) => r.field !== key) || []
          if (origin) origins.push(origin)
          const next = { ...job.payload, [key]: value }
          if (pdfSource && exercise) {
            for (const f of state.templates[job.kind]) {
              if (
                ['dictionary', 'mapping'].includes(f.key) &&
                next[f.key] === f.value &&
                !origins.some((o) => o.field === f.key)
              )
                next[f.key] = ''
            }
          }
          return { ...job, origins, payload: next, pdfSource: key === 'document' ? pdfSource : job.pdfSource }
        }
        return job
      }),
    )
  }
  function applyAsset(result: Resolved) {
    for (const [key, v] of Object.entries(result.values)) setField(key, v, reference(result, key))
    pick('')
  }
  const reconfigure = (next: Kind) => {
    if (next === kind) return
    const job = saved[next] || initialJob(state.templates, next)
    const nextJob: Job = { kind: next, payload: { ...job.payload }, origins: [...(job.origins || [])] }
    for (const key of ['data', 'history', 'keys', 'version', 'owner']) {
      if (key in payload && key in nextJob.payload) {
        nextJob.payload[key] = payload[key]
        nextJob.origins = [
          ...nextJob.origins!.filter((t) => t.field !== key),
          ...(jobs[index].origins?.filter((t) => t.field === key) || []),
        ]
      }
    }
    setSaved({ ...saved, [kind]: jobs[index] })
    setJobs([nextJob])
    if (title === agents[kind][0]) setTitle(agents[next][0])
    setError('')
  }

  const sibling: Partial<Record<Kind, Kind[]>> = {
    deploy: ['deploy', 'ssh', 'package'],
    ssh: ['deploy', 'ssh', 'package'],
    package: ['deploy', 'ssh', 'package'],
    delivery: ['delivery', 'weekly'],
    weekly: ['delivery', 'weekly'],
    compare: ['compare', 'detail', 'cause'],
    detail: ['compare', 'detail', 'cause'],
    cause: ['compare', 'detail', 'cause'],
    compliance: ['compliance', 'cross'],
    cross: ['compliance', 'cross'],
  }
  async function run() {
    setError('')
    if (!title.trim()) return setError('请填写任务名称')
    for (const [i, j] of jobs.entries()) {
      if (j.kind === 'policy' && Boolean(j.payload.dictionary.trim()) !== Boolean(j.payload.mapping.trim())) {
        setIndex(i)
        return setError('请一起提供字典和映射，或同时留空仅解读原文')
      }
      if (
        Object.entries(j.payload).some(
          ([name, v]) => !v.trim() && !optional(j.kind, name) && !inherited(jobs, i, name),
        )
      ) {
        setIndex(i)
        return setError('任务材料尚未填全，请补充必填项')
      }
    }
    const unused = draft.files.find(
      (file) =>
        !jobs.some((j, i) =>
          Object.entries(j.payload).some(([key, v]) => !inherited(jobs, i, key) && v === file.text),
        ),
    )
    if (
      unused &&
      !window.confirm('附件「' + unused.name + '」尚未分配或内容已编辑。仅执行下方可见材料，继续执行？')
    )
      return
    setSending(true)
    try {
      const data = await api<{ ids: string[] }>('run', {
        jobs: jobs.map(({ kind, payload, origins, pdfSource }) => ({
          pdfSource: origins?.some((o) => o.field === 'document') ? undefined : pdfSource || undefined,
          kind,
          payload,
          assets: Object.fromEntries((origins || []).map((s) => [s.field, s.request])),
        })),
        project: state.project,
        title,
        prompt: draft.prompt,
        model,
      })
      submitted(data.ids)
    } catch (e) {
      setSending(false)
      setError((e as Error).message)
    }
  }
  const multi = jobs.length > 1
  return (
    <Overlay
      size="wide"
      title={
        <>
          <Icon kind={kind} />
          {multi ? '确认智能体执行计划' : agents[kind][0]}
        </>
      }
      onClose={close}
      footer={
        <>
          {error && <span className="form-error">{error}</span>}
          <button className="secondary" onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={
              sending ||
              reading ||
              !access.can(
                jobs.some((j) => j.kind === 'deploy' || j.kind === 'ssh' || j.kind === 'package')
                  ? 'deploy'
                  : 'analysis',
              )
            }
            onClick={run}
          >
            {sending || reading ? (
              <Spinner />
            ) : kind === 'ssh' || kind === 'package' ? (
              <ShieldCheck size={17} />
            ) : (
              <Play size={15} />
            )}
            {kind === 'ssh' || kind === 'package'
              ? '开始预检'
              : kind === 'deploy'
                ? '一键' + payload.action
                : multi
                  ? '执行全部步骤'
                  : '开始执行'}
          </button>
        </>
      }
    >
      {multi ? (
        <div className="flow">
          {jobs.map((j, i) => (
            <div key={j.kind}>
              {i > 0 && <ChevronRight size={14} />}
              <button className={i === index ? 'selected' : ''} onClick={() => setIndex(i)}>
                {i + 1}. {agents[j.kind][0]}
              </button>
            </div>
          ))}
        </div>
      ) : (
        sibling[kind] && (
          <div className="tabs">
            {sibling[kind]?.map((k) => (
              <button className={kind === k ? 'selected' : ''} key={k} onClick={() => reconfigure(k)}>
                {k === 'deploy' ? '本地沙箱' : agents[k][0]}
              </button>
            ))}
          </div>
        )
      )}
      <div className="hint">
        <Sparkles size={17} />
        <div>
          {model && draft.mode.includes(state.model.model)
            ? state.model.model + ' · 本地规划与复核'
            : draft.mode + ' · ' + (model ? state.model.model + ' 本地复核' : '内置工具执行')}
          <br />
          {kind === 'ssh'
            ? '只检查管理员登记的目标和制品。预检通过并再次确认后才会连接服务器。'
            : kind === 'package'
              ? '只核对本项目已登记的工程包摘要。预检通过并再次确认后才会切换活动版本，不连接客户库。'
              : kind === 'deploy'
                ? '发布或回滚本项目的 G01 演示应用，只影响本地沙箱。试算平衡不代表跨表勾稽已完成。'
              : kind === 'weekly' || kind === 'delivery'
                ? '根据本项目任务记录生成 Word 及 Markdown，日期按北京时间统计。'
                : exercise
                  ? '默认材料为虚构演练样例。请确认或替换每项输入，结果需由业务人员复核。'
                  : kind === 'policy'
                    ? '可单独解读原文，或引用项目工作簿与字典分析字段影响。'
                    : '请使用本项目获准的材料。编辑已引用内容会解除该项引用，原始归档保持不变。'}
        </div>
      </div>
      <label className="field">
        <strong>任务名称</strong>
        <input value={title} maxLength={100} onChange={(e) => setTitle(e.target.value)} />
      </label>
      {multi && (
        <h3 className="flow-current">
          第 {index + 1} 步 · {agents[kind][0]}
        </h3>
      )}
      {state.templates[kind].map((f) => {
        const long = textFields.includes(f.key)
        const origin = jobs[index].origins?.find((r) => r.field === f.key)
        const workbook = f.key === 'mapping' ? snapshot(payload[f.key]) : undefined
        if (linked && f.key === 'data')
          return (
            <div key={f.key} className="hint">
              <ArrowRight size={16} />
              输入数据取自上一步 ETL 转换的造数结果
            </div>
          )
        return (
          <div key={kind + f.key} className="field">
            <div className="field-title">
              <label htmlFor={'param-' + f.key}>
                <strong>{f.label}</strong>
                {optional(kind, f.key) && <span className="in-opt">选填</span>}
              </label>
              {long && (
                <div className="field-actions">
                  {available(f.key) && access.can('analysis') && (
                    <button className="in-link" onClick={() => pick(f.key)}>
                      <Link2 size={14} />
                      引用项目资产
                    </button>
                  )}
                  <button onClick={() => setField(f.key, f.value)}>
                    <RotateCcw size={14} />
                    {exercise ? '恢复默认' : '清空'}
                  </button>
                  <label
                    className="link upload"
                    title="办公文件由沙箱解析。Excel 读取首个可见表，日期和编号请用文本"
                  >
                    <FileUp size={14} />
                    {f.key === 'document' ? '导入 PDF / 文件' : '导入文件'}
                    <input
                      type="file"
                      accept={f.key === 'document' ? inputTypes + ',.pdf' : inputTypes}
                      disabled={reading}
                      onChange={async (e) => {
                        const file = e.target.files?.[0]
                        e.target.value = ''
                        if (!file) return
                        if (f.key === 'document' && isPdf(file)) return readNotice(file)
                        setReading(true)
                        try {
                          setField(f.key, (await readFile(file)).text)
                        } catch (err) {
                          setError((err as Error).message)
                        } finally {
                          setReading(false)
                        }
                      }}
                    />
                  </label>
                </div>
              )}
            </div>
            {f.key === 'document' && jobs[index].pdfSource && (
              <NoticeInfo
                source={jobs[index].pdfSource!}
                text={payload[f.key]}
                remove={() => setField(f.key, payload[f.key])}
              />
            )}
            {origin && <InputSource origin={origin} remove={() => setField(f.key, payload[f.key])} />}
            {long && draft.files.length > 0 && (
              <div className="chips">
                {draft.files.map((a, i) => (
                  <button
                    className={a.text === payload[f.key] ? 'selected' : ''}
                    key={i}
                    onClick={() => setField(f.key, a.text)}
                  >
                    {a.name}
                  </button>
                ))}
              </div>
            )}
            {long &&
              f.key !== 'notes' &&
              !(linked && f.key === 'data') &&
              access.can('analysis') &&
              state.tasks.some(
                (t) =>
                  t.status !== 'failed' &&
                  t.status !== 'running' &&
                  (state.templates[t.kind].some((field) => field.key === f.key) ||
                    (f.key === 'data' && t.generated)),
              ) && (
                <select
                  className="rp-inherit"
                  aria-label={'复用' + f.label}
                  value=""
                  onChange={async (e) => {
                    const id = e.target.value
                    if (!id) return
                    setReading(true)
                    try {
                      applyAsset(await fromJob(state.project, id, f.key))
                    } catch (e) {
                      setError((e as Error).message)
                    } finally {
                      setReading(false)
                    }
                  }}
                >
                  <option value="">从项目任务复用{f.label}…</option>
                  {state.tasks
                    .filter(
                      (t) =>
                        t.status !== 'failed' &&
                        t.status !== 'running' &&
                        (state.templates[t.kind].some((field) => field.key === f.key) ||
                          (f.key === 'data' && t.generated)),
                    )
                    .map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.title} · {new Date(t.created * 1000).toLocaleString('zh-CN')}
                      </option>
                    ))}
                </select>
              )}
            {workbook ? (
              <>
                <small>沿用原任务的字段快照。可在 ETL 开发中编辑工作簿。</small>
                <DataGrid label={f.label} value={workbook} />
              </>
            ) : isSheetField(f.key) ? (
              <DataGrid
                label={f.label}
                id={'param-' + f.key}
                value={payload[f.key]}
                onChange={(v) => setField(f.key, v)}
              />
            ) : long ? (
              <textarea
                id={'param-' + f.key}
                placeholder={f.key === 'document' ? '粘贴原文，保留条号、原文换行和适用日期' : undefined}
                readOnly={f.key === 'document' && !!jobs[index].pdfSource}
                spellCheck={false}
                rows={kind === 'policy' ? 9 : f.key === 'notes' ? 3 : 5}
                value={payload[f.key]}
                onChange={(e) => setField(f.key, e.target.value)}
              />
            ) : f.key === 'action' ? (
              <select
                id="param-action"
                value={payload.action}
                onChange={(e) => setField('action', e.target.value)}
              >
                <option>发布</option>
                <option>回滚</option>
              </select>
            ) : (
              <input
                id={'param-' + f.key}
                type={['start', 'end'].includes(f.key) ? 'date' : f.key === 'count' ? 'number' : 'text'}
                value={payload[f.key]}
                onChange={(e) => setField(f.key, e.target.value)}
              />
            )}
            {!workbook && <small>{f.help}</small>}
            {f.key === 'document' && (
              <small>
                PDF 发文限 32 MB，先核对文字与页码。原件留在本机。
                {exercise && '导入新发文后将移除默认示例字典与映射。'}
              </small>
            )}
            {long && f.key === state.templates[kind].find((x) => textFields.includes(x.key))?.key && (
              <small>
                可导入纯值 XLSX、DOCX（≤ 2 MB）或 UTF-8 CSV、TXT、MD（≤ 600 KB）。Excel
                仅读首个可见工作表，编号和日期请存为文本。
              </small>
            )}
          </div>
        )
      })}
      {notice && (
        <ReadNotice
          file={notice}
          project={state.project}
          close={() => readNotice(undefined)}
          apply={(text, source) => {
            setField('document', text, undefined, source)
            readNotice(undefined)
          }}
        />
      )}
      {picking && (
        <Intake
          project={state.project}
          field={picking}
          job={jobs[index]}
          fields={state.templates[kind]}
          close={() => pick('')}
          apply={applyAsset}
        />
      )}
      {multi && index < jobs.length - 1 && (
        <button className="link" onClick={() => setIndex(index + 1)}>
          查看下一步参数 <ArrowRight size={15} />
        </button>
      )}
    </Overlay>
  )
}
function optional(kind: Kind, key: string) {
  return (
    ['notes', 'owner'].includes(key) ||
    (key === 'start' && kind === 'delivery') ||
    (kind === 'policy' && ['dictionary', 'mapping'].includes(key)) ||
    (kind === 'metadata' && key === 'document')
  )
}
function inherited(jobs: Job[], i: number, key: string) {
  return (
    key === 'data' &&
    ['test', 'compliance'].includes(jobs[i].kind) &&
    jobs.slice(0, i).some((j) => j.kind === 'etl')
  )
}
export function bindInputs(jobs: Job[], files: Draft['files']) {
  const slots = jobs.flatMap((job, i) =>
    Object.keys(job.payload)
      .filter((key) => textFields.includes(key) && !inherited(jobs, i, key))
      .map((key) => ({ job, key })),
  )
  const used = new Set<(typeof slots)[number]>()
  for (const file of files) {
    const header = file.text.split('\n')[0].toLowerCase()
    const likely = header.startsWith('source,target')
      ? 'mapping'
      : header.startsWith('field,type')
        ? 'dictionary'
        : header.startsWith('id,field')
          ? 'rules'
          : /历史|history/i.test(file.name)
            ? 'history'
            : /east/i.test(file.name)
              ? 'east'
              : header.startsWith('account_id,')
                ? 'data'
                : /\.(txt|md|docx)$/i.test(file.name)
                  ? 'document'
                  : undefined
    const free = slots.filter((s) => !used.has(s))
    const chosen =
      free.find((s) => s.key === likely) ??
      (!likely || likely === 'document' || likely === 'data' ? free[0] : undefined)
    if (!chosen) continue
    for (const slot of free) {
      if (slot !== chosen && (slot.key !== chosen.key || slot.key === 'rules')) continue
      used.add(slot)
      slot.job.payload[slot.key] = file.text
    }
  }
}
