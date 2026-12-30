import { createPortal } from 'react-dom'
import { ExtractIntake, type Choice } from './ExtractIntake'
import './extract-groups.css'
import { useEffect, useState } from 'react'
import {
  ArrowRight,
  Check,
  ChevronRight,
  Database,
  FileSpreadsheet,
  Files,
  RefreshCw,
  Play,
  ShieldCheck,
  TriangleAlert,
} from 'lucide-react'
import ExtractGroupReview, {
  type Check as GroupCheck,
  type SharedPlan,
  basis,
  GroupInput,
} from './ExtractGroupReview'
import { MaterialSide } from './BatchWizard'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import {
  batchApi,
  blankSource,
  sameCol,
  sourceFor,
  uploadFile,
  type Material,
  type Source,
  type Sample,
} from './batch'
import { pairsLabel } from './MappingJoin'
import { extract, type Design, type Scene, type Plan, type PlanSource, type RunDetail } from './extract'

type Props = {
  project: string
  actor: string
  book: Design
  scene: Plan | SharedPlan
  date: string
  close: () => void
  started: (id: string) => void
  reuse?: RunDetail
}
const title = '绑定源表并联调'
const blank = (): Choice => ({ source: blankSource(), columns: {} })
function complete(spec: PlanSource, v: Choice) {
  const cols = spec.fields.map((f) => v.columns[f])
  return !!v.sample && cols.every((c) => v.sample?.headers.includes(c)) && new Set(cols).size === cols.length
}
export function ExtractSource({ project, actor, book, scene, date, close, started, reuse }: Props) {
  const access = useAccess()
  const [choices, update] = useState<Record<string, Choice>>(() =>
    Object.fromEntries(
      scene.sources.map((s) => {
        const binding = reuse?.config.bindings.find((b) => b.key === s.key)
        return [s.key, binding ? { source: binding.source, columns: binding.columns } : blank()]
      }),
    ),
  )
  const [many, stage] = useState(false)
  const [material, setDocs] = useState<Material[]>([])
  const [index, choose] = useState(0)
  const [error, fail] = useState('')
  const [pending, busy] = useState('')
  const [accepted, ack] = useState(false)
  const [details, expand] = useState(false)
  const [checked, review] = useState<GroupCheck>()
  const group = 'scope' in scene ? scene : undefined
  const [operator, who] = useState(actor)
  const [day, setDate] = useState(date)
  const [history, baseline] = useState(reuse?.config.history || '')
  const source = scene.sources[index]
  const selected = choices[source.key]
  const done = scene.sources.filter((s) => complete(s, choices[s.key])).length
  const firstMissing = scene.sources.findIndex((s) => !complete(s, choices[s.key]))
  const sample =
    !('scope' in scene) &&
    (!reuse || reuse.demo) &&
    scene.sources.length === 1 &&
    source.key === 't_ledger' &&
    scene.target === 'RPT_G01' &&
    !scene.where
  useEffect(() => {
    let live = true
    batchApi<{ items: Material[] }>(project, 'materials')
      .then((r) => {
        if (live) setDocs((v) => [...v, ...r.items.filter((x) => !v.some((b) => b.id === x.id))])
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project])
  function add(...docs: Material[]) {
    setDocs((list) => [...docs, ...list.filter((d) => !docs.some((x) => x.id === d.id))])
  }
  function pick(key: string, next: Choice) {
    update((prev) => {
      const old = prev[key]
      if (
        !next.sample &&
        old.sample &&
        ['id', 'header', 'delimiter', 'sheet'].every(
          (k) => old.source[k as keyof Source] === next.source[k as keyof Source],
        )
      )
        return prev
      return { ...prev, [key]: next }
    })
    ack(false)
    fail('')
  }
  async function verifyRemaining() {
    busy('verify')
    ack(false)
    fail('')
    const refreshed: Record<string, Choice> = {}
    const notes: string[] = []
    for (const s of scene.sources) {
      const c = choices[s.key]
      if (!c.source.id || c.sample) continue
      try {
        const sample = await batchApi<Sample>(project, 'preview', { source: c.source })
        refreshed[s.key] = { ...c, sample }
        if (!complete(s, refreshed[s.key])) notes.push(s.table + ' · 列名有变化，请重新核对')
      } catch (e) {
        notes.push(s.table + ' · ' + (e as Error).message)
      }
    }
    update((v) => ({ ...v, ...refreshed }))
    fail(notes.join('　'))
    busy('')
  }
  async function loadHistory(file?: File) {
    if (!file) return
    busy('upload')
    fail('')
    ack(false)
    try {
      const doc = await uploadFile(project, file, () => {})
      add(doc)
      baseline(doc.id)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      busy('')
    }
  }
  async function loadDemo(invalid: boolean) {
    busy('demo')
    fail('')
    try {
      const r = await extract<{ input: Material; history: Material; date: string }>(project, 'demo', {
        invalid,
      })
      add(r.input, r.history)
      pick(source.key, { source: sourceFor(r.input), columns: {} })
      baseline(r.history.id)
      setDate(r.date)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      busy('')
    }
  }
  function ready(sample?: Sample) {
    if (!sample) return
    update((prev) => {
      const v = prev[source.key]
      if (v.source.id !== sample.source.id) return prev
      const cols = Object.fromEntries(
        source.fields.map((f) => [
          f,
          sample.headers.includes(v.columns[f]) ? v.columns[f] : sameCol(f, sample.headers),
        ]),
      )
      return { ...prev, [source.key]: { ...v, sample, columns: cols } }
    })
  }
  async function run() {
    fail('')
    busy('submit')
    try {
      if ('scope' in scene) {
        const proof = await extract<GroupCheck>(project, 'groupCheck', {
          ...basis(scene),
          bindings: scene.sources.map(({ key }) => ({
            key,
            source: choices[key].source,
            columns: choices[key].columns,
          })),
        })
        review(proof)
        busy('')
        return
      }
      const res = await extract<{ id: string }>(project, 'submit', {
        parent: reuse && ['ready', 'blocked'].includes(reuse.state) ? reuse.id : '',
        actor: operator,
        version: book.version,
        date: day,
        scene: scene.id,
        confirmed: accepted,
        digest: book.digest,
        metaTag: scene.metaTag,
        history,
        bindings: scene.sources.map(({ key }) => ({
          key,
          source: choices[key].source,
          columns: choices[key].columns,
        })),
      })
      started(res.id)
    } catch (e) {
      fail((e as Error).message)
      busy('')
    }
  }
  if (group && checked)
    return (
      <ExtractGroupReview
        {...{
          project,
          actor: operator,
          plan: group,
          check: checked,
          close: () => review(undefined),
          started,
        }}
      />
    )
  const count = source.fields.filter((f) => !!selected.columns[f]).length
  return (
    <Overlay
      title={
        <>
          <Database size={19} />
          {group ? '批量绑定源表' : title}
        </>
      }
      size="results ex-bind"
      onClose={() => {
        if (!pending) close()
      }}
      footer={
        <>
          <span className="ex-summary">
            已核对 {done} / {scene.sources.length} 张源表
          </span>
          <button className="secondary" disabled={!!pending} onClick={close}>
            {group ? '返回选场' : '取消'}
          </button>
          {firstMissing >= 0 && firstMissing !== index ? (
            <button className="primary" disabled={!!pending} onClick={() => choose(firstMissing)}>
              下一张源表
              <ArrowRight size={15} />
            </button>
          ) : (
            <button
              className="primary"
              disabled={!!pending || firstMissing !== -1 || (!group && !accepted) || !operator.trim()}
              onClick={run}
            >
              {pending === 'submit' ? <Spinner /> : <Play size={15} />}
              {group ? '预检整组来源' : '开始联调'}
            </button>
          )}
        </>
      }
    >
      <div className="bw ex-contract">
        <div className="ex-heading">
          <div>
            <strong>
              {'scope' in scene
                ? scene.scenes.length +
                  ' 个场景 · ' +
                  scene.references +
                  ' 次引用 → ' +
                  scene.sources.length +
                  ' 张源表'
                : scene.target + ' · ' + scene.name}
            </strong>
            <small>
              工作簿 V{book.version}　·　{scene.total} 个字段　·　{day}
            </small>
          </div>
          <label>
            经办人
            <input
              maxLength={40}
              value={operator}
              disabled={access.team || !!pending}
              onChange={(e) => who(e.target.value)}
            />
          </label>
        </div>
        {reuse && (
          <div className="bw-note">
            {['ready', 'blocked'].includes(reuse.state)
              ? '换源复测 · 第 ' + (reuse.round + 1) + ' 轮，沿用归档映射和报送日，按组合主键检查覆盖变化。'
              : '重新提交 · 沿用原配置并新建联调记录。'}
            {reuse.demo && '本轮仅限合成样例。'}
          </div>
        )}
        {scene.sources.length > 1 && (
          <div className="ei-actions">
            {scene.sources.some((s) => !choices[s.key].source.id) && (
              <button className="link" disabled={!!pending} onClick={() => stage(true)}>
                <Files size={15} />
                批量识别源表
              </button>
            )}
            {scene.sources.some((s) => choices[s.key].source.id && !choices[s.key].sample) && (
              <button className="link" disabled={!!pending} onClick={verifyRemaining}>
                {pending === 'verify' ? <Spinner /> : <RefreshCw size={14} />}核验其余绑定
              </button>
            )}
            <small>
              已核对列名 {done} / {scene.sources.length} · 请确认每路原件和报送日
            </small>
          </div>
        )}
        {many &&
          createPortal(
            <ExtractIntake
              project={project}
              specs={scene.sources}
              current={choices}
              add={add}
              apply={(pairs) => {
                update((v) => ({ ...v, ...pairs }))
                ack(false)
                stage(false)
                fail('')
                expand(false)
                const i = scene.sources.findIndex((s) => !complete(s, pairs[s.key] || choices[s.key]))
                choose(i < 0 ? 0 : i)
              }}
              close={() => stage(false)}
            />,
            document.body,
          )}
        {scene.sources.length > 1 && (
          <div className="ex-table-tabs">
            {scene.sources.map((s, i) => (
              <button
                key={s.key}
                className={i === index ? 'selected' : ''}
                disabled={!!pending}
                onClick={() => {
                  choose(i)
                  expand(false)
                }}
              >
                {complete(s, choices[s.key]) ? <Check size={14} /> : <Database size={14} />}
                {s.table} · {s.physical ? s.system : s.role}
              </button>
            ))}
          </div>
        )}
        {sample && (
          <div className="ex-demo">
            <span>
              <FileSpreadsheet size={15} />
              体验单日报送，固定为 2026-11-30
            </span>
            <button className="link" disabled={!!pending} onClick={() => loadDemo(false)}>
              载入合成总账
            </button>
            <button className="link" disabled={!!pending} onClick={() => loadDemo(true)}>
              载入异常样例
            </button>
          </div>
        )}
        {group && <GroupInput plan={group} index={index} />}
        <MaterialSide
          key={source.key}
          project={project}
          side="left"
          caption={
            source.physical
              ? source.system + ' / ' + source.physical + ' · ' + source.table + ' (' + source.role + ')'
              : source.table
          }
          ordinal={index + 1}
          docs={material}
          selected={selected.source}
          pick={(s) => {
            if (history) {
              baseline('')
              setDate(date)
            }
            pick(source.key, { source: s, columns: {} })
          }}
          ready={ready}
          sample={selected.sample}
          uploaded={(d) => add(d)}
          loading={(v) => busy(v ? 'upload' : '')}
          locked={pending === 'submit' || pending === 'demo' || pending === 'verify'}
        />
        {selected.sample && (
          <div className="ex-options">
            <button onClick={() => expand(!details)}>
              <ChevronRight size={14} style={{ transform: details ? 'rotate(90deg)' : '' }} />
              源字段对应　{count} / {source.fields.length}
              {!complete(source, selected) && <b>有缺失或重复列，请重新选择</b>}
            </button>
            {(details || !complete(source, selected)) && (
              <div>
                {source.fields.map((k) => (
                  <label key={k}>
                    {k}
                    <select
                      aria-label={source.table + '.' + k}
                      value={selected.columns[k] || ''}
                      onChange={(e) =>
                        pick(source.key, {
                          ...selected,
                          columns: { ...selected.columns, [k]: e.target.value },
                        })
                      }
                    >
                      <option value="">选择材料列</option>
                      {selected.sample?.headers.map((h) => (
                        <option key={h}>{h}</option>
                      ))}
                    </select>
                  </label>
                ))}
              </div>
            )}
          </div>
        )}
        {scene.metadata?.length > 0 && (
          <div className="bw-note">
            参照客户字典　{scene.metadata.map((m) => m.system + ' V' + m.version).join('、')}
            。仅提示变化，执行仍采用归档工作簿。
          </div>
        )}
        {!group && scene.warnings > 0 && (
          <div className="ex-where">
            <b>有 {scene.warnings} 项提示，请核实后执行。</b>
            {scene.issues.slice(0, 4).map((v, i) => (
              <small key={i}>
                {v.sheet} 第 {v.rowNo} 行 · {v.message}　{v.suggestion}
              </small>
            ))}
          </div>
        )}
        {!('scope' in scene) && (
          <>
            <p className="ex-where">
              {source.physical ? (
                <>
                  {source.system} / {source.physical}　{source.condition || '全量'}
                  {source.missing && ' · 未命中' + source.missing + ' · 选外' + source.extra}
                  {source.group && ' · 防重组 ' + source.group}
                </>
              ) : (
                <>取数范围　{scene.where || '全部主表记录'}</>
              )}
              {source.join.length > 0 && '　·　关联 ' + pairsLabel(source.join)}
            </p>
            <div className="ex-add">
              <label>
                上期对照
                <select
                  aria-label="上期对照"
                  disabled={!!pending}
                  value={history}
                  onChange={(e) => {
                    baseline(e.target.value)
                    ack(false)
                  }}
                >
                  <option value="">不绑定历史基准</option>
                  {material
                    .filter(
                      (doc) =>
                        (doc.format === 'csv' || doc.format === 'xlsx') &&
                        !scene.sources.some((s) => choices[s.key].source.id === doc.id),
                    )
                    .map((doc) => (
                      <option key={doc.id} value={doc.id}>
                        {doc.name}
                      </option>
                    ))}
                </select>
              </label>
              <label className="secondary">
                上传上期对照
                <input
                  hidden
                  type="file"
                  accept=".csv,.tsv,.txt,.xlsx"
                  aria-label="上传上期对照"
                  disabled={!!pending}
                  onChange={(e) => {
                    void loadHistory(e.target.files?.[0])
                    e.target.value = ''
                  }}
                />
              </label>
            </div>
            <small className="ex-where">
              可选择本项目上期联调输出或已授权历史文件。系统会核对目标主键和日期，日期不得晚于本次报送日。
            </small>
            <label className="bw-check">
              <input
                type="checkbox"
                disabled={firstMissing !== -1 || !!pending}
                checked={accepted}
                onChange={(e) => ack(e.target.checked)}
              />
              已核实材料授权、字段对应、取数范围与报送日，同意保留项目内联调证据
            </label>
          </>
        )}
        <small className="ex-msg">
          <ShieldCheck size={15} />
          空单元格按 NULL 处理。仅通过校验的输出可用于交付批次，异常会按原因和字段自动登记。
        </small>
        {error && (
          <div className="bw-error" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}

export function Condition({
  scene,
  close,
  apply,
}: {
  scene: Scene
  close: () => void
  apply: (scene: Scene, v: string) => void
}) {
  const [value, write] = useState(scene.filter)
  const [field, col] = useState('')
  const [op, setOp] = useState('=')
  const [literal, set] = useState('')
  const [confirm, ack] = useState(false)
  const parameter = [':day8', ':date'].includes(literal.trim().toLowerCase())
  const nullOp = op.startsWith('IS')
  function append() {
    const text =
      field.trim() +
      ' ' +
      op +
      (nullOp ? '' : ' ' + (parameter ? literal.trim() : "'" + literal.replaceAll("'", "''") + "'"))
    write((value.trim() ? value.trim() + ' AND ' : '') + text)
    col('')
    set('')
    ack(false)
  }
  return (
    <Overlay
      title="核实场景过滤条件"
      size="wide"
      onClose={close}
      footer={
        <>
          <button className="secondary" onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={!confirm || value === scene.filter || value.length > 1200}
            onClick={() => apply(scene, value.trim())}
          >
            写入工作簿草稿
          </button>
        </>
      }
    >
      <div className="bw bc-form">
        <strong>
          {scene.target} · {scene.name}
        </strong>
        {scene.filter && <div className="ex-where">原条件　{scene.filter}</div>}
        <label>
          主表条件
          <textarea
            rows={3}
            value={value}
            onChange={(e) => {
              write(e.target.value)
              ack(false)
            }}
            placeholder="例如 biz_date = :day8 AND status IN ('A','B')"
          />
        </label>
        <div className="ex-add">
          <label>
            字段名
            <input
              maxLength={64}
              value={field}
              onChange={(e) => col(e.target.value)}
              placeholder="biz_date"
            />
          </label>
          <label>
            操作符
            <select value={op} onChange={(e) => setOp(e.target.value)}>
              {['=', '<>', 'IS NULL', 'IS NOT NULL'].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          {!nullOp && (
            <label>
              值或日期参数
              <input value={literal} onChange={(e) => set(e.target.value)} placeholder=":day8" />
            </label>
          )}
          <button className="secondary" disabled={!field.trim() || (!nullOp && !literal)} onClick={append}>
            追加条件
          </button>
        </div>
        <small>
          精确文本匹配，支持 AND、IN、NOT IN 及空值判断。:day8 表示 YYYYMMDD，:date 表示
          YYYY-MM-DD。清空条件会选取主表全部记录。
        </small>
        <div className="bw-note">
          <TriangleAlert size={16} />
          更改仅写入草稿。请另存版本并重新核实场景就绪度，原版仍可回溯。
        </div>
        <label className="bw-check">
          <input type="checkbox" checked={confirm} onChange={(e) => ack(e.target.checked)} />
          我已确认业务范围与过滤含义
        </label>
      </div>
    </Overlay>
  )
}
